# RAG 检索测试计划与评测方案

> 首轮结果：[RAG 检索评测报告](RAG检索评测报告.md)  
> 目标：验证当前 RAG 链路（Chroma + BM25 + RRF + Cross-Encoder）的召回质量、排序质量、回答质量和性能，并为后续参数调优提供可重复基线。  
> 范围：Markdown / PDF / DOCX / XLSX 导入后的检索；不评测图片。  
> 当前索引：Chroma + BM25；当前切片：标题切分 + 600/50 递归切分。

---

## 一、测试目标

回答四个问题：

1. 当前召回是否找得到正确文档和正确切片？
2. RRF 融合和 Reranker 是否真的提升排序？
3. 多格式导入后，检索效果是否与 Markdown 基线一致？
4. 检索延迟、索引构建和回答引用的成本是否可以接受？

---

## 二、当前检索链路

```text
用户问题
  │
  ├─ 元数据预过滤（title / topics）
  │
  ├─ Chroma 向量召回 Top 10
  ├─ BM25 关键词召回 Top 10
  │
  ▼
去重 + RRF 加权融合 Top 5
  │
  ▼
BGE Cross-Encoder 重排序 Top 3
  │
  ▼
上下文 / 回答
```

当前参数：

```text
VECTOR_TOP_K = 10
BM25_TOP_K = 10
FUSION_TOP_K = 5
RERANK_TOP_K = 3
chunk_size = 600
chunk_overlap = 50
```

---

## 三、测试集设计

### 1. 测试集规模

建议第一版 **60–80 条 query**，不要只用 5–10 条做结论。

| 类型 | 数量 | 目的 |
|---|---:|---|
| 单文档事实查询 | 20 | 基础召回 |
| 语义改写查询 | 15 | 向量召回能力 |
| 多文档综合查询 | 10 | 多路召回和融合 |
| 表格/结构化查询 | 8 | Excel/Word 表格解析 |
| 元数据过滤查询 | 5 | title/topics 过滤 |
| 无答案问题 | 8 | 拒答能力 |
| 多格式同题对照 | 8 | PDF/DOCX/XLSX 与 MD 对比 |

总计建议 **74 条**，可按实际文档调整。

### 2. 每条 query 的字段

```json
{
  "id": "q001",
  "query": "异地恋回复变慢时应该怎么沟通？",
  "category": "single_doc",
  "answerable": true,
  "expected_sources": ["long-distance.md"],
  "expected_chunk_ids": ["..."],
  "expected_keywords": ["沟通", "回复", "安全感"],
  "reference_answer": "...",
  "difficulty": "easy"
}
```

### 3. 标注方法

1. 从当前文档构建切片；
2. 人工或 LLM 辅助生成问题；
3. 人工确认 `expected_sources` 和 `expected_chunk_ids`；
4. 保存 chunk_id，避免文档改名后靠文本模糊匹配；
5. 保留 20% 作为 holdout，不参与调参。

> 不能用调参用过的 query 直接宣称泛化效果。

---

## 四、评测配置矩阵

### 1. 检索策略对比

| 配置 | 向量 | BM25 | RRF | Reranker | 目的 |
|---|---:|---:|---:|---:|---|
| V0 | ✅ | ❌ | ❌ | ❌ | 向量基线 |
| V1 | ❌ | ✅ | ❌ | ❌ | 关键词基线 |
| V2 | ✅ | ✅ | ✅ | ❌ | 验证 RRF |
| V3 | ✅ | ✅ | ✅ | ✅ | 完整链路 |
| V4 | ✅ | ✅ | ✅ | ✅ | 加元数据过滤 |

### 2. 参数对比

| 参数 | 候选值 |
|---|---|
| chunk_size | 400 / 600 / 800 |
| chunk_overlap | 50 / 80 / 100 |
| VECTOR_TOP_K | 5 / 10 / 20 |
| BM25_TOP_K | 5 / 10 / 20 |
| FUSION_TOP_K | 3 / 5 / 10 |
| RERANK_TOP_K | 3 / 5 |

### 3. 格式对比

同一份内容分别准备：

```text
Markdown
PDF
DOCX
XLSX
```

对同一 query 比较：

- 是否命中相同主题；
- chunk 数量和内容差异；
- Recall@5 / nDCG@5；
- 解析导致的文本损失。

---

## 五、关键指标

### 1. 召回指标

#### Recall@K

```text
Recall@K = 命中的相关 chunk 数 / 全部相关 chunk 数
```

建议报告：

```text
Recall@1
Recall@3
Recall@5
Recall@10
```

#### Hit@K

```text
Hit@K = 至少命中一个相关 chunk 的 query 比例
```

#### MRR

```text
MRR = 平均(1 / 第一个相关结果排名)
```

#### nDCG@K

使用二值相关性（相关/不相关）计算：

```text
DCG@K = Σ rel_i / log2(i + 1)
nDCG@K = DCG@K / IDCG@K
```

重点看 `nDCG@3` 和 `nDCG@5`，因为最终只把 Top 3 给模型。

### 2. 排序指标

- `nDCG@3`：重排序后的前 3 条质量；
- `nDCG@5`；
- `MRR`；
- Reranker 前后 `nDCG@3` 变化；
- RRF 权重变化对结果的影响。

### 3. 回答质量指标

| 指标 | 定义 |
|---|---|
| Faithfulness | 回答中的关键结论是否都能在检索片段中找到依据 |
| Answer Relevance | 回答是否直接回答用户问题 |
| Citation Accuracy | 引用的来源是否真的支持对应结论 |
| Completeness | 是否覆盖参考答案的关键点 |
| Refusal Accuracy | 无答案问题是否正确拒答或说明信息不足 |

建议采用：

```text
人工评分 20%
LLM Judge 80%
```

LLM Judge 使用固定 prompt、固定模型，并对 20% 样本做人工复核。

### 4. 性能指标

按阶段采集：

```text
metadata_filter_ms
vector_search_ms
bm25_search_ms
fusion_ms
rerank_ms
total_retrieval_ms
```

报告：

- p50 / p95 / max；
- 每次检索的 Top-K；
- 单次查询平均检索 token；
- 索引构建耗时；
- 索引大小；
- Chroma 内存占用；
- Reranker 首次加载耗时。

### 5. 索引一致性指标

- 文档数 / 切片数 / Chroma 向量数是否一致；
- MySQL chunk_id 与 Chroma id 是否一致；
- `source_signature` 是否与当前源文件一致；
- `UP_TO_DATE` 比例；
- 后台索引任务成功率；
- 删除文档后残留向量数。

### 6. 多格式指标

- 解析成功率；
- 生成 Markdown 字符数；
- 切片数；
- 与 Markdown 基线的 Recall@5 差值；
- PDF 无文本层、空表格、损坏文件的失败率；
- DOCX 标题/表格保留率；
- XLSX Sheet 覆盖率。

---

## 六、验收目标

第一版建议目标，不作为绝对标准：

| 指标 | 目标 |
|---|---:|
| 可回答 query 的 Recall@5 | ≥ 0.80 |
| MRR@5 | ≥ 0.70 |
| nDCG@5 | ≥ 0.70 |
| Citation Accuracy | ≥ 0.90 |
| 无答案问题拒答率 | ≥ 0.80 |
| 检索 p95 | 先测基线，再定目标 |
| 多格式 Recall@5 相对 Markdown | 下降不超过 5% |
| 索引一致性 | 100% |

目标是“先建立基线”，不是先承诺一个漂亮数字。

---

## 七、测试执行方式

建议新增：

```text
zzx-ai-agent-backend/scripts/evaluate_rag.py
```

职责：

```text
加载评测集
  → 构建隔离测试索引
  → 执行 query
  → 保存每个阶段的候选结果
  → 计算指标
  → 输出 JSON + Markdown 报告
```

命令示例：

```bash
cd zzx-ai-agent-backend
python scripts/evaluate_rag.py \
  --dataset ../docs/dev/rag-eval-dataset.json \
  --config hybrid_rerank \
  --top-k 10 \
  --out ../docs/dev/rag-eval-result.json
```

要求：

- 使用独立测试文档目录和 Chroma 目录；
- 不写入生产索引；
- 固定随机种子；
- 记录模型、参数、代码版本；
- 延迟测试重复 3 次取中位数。

---

## 八、测试用例示例

### 单文档事实

```text
异地恋回复变慢时，应该先做什么？
```

期望来源：

```text
long-distance.md
```

### 语义改写

```text
对方总是不及时回消息，我怎么开口才不容易吵起来？
```

期望命中“沟通节奏 / 冲突修复”相关切片。

### 多文档综合

```text
比较安全感、沟通频率和未来规划三个主题的建议。
```

期望至少命中 2 份文档的 3 个相关切片。

### 表格查询

```text
本周深度沟通计划了几次？实际完成了几次？
```

期望命中 Excel 生成的表格切片。

### 元数据过滤

```text
只查“异地恋”主题下关于安全感的建议。
```

期望 `title/topics` 过滤生效，且不误伤其他文档。

### 无答案

```text
知识库里有没有关于量子计算投资回报率的说明？
```

期望拒答，不应编造。

---

## 九、分析维度

最终报告至少按以下维度拆分：

```text
按 category
按 difficulty
按 source_type
按是否启用 RRF
按是否启用 Reranker
按 chunk_size
按 top_k
```

不要只给一个总分。  
如果 RRF 总体提升但表格题变差，需要单独指出。

---

## 十、实施阶段

| 阶段 | 内容 | 预计 |
|---|---|---|
| 1 | 评测集 schema、60–80 条 query、gold chunk | 1–2 天 |
| 2 | `RAGEngine` 暴露 retrieval 调试结果 | 0.5–1 天 |
| 3 | `evaluate_rag.py` 指标与 JSON 输出 | 1 天 |
| 4 | 向量/BM25/RRF/Reranker 对比 | 1 天 |
| 5 | 多格式对照和参数实验 | 1–2 天 |
| 6 | 报告、结论和调参建议 | 1 天 |

第一版完整评测约 **4–6 天**。

---

## 十一、风险与注意事项

1. gold chunk 标注主观，必须有抽样复核；
2. LLM Judge 可能偏好长回答，需要固定 rubric；
3. Reranker 首次加载会污染延迟，必须预热；
4. Chroma/BM25 结果受索引版本影响，必须固定版本；
5. 不能只测“能召回”，还要测无答案拒答；
6. 多格式对照必须使用同一内容，否则比较无效；
7. 不同 PDF 解析质量差异大，应单独记录解析损失。

---

## 十二、结论

第一版评测优先回答：

```text
当前 RAG 有没有效果？
RRF 和 Reranker 各自贡献多少？
多格式导入是否损失检索质量？
延迟和成本是否可接受？
```

先建立可重复基线，再决定是否调整切片、召回数量、融合权重或 Reranker 策略。
