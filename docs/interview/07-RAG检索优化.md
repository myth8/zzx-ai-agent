# 07 RAG 检索优化：面试深挖

> 简历原文：建立分阶段检索评测，修复中文 BM25 分词、RRF 截断和元数据硬过滤问题；混合检索 Recall@5 从 0.648 提升至 0.875，超过纯向量基线 0.856。
>
> 已有文档：[RAG检索优化全记录](../dev/RAG检索优化全记录.md)、[RAG检索评测报告](../dev/RAG检索评测报告.md)

## 1. 加入前的问题

初始链路：

```text
Chroma Top 10 + BM25 Top 10
  → RRF Top 5
  → Reranker Top 3
```

基线结果：

| 阶段 | Recall@5 | nDCG@5 |
|---|---:|---:|
| 纯向量 | 0.8561 | 0.8138 |
| BM25 | 0.5909 | 0.3928 |
| RRF | 0.6477 | 0.5512 |
| RRF + Reranker | 0.6477 | 0.6439 |

问题：

1. BM25 用 `str.split()`，中文基本没分词；
2. 短查询给 BM25 0.6 权重，反而放大噪声；
3. RRF 只保留 Top 5，截断向量 Top 10 中的正确结果；
4. 去重键用正文前 200 字符，不是 `chunk_id`；
5. 元数据过滤是硬过滤，候选太少时不回退；
6. Reranker 只能重排，不能恢复已丢候选。

## 2. 调研方案

| 方向 | 选项 |
|---|---|
| BM25 中文 | jieba、字符 n-gram、混合 tokenizer |
| 融合 | RRF、加权分数融合、RRF + 更大候选 |
| 权重 | 固定 0.8/0.2、0.5/0.5、0.4/0.6、0.2/0.8 |
| 元数据 | 硬过滤、回退、boost |
| Reranker | 5/8/10 候选、阈值、关闭 |
| 评测 | 单指标、分阶段评测、LLM judge |

## 3. 为什么选当前方案

```dotenv
RAG_BM25_TOKENIZER=char_ngram
RAG_FUSION_TOP_K=10
RAG_RERANK_CANDIDATE_K=8
RAG_VECTOR_WEIGHT=0.4
RAG_BM25_WEIGHT=0.6
RAG_METADATA_FILTER_MIN_CHUNKS=5
```

取舍：

- 字符 n-gram 无新依赖，对中文稳定，先于 jieba；
- Fusion 10 给 Reranker 更多候选；
- `chunk_id` 去重比正文前缀稳定；
- 0.4/0.6 在 BM25 修复后保留向量语义，比 0.8/0.2 更稳；
- 元数据候选不足回退全库，优先保召回；
- Reranker 选 8 个候选，在 Recall 和延迟之间折中。

## 4. 具体实现与实验

### 4.1 中文 BM25

```python
tokens = re.findall(r"[a-z0-9_]+", text)
for run in re.findall(r"[\u4e00-\u9fff]+", text):
    tokens.extend(run[i:i+2] for i in range(len(run) - 1))
```

`BM25Retriever.from_documents(..., preprocess_func=...)` 保证建索引和查询用同一 tokenizer。

### 4.2 RRF + chunk_id

```python
key = doc.metadata.get("chunk_id") or doc.page_content[:200]
score_map[key] += weight / (60 + rank + 1)
```

### 4.3 元数据回退

```text
过滤后 chunks < 5
  → 放弃过滤，回退全库
```

避免“沟通”“安全感”这类主题词把表格/多文档问题误伤。

### 4.4 Reranker 候选

```text
Top 5：Recall 0.8636，p95 518ms
Top 8：Recall 0.8750，p95 439–716ms
Top 10：Recall 0.9053，p95 645ms
```

最终选 8：Recall 已超向量，延迟低于 10。

### 4.5 最终结果

| 指标 | 同轮纯向量 | 最终混合 |
|---|---:|---:|
| Recall@5 | 0.8561 | 0.8750 |
| nDCG@5 | 0.8311 | 0.8819 |
| MRR@5 | 0.8232 | 0.8939 |

## 5. 优劣

优势：

- 混合链路终于超过纯向量；
- 中文 BM25 从短板变成有效召回；
- 元数据回退改善表格/多文档；
- 每项都有分阶段评测和可复现 JSON。

不足：

- 评测集只有 36 条 query；
- multi_doc 仍偏低；
- semantic 样本只有 2 条；
- 没有 answer/refusal 评测；
- p95 波动较大；
- 权重可能对当前语料过拟合。

## 6. 扩展

- 扩展到 80–100 条 query；
- 增加 Faithfulness / Citation / 拒答；
- 多文档专项；
- 稳定 tokenizer 和 RRF 权重；
- Reranker 延迟优化；
- 视结果决定是否保留 RRF。

## 7. 核心代码

| 内容 | 路径 |
|---|---|
| tokenizer / RRF / 回退 / 检索 | `app/llm/rag.py` |
| 评测脚本 | `scripts/evaluate_rag.py` |
| 数据集 | `docs/dev/rag-eval-dataset.json` |
| 结果 | `docs/dev/rag-eval-final.json` |
| 配置 | `app/config.py`、`.env.example` |

## 8. 面试 QA

**Q1：为什么混合检索一开始比向量差？**
A：BM25 中文分词失效、RRF 截断、元数据硬过滤、Reranker 只能重排，四个问题叠加。

**Q2：为什么用字符 n-gram 不用 jieba？**
A：无新依赖、中文稳定、先验证方向；jieba 作为后续可选 tokenizer。

**Q3：为什么权重 0.4/0.6？**
A：修复后 BM25 有效，但不能完全压过向量；0.4/0.6 在同轮 Recall 相同的情况下保留语义能力。

**Q4：为什么 Reranker 选 8 不选 10？**
A：10 的 Recall 更高，但 p95 更差；8 已超过向量，延迟更低。

**Q5：36 条 query 够吗？**
A：不够做最终结论，只够建立第一轮基线；下一步要扩到 80–100 条。

**Q6：怎么避免过拟合？**
A：保留 holdout，按阶段和分类看指标，不只看总分，并记录每轮参数。
