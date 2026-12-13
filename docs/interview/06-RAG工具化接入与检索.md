# 06 RAG 工具化接入与检索：面试深挖

> 简历原文：参考 Tencent WeKnora DocReader 分层，将 PDF/Word/Excel/Markdown 统一为 Markdown；按标题和 600/50 切片，构建 Chroma + BM25 双路索引，结合 RRF 融合与 Cross-Encoder 重排，并支持异步重建索引。
>
> 已有文档：[RAG多格式导入设计](../dev/RAG多格式导入设计.md)、[RAG锁与多线程并发设计](../dev/RAG锁与多线程并发设计.md)、[RAG检索优化全记录](../dev/RAG检索优化全记录.md)

## 1. 加入前的问题

1. 知识库只支持 Markdown，PDF/Word/Excel 无法直接进入 RAG。
2. 不同格式如果各自切片、各自建索引，检索逻辑会分叉，难以维护。
3. 上传大 PDF/Excel 时同步重建索引会阻塞请求。
4. 图片、OCR、对象存储如果一起做，第一版复杂度和资源成本过高。
5. 需要保持现有 Chroma + BM25 链路，不迁移 PostgreSQL/pgvector。

## 2. 调研方案

| 方案 | 优点 | 问题 |
|---|---|---|
| 每种格式单独切片/索引 | 格式特化 | 逻辑分叉，难统一评测 |
| WeKnora DocReader 独立 gRPC | 解析能力强、可扩展 | 部署重，图片/OCR/MinIO 体系复杂 |
| MarkItDown / Unstructured | 快速支持多格式 | 输出结构和可控性不足 |
| PyMuPDF + python-docx + openpyxl | 依赖清晰、可控 | 需要自己处理表格和标题 |
| 直接引入对象存储 | 原文件可追溯 | 当前无 OSS，增加部署复杂度 |

## 3. 为什么选当前方案

核心是借鉴 WeKnora 的**分层思路**，不是搬源码：

```text
多格式输入
  → 格式专用 Parser
  → 统一 Markdown
  → 复用现有切片 / Chroma / BM25
```

取舍：

- 只支持 `.md/.pdf/.docx/.xlsx`，不支持旧 `.doc/.xls` 和宏文件；
- 不解析图片，只抽取文本和表格；
- 不归档原文件，OSS 作为未来扩展；
- 解析器只负责产出 Markdown，切片和索引复用现有链路；
- 上传后返回 202，后台单 worker 异步重建索引；
- 继续用 Chroma，不切 pgvector。

## 4. 具体实现

### 4.1 解析器

```text
app/rag_import/
├── markdown_parser.py
├── pdf_parser.py       # PyMuPDF
├── docx_parser.py      # python-docx
├── xlsx_parser.py      # openpyxl
├── normalizer.py
└── validation.py
```

PDF 只取文本层，扫描版无文本会明确失败；Word 提取 Heading/段落/表格；Excel 每个 Sheet 转成 `## Sheet: ...`。

### 4.2 统一 Markdown

Front Matter 示例：

```yaml
---
title: "异地恋沟通练习"
source_type: "docx"
source_filename: "report.docx"
parser: "python-docx"
---
```

正文示例：

```markdown
## Sheet: 沟通预算

| 项目 | 本周计划 | 实际完成 |
| --- | --- | --- |
| 深度沟通 | 2 次 | 2 次 |
```

### 4.3 切片：为什么 600/50

```text
MarkdownHeaderTextSplitter
  #  → document_title
  ## → section_title
  标题块 < 600 字符 → 直接作为 chunk
  >= 600 字符 → RecursiveCharacterTextSplitter
                 chunk_size=600
                 chunk_overlap=50
```

设计考虑：

- 600 字符大约是一个完整小节/两三个段落，适合中文 Embedding；
- 太小会丢上下文，太大会降低检索精度；
- 50 字符 overlap 让跨段事实不被切断；
- 先按标题切，再按长度切，保留章节语义；
- 标题保留在正文中，使标题也参与 Embedding/BM25。

### 示例

一个 Word 小节：

```markdown
## 2. 冲突后的修复

发生争执时，先确认事实，再表达感受，最后提出一个双方都能执行的小行动。
```

如果不足 600 字符，直接成为一个 chunk；
如果该小节有 1500 字符，则递归切成约 600 字符的 3 个 chunk，相邻 chunk 重叠 50 字符。

### 4.4 Embedding 和 Chroma

当前：

```text
BAAI/bge-small-zh-v1.5
CPU
normalize_embeddings=True
Chroma PersistentClient
```

流程：

```text
chunk 文本
  → BGE Embedding
  → Chroma collection
  → 检索返回 Top 10
```

Chroma 保存向量、文本和标量 metadata；MySQL 保存文档台账、chunk 快照和索引状态。

### 4.5 BM25 / RRF / Reranker

```text
Chroma Top 10
  + BM25 Top 10（中文 char n-gram）
  → RRF 0.4/0.6 融合 Top 10
  → Cross-Encoder 候选 8
  → 返回 Top 3
```

BM25 使用中文字符 n-gram，避免 `str.split()` 把整段中文当一个 token。

### 4.6 异步重建

```text
POST /documents
  → 解析/校验
  → 写 Markdown + MySQL
  → 返回 202 + job_id
  → ThreadPoolExecutor 单 worker
  → rebuild_engine(force=True)
  → update_index_results
  → 前端轮询 job
```

索引失败时文档标记 failed，文件保留供重试；服务重启会丢失内存 job 状态。

## 5. 优劣

优势：

- 多格式统一到 Markdown，复用一套切片/索引；
- 解析层和索引层解耦；
- 无图片/OCR，资源可控；
- 上传不阻塞，支持状态轮询；
- 继续使用现有 Chroma，迁移风险低。

不足：

- PDF 没有可靠标题识别，章节切分弱；
- 不解析图片/OCR，扫描版 PDF 不可用；
- 表格结构只做基础 Markdown，不处理复杂合并单元格；
- 异步任务在进程内，重启会丢 job；
- 不归档原文件，无法追溯原始二进制；
- 本地 Embedding/Reranker 占内存。

## 6. 扩展

- OSS/MinIO 原文件归档；
- OCR / 图片理解；
- PDF 字体级标题识别；
- 表格结构增强；
- 分布式任务队列（Redis/Celery）；
- 多 worker 索引协调；
- pgvector 迁移（当前不做）。

## 7. 核心代码

| 内容 | 路径 |
|---|---|
| 多格式解析 | `zzx-ai-agent-backend/app/rag_import/` |
| Markdown 加载/切片 | `app/llm/rag.py` → `load_and_split_documents()` / `split_markdown_text()` |
| Chroma / BM25 / RRF / Reranker | `app/llm/rag.py` |
| 文档台账 | `app/rag_documents.py` |
| 上传/异步任务 | `app/routes/rag_admin.py` |
| 迁移 | `migrations/versions/20261201_0005_rag_import_sources.py` |
| 前端 | `src/views/RagAdmin.vue` |

## 8. 面试 QA

**Q1：为什么先转 Markdown？**
A：统一中间格式，切片、元数据、Chroma/BM25 只维护一套；解析和索引解耦。

**Q2：为什么是 600/50？**
A：600 字符适合中文小节粒度，50 overlap 保留跨段事实；先标题切分再做长度切分。

**Q3：Embedding 模型是什么？**
A：`BAAI/bge-small-zh-v1.5`，CPU，归一化向量，Chroma 持久化；没有调用外部 embedding API。

**Q4：为什么继续用 Chroma？**
A：当前数据量和部署规模够用，迁移 pgvector 的成本和风险不应和导入功能绑定。

**Q5：为什么不做图片？**
A：第一版明确只提取文本/表格，避免 OCR/视觉模型依赖和资源开销；图片只记录警告。

**Q6：异步索引可靠吗？**
A：当前是进程内单 worker，适合单实例；重启会丢 job，需要手动重建，未来换分布式队列。

**Q7：chunk_id 怎么保证稳定？**
A：`sha256(source + "\0" + chunk_index + "\0" + content_sha256)[:24]`，内容/位置变化会生成新 ID。
