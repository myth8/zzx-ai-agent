# RAG 检索评测报告

> 测试时间：2026-12-01  
> 数据集：`docs/dev/rag-eval-dataset.json`  
> 结果：`docs/dev/rag-eval-result.json` / `docs/dev/rag-eval-result.md`  
> 被测链路：Chroma + BM25 + RRF + Cross-Encoder  
> 索引：独立临时 Chroma，不影响生产索引。  
> 优化后结果：[RAG 检索优化结果](RAG检索优化结果.md)

---

## 一、结论先说

当前第一轮基线最重要的发现是：

> **在当前数据、切片和参数下，纯向量检索明显优于 BM25、RRF 融合和当前 Reranker。**

也就是说，Chroma + BM25 + RRF + Cross-Encoder 这条完整链路目前没有被数据证明优于最简单的向量召回。

| 阶段 | Recall@5 | nDCG@5 | MRR@5 |
|---|---:|---:|---:|
| Vector only | **0.8561** | **0.8138** | **0.8005** |
| BM25 only | 0.5909 | 0.3928 | 0.3288 |
| Vector + BM25 + RRF | 0.6477 | 0.5512 | 0.5202 |
| + Cross-Encoder | 0.6477 | 0.6439 | 0.6515 |

Reranker 提升了 MRR 和 nDCG，但没有提升 Recall@5，且整体仍低于纯向量。

---

## 二、测试设置

```text
Queries：36
Answerable：33
Unanswerable：3
文档：9 份 Markdown
切片：34 个
chunk_size：600
chunk_overlap：50
VECTOR_TOP_K：10
BM25_TOP_K：10
FUSION_TOP_K：5
RERANK_TOP_K：3（评测调用 top_k=10，便于统计 @5/@10）
```

测试集分布：

| 类型 | 数量 |
|---|---:|
| single_doc | 26 |
| semantic | 2 |
| multi_doc | 2 |
| table | 2 |
| metadata | 1 |
| unanswerable | 3 |

> 当前是第一轮 36 条小样本基线，不等于最终大规模评测。

---

## 三、分阶段结果

### Recall@5

```text
Vector only         0.8561
BM25 only           0.5909
Fused (RRF)         0.6477
Reranked            0.6477
```

### nDCG@5

```text
Vector only         0.8138
BM25 only           0.3928
Fused (RRF)         0.5512
Reranked            0.6439
```

### Hit@5

```text
Vector only         0.8788
BM25 only           0.6061
Fused (RRF)         0.6667
Reranked            0.6667
```

### MRR@5

```text
Vector only         0.8005
BM25 only           0.3288
Fused (RRF)         0.5202
Reranked            0.6515
```

### 分类型

| 类型 | Reranked Recall@5 | Reranked nDCG@5 |
|---|---:|---:|
| single_doc | 0.6538 | 0.6538 |
| semantic | 1.0000 | 0.8155 |
| multi_doc | 0.1875 | 0.3082 |
| table | 0.5000 | 0.5000 |
| metadata | 1.0000 | 1.0000 |
| unanswerable | - | - |

multi_doc 和 table 是当前最明显的短板。

---

## 四、为什么 RRF / Reranker 没有超过向量基线

### 1. BM25 中文分词效果有限

当前 BM25 使用：

```python
doc.page_content.split()
```

这对中文没有真正分词，只是按空格切分。中文文本几乎没有空格，导致 BM25 的关键词匹配能力偏弱。

BM25 alone 的 Recall@5 只有 **0.5909**，明显低于向量。

### 2. 短查询给 BM25 更高权重

当前权重：

```text
len(query) < 20  → 向量 0.4 / BM25 0.6
len(query) >= 20 → 向量 0.7 / BM25 0.3
```

短查询本应更依赖关键词，但当前 BM25 分词质量不足，提高 BM25 权重反而会伤害结果。

### 3. RRF 只保留 Fusion Top 5

向量 Top 10 中的正确结果可能在 RRF 后掉出前 5，导致：

```text
Vector Recall@10 = 0.8636
Vector Recall@5  = 0.8561
Fused Recall@5   = 0.6477
```

正确结果并没有被向量漏掉，而是被融合和截断丢掉了。

### 4. Reranker 只能重排候选，不能找回候选

Reranker 对已进入 Fusion Top 5 的候选做重排：

- MRR 从 0.5202 提升到 0.6515；
- nDCG@5 从 0.5512 提升到 0.6439；
- 但 Recall@5 仍是 0.6477。

说明 Reranker 有一定排序能力，但无法恢复 RRF 已经丢掉的正确切片。

### 5. 元数据预过滤过于激进

例如：

```text
“本周深度沟通计划和实际完成分别是几次？”
```

期望命中 Excel 文档，但检索结果被 `01-markdown-guide.md` 的“沟通”主题抢占。  
元数据过滤或主题词匹配可能排除了本应参与召回的文档。

多文档问题也出现类似情况：

```text
“安全感、沟通频率和未来规划三个方面分别有什么建议？”
```

期望跨文档命中，但 Reranked Recall@5 只有 0.1875。

---

## 五、延迟

```text
retrieval p50：108ms
retrieval p95：309ms
max：7701ms
```

说明：

- 正常查询在百毫秒级；
- 最大值来自 Cross-Encoder 首次加载/首次推理；
- 生产环境必须预热 Reranker；
- 若 Reranker 不可用，当前会回退到融合顺序。

---

## 六、下一步建议

### P0：先修 BM25 中文分词

建议：

- 使用 jieba / 字符 n-gram / 中文 tokenizer；
- 不要直接用 `.split()`；
- 对比 BM25@5、Fused@5 是否提升。

### P0：RRF 保留更多候选

当前：

```text
FUSION_TOP_K = 5
```

建议先测试：

```text
FUSION_TOP_K = 10
RERANK_TOP_K = 5
```

观察是否能恢复 Vector Top 10 中的正确结果。

### P1：调整 RRF 权重

建议实验：

```text
0.8 / 0.2
0.7 / 0.3
0.6 / 0.4
```

不要假设“向量 + BM25”一定优于向量；用数据决定。

### P1：元数据过滤降级策略

当元数据过滤导致候选数过少或召回明显下降时，应回退到全库检索。

### P1：Multi-doc / Table 专项

- 增加跨文档 query；
- 检查表格切片是否保留表头；
- 让表格 query 优先匹配 `source` 和 `sheet` 相关元数据；
- 不要把“沟通”这种高频词当成硬过滤条件。

### P2：回答质量评测

本轮只评测检索，没有评测：

- Faithfulness；
- Citation Accuracy；
- 无答案拒答。

下一轮应加入 LLM Judge + 人工抽样。

---

## 七、测试限制

1. 只有 36 条 query，样本较小；
2. gold 由 source + section term 映射到当前 chunk_id，存在标注误差；
3. 3 条无答案问题只测了检索，没有自动判断拒答；
4. 没有做多种 chunk_size/top_k 的完整矩阵；
5. 只运行一轮，未做多次重复的稳定性分析；
6. 首次 Reranker 加载造成最大延迟 7.7s，不能代表稳态。

---

## 八、总结

当前基线：

```text
Vector only 是目前最强召回基线
BM25 中文分词不足
RRF 当前参数伤害了向量召回
Reranker 改善了排序但没有恢复丢失候选
multi_doc / table 是主要短板
```

因此下一步不是继续加功能，而是先做：

```text
中文 BM25
Fusion Top K
RRF 权重
元数据过滤回退
```

这四个点的对照实验，再决定是否保留当前混合检索策略。
