# Agent 规划能力性能对比报告

> 测试时间：2026-11-30  
> 测试对象：`planning_interval=0` vs `planning_interval=3`  
> 引擎：ToolCallingAgent、CodeAgent  
> 模型：`deepseek-chat`  
> 原始数据：
>
> - `docs/dev/planning-benchmark-off.json`
> - `docs/dev/planning-benchmark-on.json`
> - `docs/dev/planning-long-off.json`
> - `docs/dev/planning-long-on.json`

---

## 一、测试目的

验证 Planning 在两类任务上的实际影响：

1. **短任务**：简单问答、单工具、多工具、RAG、技能；
2. **长任务**：30 天计划、多文档对比、周末出行、内容运营、成本对比。

重点回答：

- Planning 是否减少 action steps？
- Planning 的额外 token 是否被减少的步骤抵消？
- Planning 是否增加端到端耗时？
- ToolCalling 和 CodeAgent 谁更受益？

---

## 二、实验设置

```text
引擎：toolcalling、code
模式：planning_interval=0、planning_interval=3
重复：每个任务/引擎/模式 3 次
短任务：7 个
长任务：5 个
总运行：7×2×3×2 + 5×2×3×2 = 144 次
```

控制变量：

- 同一模型 `deepseek-chat`；
- 同一温度 `0.7`；
- 同一 `max_steps=15`；
- 同一工具集；
- 同机串行执行；
- 运行前预热 RAG、天气 MCP 和引擎；
- 每次运行使用独立 Agent 实例。

指标：

- `steps`：action step 数；
- `llm_calls`：planning + action 的总模型调用数；
- `tokens`：总 token；
- `duration_ms`：服务端 Agent 循环耗时；
- `planning_*`：规划调用、token、耗时、计划步数；
- 成功率。

---

## 三、总体结果

### 1. 短任务

| 引擎 | 模式 | Runs | 成功 | Steps 合计 | LLM Calls | Tokens 合计 | Time 合计 |
|---|---|---:|---:|---:|---:|---:|---:|
| ToolCalling | 关闭 | 21 | 21/21 | 48 | 48 | 92,333 | 53.4s |
| ToolCalling | 开启 | 21 | 21/21 | 51 | 75 | 131,248 | 92.9s |
| CodeAgent | 关闭 | 21 | 21/21 | 33 | 33 | 50,842 | 64.5s |
| CodeAgent | 开启 | 21 | 21/21 | 50 | 74 | 94,518 | 110.3s |

相对关闭：

| 引擎 | Steps | LLM Calls | Tokens | Time |
|---|---:|---:|---:|---:|
| ToolCalling | **+6.2%** | **+56.2%** | **+42.1%** | **+73.7%** |
| CodeAgent | **+51.5%** | **+124.2%** | **+85.9%** | **+71.0%** |

### 2. 长任务

| 引擎 | 模式 | Runs | 成功 | Steps 合计 | LLM Calls | Tokens 合计 | Time 合计 |
|---|---|---:|---:|---:|---:|---:|---:|
| ToolCalling | 关闭 | 15 | 15/15 | 40 | 40 | 111,947 | 144.2s |
| ToolCalling | 开启 | 15 | 15/15 | 40 | 58 | 150,993 | 204.9s |
| CodeAgent | 关闭 | 15 | 15/15 | 34 | 34 | 89,634 | 192.5s |
| CodeAgent | 开启 | 15 | 15/15 | 62 | 88 | 205,643 | 317.1s |

相对关闭：

| 引擎 | Steps | LLM Calls | Tokens | Time |
|---|---:|---:|---:|---:|
| ToolCalling | **0.0%** | **+45.0%** | **+34.9%** | **+42.0%** |
| CodeAgent | **+82.4%** | **+158.8%** | **+129.4%** | **+64.7%** |

---

## 四、分任务结果

### 短任务

| 任务 | 引擎 | Steps 关/开 | Tokens 关/开 | Time 关/开 |
|---|---|---:|---:|---:|
| no_tool | toolcalling | 1 / 1 | 1,683 / 2,279 | 1.7s / 2.7s |
| no_tool | code | 1 / 1 | 1,158 / 1,796 | 1.6s / 2.8s |
| single_time | toolcalling | 2 / 2 | 3,135 / 3,693 | 1.0s / 2.0s |
| single_time | code | 1 / 2 | 1,029 / 2,665 | 0.9s / 2.2s |
| single_calc | toolcalling | 2 / 2 | 3,154 / 3,859 | 1.3s / 2.2s |
| single_calc | code | 1 / 2 | 1,017 / 2,691 | 0.6s / 2.4s |
| multi_tool | toolcalling | 2 / 2 | 3,371 / 4,052 | 2.1s / 2.9s |
| multi_tool | code | 2 / 2 | 2,251 / 3,004 | 2.1s / 3.8s |
| rag_advice | toolcalling | 2 / 3 | 4,990 / 9,657 | 5.3s / 9.0s |
| rag_advice | code | 1 / 3 | 1,777 / 6,715 | 8.7s / 11.2s |
| code_compute | toolcalling | 3 / 4 | 5,380 / 9,931 | 2.4s / 6.4s |
| code_compute | code | 1 / 3 | 1,339 / 5,274 | 1.7s / 4.7s |
| skill_confession | toolcalling | 4 / 3 | 9,255 / 8,814 | 4.1s / 6.5s |
| skill_confession | code | 1 / 4 | 1,293 / 12,154 | 4.3s / 11.2s |

### 长任务

| 任务 | 引擎 | Steps 关/开 | Tokens 关/开 | Time 关/开 |
|---|---|---:|---:|---:|
| long_30d | toolcalling | 2 / 2 | 5,827 / 7,355 | 11.3s / 15.2s |
| long_30d | code | 3 / 3 | 6,210 / 7,965 | 13.4s / 20.3s |
| long_compare | toolcalling | 3 / 4 | 9,070 / 22,055 | 11.4s / 21.1s |
| long_compare | code | 4 / 4 | 9,818 / 14,028 | 16.9s / 25.1s |
| long_travel | toolcalling | 3 / 3 | 6,409 / 7,866 | 7.1s / 10.5s |
| long_travel | code | 1 / 5 | 1,969 / 11,037 | 9.0s / 17.2s |
| long_content | toolcalling | 3 / 3 | 10,104 / 10,630 | 12.0s / 14.4s |
| long_content | code | 1 / 6 | 2,173 / 21,065 | 11.5s / 28.8s |
| long_cost | toolcalling | 2 / 1 | 4,433 / 2,880 | 3.6s / 4.7s |
| long_cost | code | 1 / 2 | 2,586 / 5,283 | 11.5s / 12.9s |

---

## 五、关键发现

### 1. Planning 没有减少长任务的 steps

ToolCalling 的长任务 steps 合计完全不变（40 → 40）。  
CodeAgent 反而从 34 增加到 62（+82.4%）。

原因不是“计划无效”，而是当前计划被注入上下文后，模型会按计划继续探索，导致：

- 多调用一次或多次工具；
- 计划文本本身占用 token；
- CodeAgent 更容易把计划拆成多个代码动作，而不是一次完成。

### 2. Planning 的 token 成本没有被抵消

- 短任务 ToolCalling tokens +42.1%；
- 长任务 ToolCalling tokens +34.9%；
- CodeAgent 长任务 tokens +129.4%，接近翻倍。

### 3. 唯一明显收益：ToolCalling 的 `long_cost`

`long_cost` 从：

```text
Steps 2 → 1
Tokens 4,433 → 2,880
```

说明在**多方案计算 + 排序 + 推荐**这类结构清晰、步骤可预先确定的任务上，Planning 可能帮助模型一次收敛。

但同一任务的 Time 反而从 3.6s 增加到 4.7s，因为规划本身要额外一次模型调用。

### 4. CodeAgent 对 Planning 更敏感

CodeAgent 在短任务和长任务上都出现明显回退：

- 简单单工具任务从 1 步变成 2 步；
- 长内容任务从 1 步变成 6 步；
- Tokens 从 2,173 增加到 21,065。

这说明当前 Planning 计划与 CodeAgent 的“代码动作”风格不够匹配：计划容易被模型理解成“需要逐步执行多个代码动作”。

### 5. 规划本身没有失败

- 短任务规划调用：48 次；
- 长任务规划调用：44 次；
- `planning_errors=0`。

所以结果不是解析失败造成的，而是**规划策略在当前任务上的收益不足**。

---

## 六、结论

在当前实现和任务集上：

> **Planning 默认应该保持关闭。**

具体结论：

1. 短任务不应开启 Planning；
2. 长任务也不能默认开启，当前只有少数结构化计算任务可能受益；
3. CodeAgent 暂不建议开启 Planning，计划与代码动作语义冲突明显；
4. ToolCalling 可以保留开关，用于人工选择结构化长任务；
5. 下一步应优化计划注入方式，而不是直接扩大 Planning 使用范围。

---

## 七、后续优化方向

1. **限制计划长度**：当前 3–6 步，可能仍然太长；
2. **只注入当前计划步骤**，不要每一步注入完整计划；
3. **CodeAgent 使用代码化计划**，而不是自然语言步骤；
4. **只在第 1 步规划，不自动重规划**，减少额外调用；
5. **增加计划覆盖率评估**，判断“有收益但被 token 抵消”还是“计划本身无效”；
6. **按任务类型做 auto 开关**，例如只在多约束、多方案比较任务中开启。

---

## 八、测试限制

- 每个任务/引擎/模式 3 次，样本仍偏小；
- 只测试 `planning_interval=3`，没有测 `1` 或其他间隔；
- 没有人工评分计划质量；
- RAG 和天气结果存在外部波动；
- 长任务成功检查主要基于长度和关键词，不能完全代表答案质量；
- 没有计算 API 费用，只比较 token 和耗时。
