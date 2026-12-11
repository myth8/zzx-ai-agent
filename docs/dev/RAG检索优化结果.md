# RAG 检索优化结果

> 日期：2026-12-02  
> 数据：`docs/dev/rag-eval-dataset.json`（36 条 query，33 条 answerable）  
> 基线：[RAG 检索评测报告](RAG检索评测报告.md)  
> 优化方案：[RAG 检索优化方案](RAG检索优化方案.md)  
> 最终原始数据：[rag-eval-final.json](rag-eval-final.json)

---

## 一、结论

优化后，混合检索已经**不弱于并优于纯向量基线**：

| 指标 | 同轮纯向量阶段 | 优化后混合检索 |
|---|---:|---:|
| Recall@5 | 0.8561 | **0.8750** |
| nDCG@5 | 0.8311 | **0.8819** |
| MRR@5 | 0.8232 | **0.8939** |
| Hit@5 | 0.8788 | **0.9091** |

提升：

```text
Recall@5  +1.89 个百分点
nDCG@5    +5.08 个百分点
MRR@5     +7.07 个百分点
Hit@5     +3.03 个百分点
```

> 注：这里的纯向量阶段也在最终配置下运行，包含元数据回退；与优化前原始基线相比，元数据回退本身也改变了向量阶段的分母。

同时，Reranker 的排序收益也被重新验证：

```text
Fused nDCG@5    = 0.8594
Reranked nDCG@5 = 0.8819
```

---

## 二、最终配置

```dotenv
RAG_BM25_TOKENIZER=char_ngram
RAG_FUSION_TOP_K=10
RAG_RERANK_CANDIDATE_K=8
RAG_RERANK_TOP_K=3
RAG_VECTOR_WEIGHT=0.4
RAG_BM25_WEIGHT=0.6
RAG_METADATA_FILTER_MIN_CHUNKS=5
```

实现位置：

- [app/llm/rag.py](../../zzx-ai-agent-backend/app/llm/rag.py)
- [app/config.py](../../zzx-ai-agent-backend/app/config.py)
- [.env.example](../../zzx-ai-agent-backend/.env.example)
- [scripts/evaluate_rag.py](../../zzx-ai-agent-backend/scripts/evaluate_rag.py)

---

## 三、分阶段实验

### 1. BM25 中文分词

从：

```python
doc.page_content.split()
```

改为：

```text
中文双字 + 英文/数字 token
```

结果：

| 阶段 | Recall@5 | nDCG@5 |
|---|---:|---:|
| 旧 BM25 | 0.5909 | 0.3928 |
| char n-gram BM25 | **0.8561** | **0.8392** |

BM25 从明显短板变成可用召回路径。

### 2. Fusion Top K 与 chunk_id 去重

```text
FUSION_TOP_K: 5 → 10
key: page_content[:200] → chunk_id
```

单看这一项 Recall@5 没有变化（0.8561），但为后续 Reranker 和候选扩展保留了空间。

### 3. RRF 权重

测试：

```text
0.8 / 0.2
0.5 / 0.5
0.4 / 0.6
0.2 / 0.8
```

最终采用：

```text
Vector 0.4 / BM25 0.6
```

原因：

- BM25 修复后已具备有效中文召回；
- 0.4/0.6 比旧规则更稳定；
- 与 0.2/0.8 的最终 Recall 相同，但保留更多向量语义能力。

### 4. 元数据过滤回退

增加：

```text
过滤后候选 < 5 → 回退全库
```

结果：

| 指标 | 回退前 | 回退后 |
|---|---:|---:|
| Fused Recall@5 | 0.8561 | **0.8636** |
| Table Recall@5 | 0.5000 | **1.0000** |
| Multi-doc Recall@5 | 0.1250 | **0.2500** |

这项对表格、多文档问题最有价值。

### 5. Reranker 候选数量

| 候选数 | Recall@5 | nDCG@5 | p95 |
|---:|---:|---:|---:|
| 5 | 0.8636 | 0.8688 | 518ms |
| 8 | **0.8750** | **0.8819** | **439ms / 461ms / 716ms** |
| 10 | 0.9053 | 0.9010 | 645ms |

最终选择 **8**：

- Recall 已高于纯向量；
- 延迟低于 10 候选；
- 本地 CPU 下 p95 有波动，多次运行约 439–716ms。

---

## 四、最终分类型结果

| 类型 | Query | Recall@5 | nDCG@5 |
|---|---:|---:|---:|
| single_doc | 26 | 0.9231 | 0.9231 |
| semantic | 2 | 0.5000 | 0.5000 |
| multi_doc | 2 | 0.4375 | 0.7352 |
| table | 2 | 1.0000 | 0.8155 |
| metadata | 1 | 1.0000 | 1.0000 |
| unanswerable | 3 | - | - |

### 仍然存在的短板

- semantic 只有 2 条，其中 1 条仍被同主题 Markdown 抢占；
- multi_doc 的 chunk 召回仍偏低（0.4375）；
- 3 条无答案问题尚未自动评估拒答；
- PDF 没有可靠标题识别，语义切片弱于 Word/Markdown。

---

## 五、验证

```text
后端：93 个测试通过，3 个 MySQL 集成测试跳过
前端：npm run build 通过
评测：36 条 query
```

新增测试：

- 中文 BM25 双字 tokenizer；
- 元数据过滤候选不足时回退全库；
- Reranker 单例初始化；
- 原 Markdown 上传和异步任务测试。

---

## 六、结论

这轮优化验证了一个重要事实：

> 混合检索是否有效，不取决于“有没有 RRF”，而取决于两路召回是否都有质量，以及融合后是否保留足够候选。

当前版本的改进链路：

```text
中文 BM25
  → Fusion Top 10
  → chunk_id 去重
  → 0.4 / 0.6 权重
  → 元数据回退
  → Reranker Top 8
  → 混合检索优于纯向量
```

后续优先级：

1. multi_doc 专项；
2. 更多 query 和 answer/refusal 评测；
3. Reranker 延迟稳定性和预热策略；
4. 视评测结果决定是否继续保留 RRF。
