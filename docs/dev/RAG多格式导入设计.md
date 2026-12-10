# RAG 多格式文件导入设计

> 目标：在现有 Markdown 知识库基础上，增加 PDF / Word / Excel / Markdown 导入。  
> 原则：不改变现有 Markdown 切片和索引逻辑，先把多格式内容转换成 Markdown，再进入现有 RAG 流程。  
> 状态：v1 已实现；DOCX 异步导入已做端到端验证。  
> 当前决策：
> - 支持 `.md`、`.pdf`、`.docx`、`.xlsx`；不支持 `.doc/.xls/.docm/.xlsm`
> - **不解析图片**，只提取文本和表格
> - **上传后异步重建索引**
> - 继续使用现有 **Chroma + BM25**
> - 不归档原文件；OSS 作为后续可选扩展

---

## 一、设计结论

WeKnora 的做法是“文件 → 解析器 → 内存 Markdown 内容 → 切片 → 索引”。

当前项目的索引链路以 `documents/*.md` 为源文件，所以适配方案是：

```text
PDF / Word / Excel
        │
        ▼
选择解析器
        │
        ▼
解析为内存 Markdown（仅文本/表格，不解析图片）
        │
        ▼
规范化 Markdown
        │
        ▼
原子写入 documents/*.md
        │
        ▼
现有切片 / Chroma / BM25 / Reranker 链路
```

### 为什么不改现有 Markdown 切片

现有链路已经支持：

- YAML Front Matter；
- 标题切片；
- 普通切片和父子切片；
- chunk_id、内容指纹、manifest；
- Chroma + BM25 双路召回；
- 索引状态检查和重建。

多格式导入只负责**生成合格的 Markdown**，不重写切片逻辑。

---

## 二、整体流程图

```text
管理员选择文件
  │
  ▼
扩展名 / MIME / magic 校验
  │
  ├─ 不支持 → 415
  ├─ 超限   → 413
  └─ 通过
       │
       ▼
按扩展名选择 Parser
  ├─ MarkdownParser
  ├─ PdfParser
  ├─ DocxParser
  └─ XlsxParser
       │
       ▼
ParsedDocument
  ├─ markdown
  ├─ title
  ├─ metadata
  └─ warnings
       │
       ▼
Markdown 规范化
  ├─ 统一换行/BOM
  ├─ 标题层级
  ├─ 表格转 Markdown
  └─ Front Matter
       │
       ▼
生成安全文件名 + 冲突检查
       │
       ▼
原子写 documents/<name>.md
（当前不归档原文件；仅记录源文件元数据）
       │
       ▼
写 rag_documents（status=indexing）
       │
       ▼
提交后台索引任务（202）
       │
       ▼
后台 worker：rebuild_engine(force=True)
  ├─ Chroma 向量索引
  ├─ BM25 关键词索引
  └─ manifest / chunk 状态
       │
       ▼
更新文档状态 / 索引任务状态
       │
       ▼
前端轮询 index-jobs，刷新列表和索引状态
```

失败策略：

```text
解析失败 → 不写文件、不写数据库
写文件失败 → 清理临时文件
后台索引失败 → 文档标记 failed，保留源文件供重试
```

---

## 三、解析器接口

新增目录：

```text
app/rag_import/
├── __init__.py
├── base.py
├── markdown_parser.py
├── pdf_parser.py
├── docx_parser.py
├── xlsx_parser.py
├── normalizer.py
└── validation.py
```

核心数据结构：

```python
@dataclass
class ParsedDocument:
    markdown: str
    title: str
    source_type: str          # markdown/pdf/docx/xlsx
    source_filename: str
    parser_name: str
    parser_version: str
    warnings: list[str]
    metadata: dict
```

接口：

```python
class DocumentParser(Protocol):
    extensions: tuple[str, ...]
    def parse(self, filename: str, content: bytes) -> ParsedDocument: ...
```

解析器注册表：

```python
PARSERS = {
    ".md": MarkdownParser(),
    ".pdf": PdfParser(),
    ".docx": DocxParser(),
    ".xlsx": XlsxParser(),
}
```

第一版不支持旧格式：

```text
.doc / .xls / .docm / .xlsm
```

应返回明确错误，不要静默失败。

---

## 四、各格式解析策略

### 1. Markdown

- 解码 UTF-8，去除 BOM；
- 统一换行；
- 保留原有 Front Matter 和正文；
- 不重新生成标题；
- 校验非空正文。

### 2. PDF

推荐库：

```text
PyMuPDF（fitz）
pdfplumber（表格增强，可选）
```

处理：

- 逐页提取文本块；
- 根据字号/加粗做轻量标题识别；
- 页边界写 HTML 注释，避免改变现有标题切片规则：

```markdown
<!-- page: 1 -->
```

- 第一版只提取文本，不提取图片；
- 表格暂不做深度结构化，保持 PDF 文本顺序；
- 扫描版 PDF（无文本层）明确提示“未识别到文本，可能需要 OCR”，不做伪成功。

### 3. Word（.docx）

推荐库：

```text
python-docx
```

处理：

- 按文档顺序遍历段落和表格；
- `Heading 1/2/3` → Markdown 标题；
- 普通段落 → 文本段落；
- 表格 → Markdown 表格；
- 不解析图片，图片只记录数量到转换警告；
- 列表、加粗、斜体做基础保留。

### 4. Excel（.xlsx）

推荐库：

```text
openpyxl
```

处理：

- 每个 Sheet 转一个二级标题：

```markdown
## Sheet: 预算表
```

- 单元格区域转 Markdown 表格；
- `data_only=True` 读取缓存值，不执行公式；
- 空行/空列压缩；
- 合并单元格按左上角值填充；
- 超出行/列/Sheet 限制时截断并写 warning。

## 五、Markdown 规范化

新增 `normalizer.py`：

1. 统一 `\r\n` → `\n`；
2. 去除 BOM；
3. 压缩连续空行（最多 2 个）；
4. 确保标题层级从 `#` 开始；
5. 表格单元格转义 `|` 和换行；
6. 不生成图片引用；
7. 为生成文档补 Front Matter：

```yaml
---
title: "原文件名"
source_type: pdf
source_filename: "report.pdf"
parser: pymupdf
parser_version: "1"
converted_at: "2026-12-01T..."
---
```

Markdown 上传保持原文，不强行重写 Front Matter。

### 5.1 文件级规范

当前 Markdown 知识源必须满足：

| 项目 | 规范 |
|---|---|
| 编码 | UTF-8 |
| BOM | 允许，读取时去除 |
| 换行 | `\n` 或 `\r\n`，读取后统一为 `\n` |
| 文件扩展名 | `.md` |
| 空文档 | 拒绝 |
| 大小 | 受 `RAG_MAX_FILE_SIZE_MB` 限制，当前默认 30MB |
| Front Matter | 可选；存在时必须是 YAML 键值对象 |
| 正文 | 必须包含非空内容 |
| 图片 | 当前版本不解析、不索引图片 |

### 5.2 Front Matter 规范

标准结构：

```yaml
---
title: "恋爱常见问题 - 暧昧篇"
description: "面向暧昧阶段用户的关系确认与沟通指南。"
category: "情感解惑"
topics:
  - "关系确认"
  - "沟通表达"
audience:
  - "处于暧昧关系中的用户"
language: "zh-CN"
version: "1.0"
source_type: "curated"
---
```

约束：

```text
Front Matter 最大 16KB
最多 32 个字段
字段名最长 64 字符
单个值最长 1000 字符
最多 128 个元数据项
嵌套深度最多 4 层
不允许控制字符
```

Front Matter 只作为切片元数据继承，**不会进入正文**，避免 title/status/category 被当成知识片段参与召回。

### 5.3 正文结构规范

推荐：

```markdown
# 文档标题

## 一级章节

正文段落。

### 二级小节

| 列 A | 列 B |
| --- | --- |
| 值 1 | 值 2 |

## 下一个章节
```

规则：

- 一级标题 `#` 进入 `document_title`；
- 二级标题 `##` 进入 `section_title`；
- 标题保留在正文中，使标题语义也参与 Embedding 和 BM25；
- 表格使用 GitHub Flavored Markdown 表格；
- 代码块使用 fenced code block；
- 不使用图片语法作为知识内容；
- PDF 解析会产生：

```markdown
<!-- page: 1 -->
```

页面注释只用于保留页边界，不改变现有标题切片规则。

### 5.4 正文切分逻辑

当前切分实现在：

```text
app/llm/rag.py
  └── split_markdown_text()
```

流程：

```text
Markdown 原文
  │
  ▼
parse_markdown_document()
  ├─ 提取 YAML Front Matter
  └─ 正文去掉 Front Matter
  │
  ▼
MarkdownHeaderTextSplitter
  ├─ #  → document_title
  └─ ## → section_title
       │
       ▼
每个标题块是否 >= 600 字符？
  ├─ 否 → 直接作为 chunk
  └─ 是 → RecursiveCharacterTextSplitter
            chunk_size=600
            chunk_overlap=50
            separators=["\n\n", "\n", "。", "，", " ", ""]
       │
       ▼
为每个 chunk 生成元数据
  ├─ 继承文档 Front Matter
  ├─ 覆盖 document_title / section_title
  ├─ chunk_index
  ├─ char_count
  ├─ content_sha256
  └─ chunk_id
```

### 5.5 chunk 元数据

每个切片包含：

```text
source
document_title
section_title
chunk_index
char_count
content_sha256
chunk_id
```

`chunk_id` 计算：

```text
sha256(source + "\0" + chunk_index + "\0" + content_sha256)[:24]
```

作用：

- 同一版本可重复生成相同 ID；
- 文件改名、切片位置变化或正文变化会产生新 ID；
- MySQL 的 `chunk_id` / `vector_id` 与 Chroma record ID 可直接核对。

### 5.6 不同格式的切分效果

| 来源 | 标题结构 | 切分效果 |
|---|---|---|
| Markdown | 保留 `#` / `##` | 标题切片 + 长块递归切分 |
| Word `.docx` | Heading 样式转 `#` / `##` | 标题切片 + 长块递归切分 |
| Excel `.xlsx` | 每个 Sheet 生成 `## Sheet: ...` | 按 Sheet 形成章节 |
| PDF | 暂无可靠标题识别，只保留页注释 | 主要是 600 字符递归切分 |

PDF 第一版没有做字体级标题识别，所以 PDF 的章节粒度弱于 Word/Markdown。这是当前实现的已知限制。

---

## 六、存储设计

### 1. 保留 Markdown 作为索引源

生成文件：

```text
documents/<safe-name>.md
```

如果同名：

```text
report.pdf  → report.md
report.pdf  → report-1.md
```

在 `_mutation_lock` 内检查冲突，不覆盖已有文件。

### 2. 原文件：当前不归档

当前版本**不保存原始 PDF/Word/Excel 文件**，只保存：

```text
source_type
source_filename
source_sha256
source_file_size
parser_name
parser_version
conversion_warnings
```

这样做的好处：

- 不增加原文件存储和备份成本；
- 不引入原文件下载权限和宏/嵌入对象风险；
- 索引仍然只依赖生成的 Markdown；
- 源文件指纹仍可用于审计和重复上传判断。

限制：

- Parser 升级后无法自动重新解析，需要重新上传；
- 无法提供原文件下载；
- 解析结果有问题时，只能看生成后的 Markdown 和日志。

### 3. 后续 OSS 扩展

如果后续需要归档原文件，建议通过对象存储实现，而不是放在应用服务器磁盘：

```text
管理员上传
  → 解析并生成 Markdown
  → 原文件写入 OSS
  → 数据库记录 original_object_key
  → 索引仍只读 documents/*.md
```

建议的 OSS 抽象：

```python
class ObjectStorage(Protocol):
    def put(self, key: str, content: bytes, content_type: str) -> str: ...
    def delete(self, key: str) -> None: ...
    def signed_url(self, key: str, expires: int) -> str: ...
```

OSS key 设计：

```text
rag/originals/<source_sha256>.<ext>
```

数据库预留字段：

```text
original_storage     # local / oss / none
original_object_key  # OSS object key
```

启用方式：

```dotenv
RAG_ORIGINALS_ENABLED=0
RAG_ORIGINAL_STORAGE=none
RAG_OSS_BUCKET=
RAG_OSS_PREFIX=rag/originals/
```

后续启用 OSS 时：

- 原文件下载使用短期签名 URL；
- 删除文档时同步删除 OSS 对象；
- 原文件不参与 Chroma/BM25 扫描；
- 原文件访问仅管理员；
- 可增加生命周期规则和归档存储类型；
- 如果原文件包含敏感内容，需单独配置保留期和访问审计。

> 当前实现不引入 OSS SDK；先把扩展点留在存储接口和数据库字段中。

---

## 七、数据库变更

新增迁移：

```text
20261201_0005_rag_import_sources.py
```

`rag_documents` 增加：

| 字段 | 作用 |
|---|---|
| `source_type` | markdown / pdf / docx / xlsx |
| `source_filename` | 原始文件名 |
| `source_sha256` | 原始文件内容指纹 |
| `source_file_size` | 原始文件大小 |
| `original_storage` | 预留：none / local / oss；当前为 none |
| `original_object_key` | 预留：OSS object key；当前为空 |
| `parser_name` | 解析器名称 |
| `parser_version` | 解析器版本 |
| `conversion_warnings` | JSON 数组，解析警告 |

保留现有字段：

```text
filename         生成后的 Markdown 文件名
sha256           生成 Markdown 的内容指纹
file_size        生成 Markdown 的大小
document_metadata
```

---

## 八、API 设计

复用现有接口：

```text
POST /api/admin/rag/documents
```

请求：

```text
multipart/form-data
file=<PDF/DOCX/XLSX/MD>
```

响应新增：

```json
{
  "document": {
    "filename": "report.md",
    "status": "indexing",
    "source_type": "pdf",
    "source_filename": "report.pdf",
    "parser_name": "pymupdf",
    "conversion_warnings": []
  },
  "index_job": {
    "job_id": "...",
    "status": "queued"
  }
}
```

上传成功返回 **202 Accepted**，索引在后台构建。

新增：

```text
GET /api/admin/rag/index-jobs/<job_id>
```

返回：

```json
{
  "job_id": "...",
  "document_id": 12,
  "status": "queued|running|succeeded|failed|cancelled",
  "error": null
}
```

`GET /documents/<id>/original` 保留为未来 OSS 原文件下载接口；当前固定返回 404。

错误码：

```text
RAG_FILE_TYPE_UNSUPPORTED   415
RAG_FILE_TOO_LARGE          413
RAG_FILE_CORRUPTED          422
RAG_PARSE_FAILED            422
RAG_PARSE_EMPTY             422
RAG_PARSE_LIMIT             422
RAG_DOCUMENT_EXISTS         409
RAG_REBUILD_FAILED          500
```

---

## 九、前端交互

### 上传入口

现有 `RagAdmin.vue` 文件选择器扩展：

```text
accept=".md,.pdf,.docx,.xlsx"
```

按钮文案改为：

```text
导入文件
```

### 进度步骤

从 4 步扩展到 5 步：

```text
校验文件 → 解析转换 → 写入文档 → 后台构建索引 → 刷新
```

解析大 PDF/Excel 时显示“正在解析并转换”，使用 indeterminate 进度，不假装百分比。  
上传返回 202 后，前端轮询 `/index-jobs/<job_id>`；成功后再刷新文档和索引状态。

### 文档列表

显示来源徽标：

```text
MD / PDF / DOCX / XLSX
```

详情区域新增：

- 原始文件名；
- Parser；
- 转换警告；
- 原文件下载按钮：仅当未来存在 original_object_key 时显示；
- 生成后的 Markdown 预览（现有 content 视图）。

---

## 十、事务与回滚

保持现有“补偿事务”思路：

```text
1. 解析（锁外，可耗时）
2. 获得 _mutation_lock
3. 检查文件名冲突
4. 写 Markdown 临时文件
5. 原子 replace
6. create_document(status=indexing)
7. 提交后台索引任务，返回 202
8. 后台任务成功：update_index_results；失败：mark_document_error
9. 上传阶段失败：删除新文件/记录，恢复旧索引
```

解析阶段失败不应持有锁。

索引重建失败时：

- 删除新生成的 Markdown；
- 删除数据库记录；
- 恢复已初始化索引。

---

## 十一、限制与安全

新增配置：

```dotenv
RAG_MAX_FILE_SIZE_MB=30
MAX_REQUEST_SIZE_MB=40
RAG_MAX_PDF_PAGES=300
RAG_MAX_DOCX_PARAGRAPHS=5000
RAG_MAX_XLSX_SHEETS=20
RAG_MAX_XLSX_ROWS=5000
RAG_PARSE_TIMEOUT_SECONDS=60
```

校验：

- 扩展名 + MIME + magic bytes；
- PDF 加密/损坏拒绝；
- Office 文件使用 zip 结构检查，限制解压后文件数和大小，防 zip bomb；
- 禁止 `.docm/.xlsm` 宏文件；
- Excel 不执行公式，只读缓存值；
- 不自动抓取 PDF/Word 中的外部链接；
- 不解析图片，避免图片炸弹和视觉模型依赖；
- 文件名安全化，禁止路径穿越；
- 生成的 Markdown 仍经过现有 XSS 清洗和切片校验。

---

## 十二、异步索引限制

配置：

```dotenv
RAG_INDEX_ASYNC=1
```

当前异步任务使用应用进程内的单 worker 队列：

```text
ThreadPoolExecutor(max_workers=1)
  + 内存 job 状态
```

特点：

- 上传立即返回 202；
- 多个导入按队列串行重建；
- 前端轮询 `GET /api/admin/rag/index-jobs/<job_id>`；
- 服务重启后，内存中的 job 状态会丢失，处于 `indexing` 的文档需要管理员手动检查并重建；
- 多进程部署时每个进程都有自己的队列，后续应升级为 Redis/Celery 或独立任务队列。

当前仍使用现有 Chroma，不切换到 PostgreSQL + pgvector。

---

## 十三、测试计划

### 解析器单测

- Markdown 正常/空文件/BOM/CRLF；
- PDF 多页、标题、表格、无文本层、损坏、加密；
- DOCX 标题、段落、表格、空文档；
- XLSX 多 Sheet、空行、合并单元格、公式缓存、超限；
- 文件名冲突、中文文件名、非法字符。

### API / 集成

- 上传 PDF/DOCX/XLSX/MD；
- 解析失败不落库；
- 上传返回 202 和 job_id；
- 后台索引任务成功/失败状态；
- 索引失败时文档标记 failed；
- 同名冲突；
- 管理员权限校验。

### RAG

- 生成 Markdown 后切片数量正确；
- Chroma/BM25 索引状态 UP_TO_DATE；
- 检索能命中导入内容；
- 删除后索引同步。

### 前端

- 文件类型选择；
- 解析进度；
- 警告展示；
- 来源徽标；
- 上传后轮询索引任务并刷新列表；
- 原文件下载按钮在无 original_object_key 时不显示。

---

## 十四、实施阶段

| 阶段 | 内容 | 预计 |
|---|---|---|
| 1 | Parser 接口、Markdown 直通、normalizer | 0.5–1 天 |
| 2 | PDF / DOCX / XLSX 解析器 | 2–3 天 |
| 3 | 存储、数据库迁移、上传 API、异步索引任务 | 2–3 天 |
| 4 | 前端上传/来源/警告 | 1 天 |
| 5 | 测试、索引回归、文档 | 1–2 天 |
| 6 | （后续）OSS 原文件归档 | 2–3 天 |

MVP 约 **5–7 天**；表格增强可再加 **1–2 天**。

---

## 十五、实现验证

已完成：

- Markdown / PDF / DOCX / XLSX 解析器单元测试；
- 上传 Markdown 的同步兼容路径；
- 上传 DOCX 返回 202、后台任务从 `running` 到 `succeeded`；
- 生成 `rag-import-test.md`，chunk_count=1；
- 索引状态达到 `UP_TO_DATE`；
- 删除测试文档后索引恢复为 5 份知识文档；
- 前端 `npm run build` 通过；
- 后端全量测试 91 个通过，3 个 MySQL 集成测试跳过。

验证环境仍使用现有 Chroma + BM25，不涉及 PostgreSQL + pgvector。

---

## 十六、已确认的实现边界

1. 只支持 `.docx/.xlsx` 作为 Office 格式，PDF 和 Markdown 继续支持；
2. 当前不归档原文件；后续通过 OSS 扩展；
3. 不支持图片解析，只提取文本和表格；
4. 上传后异步重建索引，前端轮询 job 状态；
5. 继续使用现有 Chroma，不把 PostgreSQL + pgvector 迁移绑定到本功能。


---

## 十七、WeKnora 源码借鉴分析

参考源码：

- [WeKnora / docreader/parser/base_parser.py](https://github.com/Tencent/WeKnora/blob/main/docreader/parser/base_parser.py)
- [WeKnora / docreader/parser/parser.py](https://github.com/Tencent/WeKnora/blob/main/docreader/parser/parser.py)
- [WeKnora / docreader/parser/registry.py](https://github.com/Tencent/WeKnora/blob/main/docreader/parser/registry.py)
- [WeKnora / docreader/parser/chain_parser.py](https://github.com/Tencent/WeKnora/blob/main/docreader/parser/chain_parser.py)
- [WeKnora / docreader/parser/markdown_parser.py](https://github.com/Tencent/WeKnora/blob/main/docreader/parser/markdown_parser.py)
- [WeKnora / docreader/parser/docx_parser.py](https://github.com/Tencent/WeKnora/blob/main/docreader/parser/docx_parser.py)
- [WeKnora / docreader/parser/excel_parser.py](https://github.com/Tencent/WeKnora/blob/main/docreader/parser/excel_parser.py)

### 1. 借鉴的部分

#### 1.1 Parser 只负责“文件 → Markdown”

WeKnora 的 `BaseParser` 注释明确说明：

> BaseParser only extracts markdown text and raw image references.  
> Chunking, image storage, OCR, and VLM caption are handled by the Go App module.

当前实现借鉴了这个边界：

```text
app/rag_import/*        → 只负责解析为 Markdown
app/llm/rag.py          → 负责切片、Chroma、BM25、Reranker
```

所以当前实现没有把 PDF/Word/Excel 的切片逻辑分别写一遍，而是先统一为 Markdown，再复用现有 RAG 链路。

#### 1.2 按格式选择 Parser

WeKnora 的 `Parser` + `registry` 按文件类型选择解析器。  
当前实现对应为：

```text
app/rag_import/__init__.py
  └── _parser_for(suffix)
        ├── .md   → MarkdownParser
        ├── .pdf  → PdfParser
        ├── .docx → DocxParser
        └── .xlsx → XlsxParser
```

#### 1.3 文件类型与 magic 校验

WeKnora 的 `detect_effective_file_type()` 会检查 OLE Compound File magic，处理“旧 DOC 被改名为 DOCX”的情况。

当前实现借鉴了“不能只信扩展名”的思路：

```text
扩展名
  + MIME
  + PDF 文件头 %PDF-
  + OOXML ZIP 结构 / [Content_Types].xml
```

但没有实现“旧 DOC 自动回退到 DOC parser”，因为当前版本明确不支持 `.doc`。

#### 1.4 Markdown 作为统一中间格式

WeKnora 的 `MarkdownParser` 会处理表格、图片和 Markdown 规范化；当前实现保留“统一 Markdown”的设计，但：

- 不提取图片；
- 不做图片 base64 / MinIO；
- 只做表格转 Markdown 和基础规范化。

#### 1.5 解析与索引解耦

WeKnora 把解析服务（DocReader）和后续索引/应用逻辑分开。  
当前实现是同一 Flask 进程内的模块拆分：

```text
rag_import（解析）
  → documents/*.md
  → RAGEngine（切片/Chroma/BM25）
```

没有直接引入 WeKnora 的 gRPC / Go App / MinIO。

### 2. 没有借鉴的部分

| WeKnora 能力 | 当前实现 |
|---|---|
| 图片提取、base64、MinIO 存储 | 不实现 |
| OCR / VLM 图片理解 | 不实现 |
| FirstParser / PipelineParser 多解析器回退 | 只有直接注册表，不做链式回退 |
| 旧 `.doc/.xls` 兼容 | 明确不支持 |
| Excel 合并单元格填充、损坏修复、图片函数过滤 | 第一版未做 |
| DOCX 图片、复杂页面/表格增强 | 第一版只做文本/基础表格 |
| 独立 DocReader gRPC 服务 | 当前是 Flask 内模块 |
| 对象存储归档 | 当前不归档，预留 OSS |

### 3. 结论

当前实现借鉴的是 WeKnora 的**分层思路**，不是源码搬运：

```text
多格式输入
  → 格式专用 Parser
  → 统一 Markdown
  → 统一切片/索引
```

没有照搬它的图片、OCR、MinIO、gRPC 和复杂解析器链。

这是当前项目规模下更合适的取舍：先保证 PDF/Word/Excel 能稳定进入既有 Chroma 链路，再按需要补图片/OCR/OSS。

> 我没有直接搬 WeKnora 的图片、OCR、MinIO 和 gRPC 体系，而是借鉴它“解析器只负责产出 Markdown，后续切片和索引统一处理”的分层方式。当前实现只提取文本和表格，不解析图片，更适合这个项目的 Chroma 链路。
