# 三引擎 Agent 性能实测（项目适配版）：LangChain ReAct vs ToolCallingAgent vs CodeAgent

> 测试日期：2026-11-23  
> 模型：`deepseek-chat`，temperature `0.7`，max tokens `4096`  
> 样本：7 类任务 × 3 个引擎 × 3 次重复 = **63 次运行**  
> 本轮版本：**project-adapted-v2**（两个新引擎使用项目化提示词与语义）  
> 本轮原始数据：[agent-benchmark-v2-adapted.json](agent-benchmark-v2-adapted.json)  
> 上一轮对照数据：[agent-benchmark-v1-smolagents-prompts.json](agent-benchmark-v1-smolagents-prompts.json)  
> 复现脚本：[benchmark_agents.py](../../zzx-ai-agent-backend/scripts/benchmark_agents.py)  
> 架构文档：[多引擎 Agent 架构与实现](多引擎Agent架构与实现.md)  
> 总结版（适合博客）：[三引擎Agent方案设计与性能测试总结.md](三引擎Agent方案设计与性能测试总结.md)  
> Token 计算与代码位置：[三引擎Token计算与代码位置详解.md](三引擎Token计算与代码位置详解.md)  
> 上一轮报告（smolagents 原版提示词）：[三引擎Agent性能测试报告-v1-smolagents提示词.md](三引擎Agent性能测试报告-v1-smolagents提示词.md)

## 摘要

这一轮做了两件事：

1. **重写两个新引擎的提示词和语义**。v1 直接使用 smolagents 的完整 YAML 提示词，包含大量 few-shot、planning、managed agents 内容；v2 改成只面向本项目的工具、Skills、中文输出和 RAG/MCP 场景。
2. **重新跑同一套 63 次测试**，并与 v1 做 A/B 对比。

核心结果：

| 指标 | LangChain ReAct | ToolCalling v2 | CodeAgent v2 |
|---|---:|---:|---:|
| 成功率 | 21/21 | 21/21 | 21/21 |
| Steps 合计 | 19 | 16 | **11** |
| Tool Calls 合计 | 12 | 14 | 11 |
| Tokens 合计 | 25,797 | 30,890 | **15,051** |
| Time 合计 | 30.9 s | 23.7 s | **19.6 s** |

与 v1（直接迁移 smolagents 提示词）相比：

- **ToolCalling token 降低 30.7%**：44,550 → 30,890
- **CodeAgent token 降低 70.9%**：51,717 → 15,051
- **CodeAgent steps 降低 35.3%**：17 → 11
- ReAct 基本不变（19 → 19 步，25,955 → 25,797 tokens），属于正常波动

最重要的结论：

> **提示词和动作语义是否适配项目，比“框架还是手写”更能决定 token。** 适配后的 CodeAgent 在同一批任务上从“token 最高”变成“token 最低、steps 最少、time 最短”，但 RAG 和技能任务仍存在明显波动。

---

## 1. 为什么要重写

v1 的两个新引擎直接使用 smolagents 的提示词：

- `toolcalling_agent.yaml` 约 10KB，包含多段 few-shot、managed agents、planning 模板；
- `code_agent.yaml` 约 17KB，包含大量 Python 示例、规划说明、managed agents；
- 这些内容对 smolagents 的通用场景有价值，但本项目只有 6 个工具、一个 RAG 知识库、一个 Skills 目录和中文业务场景。

v1 实测中：

- ToolCalling 平均每步 prompt 约 **2,508 tokens**
- CodeAgent 平均每步 prompt 约 **2,965 tokens**
- ReAct 平均每步 prompt 仅 **1,258 tokens**

因此 v1 的 token 成本主要不是“多步循环”本身，而是**通用提示词的搬运成本**。

v2 的改造目标：

1. 保留 smolagents 的 MultiStepAgent 控制语义；
2. 删除本项目不用的 planning / managed agents / 通用示例；
3. 用中文、项目工具和 Skills 重新写提示词；
4. 修正不适合当前产品的交互语义；
5. 保持与 LangChain ReAct 可对比的指标口径。

---

## 2. 两个新引擎的项目化适配

### 2.1 ToolCallingAgent

v2 的 system prompt 从约 **4,747 字符**降到 **1,642 字符**（含工具清单），并做了这些语义调整：

- **允许直接文本回答**：模型没有返回工具调用、但返回了正常文本时，直接作为最终答案，不再像 smolagents 那样强制报错并多跑一轮。
- **明确 `final_answer` 参数格式**：要求 `{"answer": "..."}`，避免空对象。
- **明确工具参数必须是具体值**：不能写变量名或“上一步结果”。
- **明确 Skills 自动路由**：先 `list_skills`、再 `read_skill`，不需要用户输入特殊命令。
- **明确 RAG 使用场景**：关系/情感问题优先 `rag_search`。
- **要求把工具原始 JSON 提炼成自然语言**，不要把原始 payload 贴给用户。

效果：

- 无工具问答从 v1 的 **2 步 / 4,934 tokens** 降到 **1 步 / 1,677 tokens**；
- 单工具时间从 4,437 → 3,126 tokens；
- 多工具 4,786 → 3,368 tokens；
- 技能写作 11,803 → 9,219 tokens。

### 2.2 CodeAgent

v2 的 system prompt 从约 **9,925 字符**降到 **2,732 字符**（含工具签名），主要变化：

- 只保留当前项目需要的 Python 动作格式、工具签名、`final_answer` 规则；
- 删除大量 smolagents few-shot 和 planning 说明；
- 明确只允许项目白名单模块；
- 明确“工具返回 dict 时先提取字段再总结”，避免把原始 JSON 直接返回；
- 明确技能正文很长时只提取必要步骤；
- 要求直接回答时也可以 `final_answer("...")`，减少无意义的多步循环。

效果：

- 单工具计算从 v1 的 **2 步 / 5,080 tokens** 降到 **1 步 / 1,018 tokens**；
- 多工具从 5,407 → 2,275 tokens；
- 计算密集型从 5,515 → 1,414 tokens；
- 技能写作中位数从 18,577 → 1,477 tokens，但三次运行出现 1 / 1 / 7 步的明显波动。

### 2.3 天气工具输出归一化

v2 还把天气工具输出从原始 JSON 改为简短自然语言：

```text
上海：阴，气温 16℃，更新时间 2026-11-23T15:15:08+08:00
```

这同时改善了三个引擎的最终答案可读性，避免 CodeAgent 把整个天气 JSON 原样贴进回答。

---

## 3. 测试目标与假设

### 3.1 目标

1. 对比三个引擎在相同任务上的 token / steps / time / tool calls；
2. 验证“框架实现一定更费 token”的假设；
3. 验证“CodeAgent 能减少约 30% 步骤”的说法；
4. 对比 v1（直接迁移 smolagents 提示词）和 v2（项目适配提示词）的差异。

### 3.2 假设

| 编号 | 假设 | v2 结果 |
|---|---|---|
| H1 | LangChain ReAct 因框架封装，token 更高 | **不成立**。ReAct 25,797；Tool 30,890；Code 15,051 |
| H2 | CodeAgent 在循环/组合工具任务上减少步骤 | **部分成立**。整体比 ReAct 少 42%，比 Tool 少 31%；但 RAG 任务反而多一步 |
| H3 | ToolCalling 在多工具任务上比 ReAct 高效 | **成立**。2 步 vs 4 步，time 2.47s vs 4.95s |

---

## 4. 测试设计

### 4.1 任务矩阵

| ID | 类别 | 提示词 | 设计意图 |
|---|---|---|---|
| `no_tool` | baseline | 用三句话解释 ReAct Agent 和普通 Chain 的区别，不要调用任何工具。 | 纯对话固定开销 |
| `single_time` | single-tool | 现在几点了？请调用工具获取准确时间，并直接回答。 | 单工具、低计算量 |
| `single_calc` | single-tool | 请计算 (128 * 7 - 56) / 4，最终只给出结果。 | 单工具、数学计算 |
| `multi_tool` | multi-tool | 一次回答里同时告诉我三件事：1) 现在几点；2) 23 * 17 的结果；3) 上海现在的天气。 | 多工具聚合 |
| `rag_advice` | rag | 异地恋总是没有安全感，有什么具体可执行的建议？请先检索知识库，再分点回答。 | RAG + 长回答 |
| `code_compute` | computation-heavy | 请计算 1 到 100 中所有偶数的和，并告诉我其中有多少个偶数能被 3 整除。请使用可用工具或代码完成，不要凭记忆直接给答案。 | 循环/聚合计算 |
| `skill_confession` | skills | 我想今晚向女朋友表白，帮我写一段约 200 字的表白文案。 | Skills + 内容创作 |

### 4.2 控制变量

- 同一模型 `deepseek-chat`
- 同一温度 `0.7`
- 同一 max tokens `4096`
- 同一 max steps `15`
- 同一工具集：`get_time`、`calc`、`get_now_weather`、`rag_search`、`list_skills`、`read_skill`
- 同一系统角色 `SYSTEM_PROMPT`
- 同机、串行执行
- 正式测试前预热 RAG、天气 MCP 和三个引擎
- 每次运行使用独立 Agent 实例，不复用记忆
- 指标来自引擎的 `[META]`，与前端统计条同源
- 不使用 Flask/HTTP，排除 JWT、SSE、数据库落库和浏览器网络差异

### 4.3 成功判定

| 任务 | 自动检查 |
|---|---|
| `no_tool` | 答案 ≥ 20 字符，且工具调用为 0 |
| `single_time` | 包含 `HH:MM` 时间 |
| `single_calc` | 包含 `210` |
| `multi_tool` | 包含 `391`、时间、上海天气描述 |
| `rag_advice` | 答案 ≥ 80 字符，包含沟通/安全感/信任/建议 |
| `code_compute` | 包含 `2550` 和 `16` |
| `skill_confession` | 100–700 字符，包含喜欢/爱/表白/女朋友/在一起等表白语义 |

> 技能任务中有一版回答没有出现“喜欢/爱/表白”，但明确写了“做我女朋友吧”，人工检查属于有效表白文案；自动检查已按语义放宽，不把措辞差异当成引擎失败。

### 4.4 统计方法

- 每任务每引擎 3 次；
- 数值取中位数；
- 性能中位数包含所有完成运行的样本（即使最终质量检查失败，也仍然消耗 token/time）；
- 成功率单独统计；
- 汇总表使用 7 个任务中位数之和，仅用于横向概览。

---

## 5. 测试结果

### 5.1 总体结果

| 引擎 | 成功 | Steps 合计 | Tool Calls 合计 | Tokens 合计 | Time 合计 |
|---|---:|---:|---:|---:|---:|
| LangChain ReAct | 21/21 | 19 | 12 | 25,797 | 30.9 s |
| ToolCalling v2 | 21/21 | 16 | 14 | 30,890 | 23.7 s |
| CodeAgent v2 | 21/21 | **11** | 11 | **15,051** | **19.6 s** |

相对 ReAct：

- ToolCalling：steps **-15.8%**，time **-23.2%**，tokens **+19.7%**
- CodeAgent：steps **-42.1%**，time **-36.5%**，tokens **-41.7%**

### 5.2 分任务结果

| 任务 | 引擎 | 成功 | Steps | Tools | Tokens | Time (ms) |
|---|---|---|---:|---:|---:|---:|
| no_tool | ReAct | 3/3 | 1 | 0 | **1,110** | **1,795** |
| no_tool | ToolCalling | 3/3 | 1 | 0 | 1,677 | 2,154 |
| no_tool | CodeAgent | 3/3 | 1 | 0 | 1,129 | 1,951 |
| single_time | ReAct | 3/3 | 2 | 1 | **2,070** | 1,908 |
| single_time | ToolCalling | 3/3 | 2 | 1 | 3,126 | **1,680** |
| single_time | CodeAgent | 3/3 | 2 | 1 | 2,080 | 1,772 |
| single_calc | ReAct | 3/3 | 2 | 1 | 2,072 | 2,228 |
| single_calc | ToolCalling | 3/3 | 2 | 1 | 3,154 | 1,692 |
| single_calc | CodeAgent | 3/3 | **1** | 1 | **1,018** | **1,022** |
| multi_tool | ReAct | 3/3 | 4 | 3 | 4,523 | 4,532 |
| multi_tool | ToolCalling | 3/3 | **2** | **3** | 3,368 | 2,465 |
| multi_tool | CodeAgent | 3/3 | **2** | **3** | **2,275** | **2,079** |
| rag_advice | ReAct | 3/3 | **2** | **1** | **3,215** | **6,702** |
| rag_advice | ToolCalling | 3/3 | 2 | 2 | 5,019 | 6,757 |
| rag_advice | CodeAgent | 3/3 | 3 | 2 | 5,658 | 6,613 |
| code_compute | ReAct | 3/3 | 4 | 3 | 5,606 | 7,021 |
| code_compute | ToolCalling | 3/3 | 3 | 4 | 5,327 | 3,720 |
| code_compute | CodeAgent | 3/3 | **1** | 1 | **1,414** | **2,156** |
| skill_confession | ReAct | 3/3 | 4 | 3 | **7,201** | 6,714 |
| skill_confession | ToolCalling | 3/3 | 4 | 3 | 9,219 | 5,260 |
| skill_confession | CodeAgent | 3/3 | **1** | 3 | **1,477** | **4,021** |

### 5.3 每步 prompt 开销

| 引擎 | 总 Steps | 总 Prompt Tokens | 平均 Prompt Tokens / 步 |
|---|---:|---:|---:|
| ReAct | 57 | 71,085 | 1,247.1 |
| ToolCalling v2 | 47 | 83,842 | 1,783.9 |
| CodeAgent v2 | 36 | 51,737 | **1,437.1** |

v2 后：

- ToolCalling 每步 prompt 从 v1 的 2,508 降到 **1,784**（-28.9%）；
- CodeAgent 每步 prompt 从 v1 的 2,965 降到 **1,437**（-51.5%）；
- CodeAgent 的每步 prompt 已经接近 ReAct。

### 5.4 CodeAgent 步骤减少

| 任务 | ReAct | ToolCalling | CodeAgent | Code vs ReAct | Code vs Tool |
|---|---:|---:|---:|---:|---:|
| no_tool | 1 | 1 | 1 | 0% | 0% |
| single_time | 2 | 2 | 2 | 0% | 0% |
| single_calc | 2 | 2 | 1 | **-50%** | **-50%** |
| multi_tool | 4 | 2 | 2 | **-50%** | 0% |
| rag_advice | 2 | 2 | 3 | +50%（更差） | +50%（更差） |
| code_compute | 4 | 3 | 1 | **-75%** | **-67%** |
| skill_confession | 4 | 4 | 1 | **-75%** | **-75%** |

整体：

- CodeAgent 比 ReAct 少 **42%** steps；
- 比 ToolCalling 少 **31%** steps。

这比 v1 的“整体约 10%、局部 33%–50%”更接近 smolagents 宣传的“约 30% 步骤减少”，但仍然是**任务相关的**：RAG 任务反而多一步，简单单工具任务没有优势。

### 5.5 v1 → v2 对比

| 引擎 | v1 Tokens | v2 Tokens | 变化 | v1 Steps | v2 Steps | 变化 |
|---|---:|---:|---:|---:|---:|---:|
| ReAct | 25,955 | 25,797 | -0.6% | 19 | 19 | 0% |
| ToolCalling | 44,550 | 30,890 | **-30.7%** | 17 | 16 | -5.9% |
| CodeAgent | 51,717 | 15,051 | **-70.9%** | 17 | 11 | **-35.3%** |

时间：

| 引擎 | v1 Time | v2 Time | 变化 |
|---|---:|---:|---:|
| ReAct | 30.9 s | 30.9 s | 0%（正常波动） |
| ToolCalling | 29.4 s | 23.7 s | **-19.3%** |
| CodeAgent | 28.3 s | 19.6 s | **-30.8%** |

分任务 token 变化（v1 → v2）：

| 任务 | ToolCalling | CodeAgent |
|---|---:|---:|
| no_tool | 4,934 → 1,677（-66%） | 5,802 → 1,129（-81%） |
| single_time | 4,437 → 3,126（-30%） | 5,082 → 2,080（-59%） |
| single_calc | 4,466 → 3,154（-29%） | 5,080 → 1,018（-80%） |
| multi_tool | 4,786 → 3,368（-30%） | 5,407 → 2,275（-58%） |
| rag_advice | 6,703 → 5,019（-25%） | 6,254 → 5,658（-10%） |
| code_compute | 7,421 → 5,327（-28%） | 5,515 → 1,414（-74%） |
| skill_confession | 11,803 → 9,219（-22%） | 18,577 → 1,477（-92%） |

### 5.6 波动范围

| 任务 / 引擎 | Steps 范围 | Tokens 范围 |
|---|---|---|
| no_tool / ToolCalling | 1–1 | 1,661–1,687 |
| single_time / CodeAgent | 1–2 | 1,041–2,095 |
| rag_advice / CodeAgent | 2–3 | 3,165–5,660 |
| code_compute / CodeAgent | 1–1 | 1,147–1,459 |
| skill_confession / CodeAgent | **1–7** | **1,425–19,284** |

CodeAgent 的技能任务仍然不稳定：三次运行中两次 1 步完成，一次 7 步、19.3k tokens。中位数看起来极好，但均值/尾部风险不可忽略。

---

## 6. 结果分析

### 6.1 H1：框架一定更费 token？

**不成立，而且在 v2 后更明显。**

- ReAct：25,797 tokens
- ToolCalling：30,890（+19.6%）
- CodeAgent：15,051（**-41.7%**）

v1 时 CodeAgent 是最贵的，v2 后变成最便宜的。变化来自两部分：

1. **每步 prompt 从 2,965 降到 1,437 tokens**；
2. **总 steps 从 17 降到 11**。

这说明：

> 框架/手写不是决定 token 的核心变量。核心变量是**每步 prompt 有多长**、**需要多少步**、**是否重复塞入长工具说明/技能正文**。

ReAct 的优势是 prompt 紧凑；但它在多工具、计算、技能任务上步数更多。v2 的 CodeAgent 同时压缩了 prompt 和 steps，所以整体反超。

### 6.2 H2：CodeAgent 减少约 30% 步骤？

**在 v2 中，整体结果接近这个数字，但不能理解为固定比例。**

- 整体比 ReAct 少 42%，比 ToolCalling 少 31%；
- `single_calc`、`multi_tool`、`code_compute`、`skill_confession` 上都明显减少；
- `rag_advice` 反而从 2 步变 3 步，因为 CodeAgent 倾向于先检索、再整理、再 final_answer；
- 无工具和单工具任务没有优势，甚至可能持平或多一步。

因此更准确的表述是：

> **Code Actions 在“多个工具/计算/格式化可以在一个 Python 动作里完成”的任务上减少 30%–75% 的步骤；在纯检索、纯对话任务上不保证减少。**

### 6.3 为什么 v2 的 CodeAgent 突然变便宜？

三个原因：

1. **提示词大幅缩短**：9,925 → 2,732 字符；
2. **删除了大量没有用到的 few-shot/planning/managed agents 内容**；
3. **鼓励直接 `final_answer(...)`**：简单任务不再强制走“先输出代码、再结束”的固定节奏。

在 `code_compute` 中，CodeAgent 用 1 步、1,414 tokens 完成；v1 是 2 步、5,515 tokens。在 `multi_tool` 中，用 2 步、2,275 tokens；v1 是 2 步、5,407 tokens。提示词压缩的收益非常直接。

### 6.4 为什么 RAG 任务 CodeAgent 没有优势？

`rag_advice`：

- ReAct：2 步、3,215 tokens
- ToolCalling：2 步、5,019 tokens
- CodeAgent：3 步、5,658 tokens

原因：

- RAG 检索本身是**单工具一次调用**，没有循环/聚合；
- CodeAgent 仍然要输出代码、执行 `rag_search`、拿到长上下文，再组织答案；
- 检索结果很长，CodeAgent 的长 prompt + 检索结果叠加，反而比 ReAct 贵。

结论：**RAG 场景优先 ReAct**，除非需要在检索后做复杂的数据处理。

### 6.5 为什么技能任务仍然波动？

CodeAgent 在技能任务上：

- 两次 1 步完成，token 约 1.4k；
- 一次 7 步、19.3k tokens。

可能原因：

- 技能正文较长，模型有时一次性用代码完成工具调用与 final_answer；
- 有时模型先读技能、再取时间、再写文案，代码块/观察反复累积，步数膨胀；
- 技能任务本质是内容生成，不是代码计算，CodeAgent 没有稳定优势。

所以技能任务建议：

- 优先 **ReAct**：稳定 4 步、7.2k tokens；
- 或 **ToolCalling**：4 步、9.2k tokens，时间更快；
- **CodeAgent 只适合作为实验选项**，发布前应增加技能任务的重复次数。

### 6.6 ToolCalling 的定位

v2 后 ToolCalling：

- 多工具：2 步、3,368 tokens、2.47s，明显优于 ReAct 的 4 步、4.55k、4.95s；
- 单工具：2 步、3.1k tokens，仍比 ReAct 的 2.07k 贵；
- 计算：3 步、5.33k，略低于 ReAct 的 5.61k；
- 技能：4 步、9.2k，比 ReAct 贵 28%。

它是“多工具结构化调用”的稳健选择，但不是全局 token 最优。

### 6.7 时间分析

- CodeAgent 整体最快：19.6s，比 ReAct 少 36.5%；
- ToolCalling 次之：23.7s，比 ReAct 少 23.2%；
- ReAct 最慢：30.9s，主要被多步任务拖慢；
- 但时间受工具网络延迟影响，RAG 任务三者都在 6.6–6.8s，差异很小；
- CodeAgent 技能任务中位数 4.0s，但有一次 10.9s 的尾部长尾。


### 6.8 Trace 级原因分析：CodeAgent 为什么更省

前面的中位数只能说明“结果”，要解释“为什么”，需要看每一步的 trace。下面选取 `multi_tool` 和 `code_compute` 两个代表性任务，并结合全部 21 次运行的 token 分解。

#### 6.8.1 先看 token 的乘法结构

全部 21 次运行（不是中位数之和）：

| 引擎 | 总 Tokens | 总 Steps | 平均 Tokens/步 | 平均 Prompt/步 |
|---|---:|---:|---:|---:|
| ReAct | 77,049 | 57 | 1,352 | 1,247 |
| ToolCalling | 89,930 | 47 | 1,913 | 1,784 |
| CodeAgent | 58,034 | 36 | 1,612 | 1,437 |

拆解：

- **Code vs ReAct**：steps 少 36.8%，每步 token 多 19.3%，净结果 token 少 **24.7%**。  
  也就是说，Code 相对 ReAct 的节省**几乎全部来自步数减少**，而不是 prompt 更短。
- **Code vs Tool**：steps 少 23.4%，每步 token 少 15.7%，两个因素叠加，净结果 token 少 **35.5%**。
- **Tool vs ReAct**：steps 少 17.5%，但每步 token 多 41.6%，净结果 token 反而多 **16.7%**。

这解释了一个反直觉现象：CodeAgent 的 prompt 并不比 ReAct 短，但它用更少的模型往返把总账打平并反超。

#### 6.8.2 Trace 一：`multi_tool`

三个引擎都完成了时间、`23*17`、上海天气三件事，但动作序列不同。

ReAct 的 trace：

```text
get_time        → 1 次模型调用
calc            → 1 次模型调用
get_now_weather → 1 次模型调用
final answer    → 1 次模型调用
```

每次 Action 都对应一次新的 LLM 调用，模型需要在下一轮重新读取之前所有 Action/Observation。本次 trace 为 4 步、3 个顶层工具调用、约 4.5k tokens。

CodeAgent 的 trace：

```text
第 1 步：一段代码同时调用 get_time、calc、get_now_weather 并 print
第 2 步：调用 final_answer 汇总
```

2 次模型调用就完成同样 3 个工具。本次 trace 约 2.3k tokens，约为 ReAct 的一半。

ToolCalling 的 trace：

```text
第 1 步：一个 assistant turn 返回 3 个 tool_calls
第 2 步：调用 final_answer 汇总
```

同样是 2 步，但 ToolCalling 每次请求都带 OpenAI tools schema，trace 约 3.4k tokens，高于 CodeAgent 的 2.3k。

结论：**CodeAgent 通过“一段代码编排多个工具”压缩了模型往返次数；ToolCalling 也压缩了工具轮次，但工具 schema 抬高了每步 prompt。**

#### 6.8.3 Trace 二：`code_compute`

这个任务最能体现 CodeAgent 的机制差异。

ReAct 的 trace：

```text
1. 用 calc 尝试一个很长的偶数求和表达式 → 失败
2. 改用公式 2*(50*51/2) → 2550
3. 用 96/6 计算能被 3 整除的偶数个数 → 16
4. final answer
```

失败的工具调用也占一整轮 LLM 调用，错误 Observation 还会进入下一轮上下文。本次 trace 4 步、约 5.7k tokens。

ToolCalling 的 trace：

```text
1. 同时调用两个 calc，但参数是 Python 表达式 sum(range(...)) → 失败
2. 再调用两个 calc，使用合法表达式 → 2550、16
3. 直接文本 final answer
```

本次 trace 3 步、4 次工具调用（含失败），约 5.3k tokens。

CodeAgent 的 trace：

```text
1. 一段代码：
   evens = [n for n in range(1, 101) if n % 2 == 0]
   total = sum(evens)
   count = len([n for n in evens if n % 3 == 0])
   print(total, count)
   final_answer(...)
```

**1 步、1 次模型调用、约 1.2–1.4k tokens。**

原因：

- `calc` 只接受数学表达式，不支持 `sum`、`range`、列表推导；
- ReAct/ToolCalling 需要把计算拆成多轮表达式，容易语法失败并触发重试；
- CodeAgent 直接执行 Python 循环和聚合，天然适配这类任务，不需要多轮“翻译”。

#### 6.8.4 其他任务的 trace 结论

| 任务 | CodeAgent 的 trace 特征 | 为什么更省/更贵 |
|---|---|---|
| `single_calc` | `calc` 和 `final_answer` 写在同一个代码块 | 1 步完成；ReAct/Tool 需要 2 步 |
| `no_tool` | 直接 `final_answer("...")` | 三个引擎都是 1 步；Code 没有步数优势，token 与 ReAct 接近 |
| `rag_advice` | 检索 → 读长上下文 → 组织答案 → final_answer，3 步 | 检索结果长，每步重复上下文；ReAct 2 步更省 |
| `skill_confession` | 有时一个代码块完成 3 个工具 + final；有时反复迭代到 7 步 | 长技能正文 + 内容生成；Code 的压缩能力依赖模型一次写对代码 |

#### 6.8.5 归纳：CodeAgent 省钱的四个来源

1. **动作合并**：一段 Python 可以同时调用多个工具、做循环、计算、最终回答，减少模型往返。
2. **省掉“最终回答”独立步骤**：ReAct 通常需要 Action 后再来一轮 Final Answer；Code 可以在同一段代码里 `final_answer(...)`。
3. **避免工具表达转换损耗**：`calc` 只支持基础运算，复杂聚合需要拆成多轮表达式；Python 直接支持循环和集合操作，减少失败重试。
4. **每步 prompt 相对更轻**：CodeAgent 不通过 OpenAI tools schema 传工具，而是把精简签名放在 prompt 中；相比 ToolCalling 每步少一大块 schema 开销。

但它不是无条件更省：

- 如果任务不需要多步/计算（`no_tool`），Code 没有步数优势；
- 如果任务主要是长上下文检索/生成（`rag_advice`、`skill_confession`），Code 的额外步骤和长 prompt 会抵消优势；
- 如果模型在多步代码之间反复迭代（技能任务 7 步），token 会迅速放大。

#### 6.8.6 一个必须说明的指标修正

分析 trace 时发现，v1/v2 早期的 ReAct `tool_calls` 统计把天气工具内部的 MCP `get_weather` 嵌套调用也计入，导致 `multi_tool` 的 ReAct 工具数显示为 5，实际顶层工具是 3。

本报告已按修复后的回调重跑该任务，ReAct 的 `multi_tool` 工具数更新为 3，总 Tool Calls 为 12。Token、steps、time 不受影响。这个修正也提醒我们：**Agent 的“工具调用次数”必须区分顶层工具和嵌套工具，否则跨引擎对比会被框架内部实现误导。**

---

## 7. 场景建议

| 场景 | 推荐 | 原因 |
|---|---|---|
| 日常问答、简单解释 | **ReAct / CodeAgent** | 两者 1 步、约 1.1k tokens；ReAct 更稳定 |
| 单工具查询 | **ReAct** | 2.07k vs Tool 3.13k / Code 2.08k |
| 单工具计算 | **CodeAgent** | 1 步、1.0k tokens、1.0s |
| 一轮多工具 | **CodeAgent / ToolCalling** | Code 2.28k tokens、2.08s；Tool 3.37k、2.47s |
| RAG 长回答 | **ReAct** | 3.2k tokens，最低；Code 5.66k |
| 计算/循环/聚合 | **CodeAgent** | 1 步、1.4k tokens、2.16s |
| Skills 内容创作 | **ReAct**（稳定）或 **ToolCalling**（时延低） | CodeAgent 波动大，虽然有 1 步极快案例 |
| 生产默认 | **ReAct** | 稳定、可预测、已有会话兼容 |
| 结构化工具链/审计 | **ToolCalling** | 参数结构化，便于校验 |
| 复杂代码/数据 | **CodeAgent** | 用代码换 steps/time，效果最明显 |

---

## 8. 与 v1 的结论差异

v1 的结论是：

- ReAct token 最低；
- CodeAgent token 最高；
- CodeAgent 只在部分任务减少步骤。

v2 的结论变成：

- CodeAgent token 最低、steps 最少、time 最短；
- ToolCalling token 仍高于 ReAct，但 steps/time 更优；
- ReAct 在简单问答、单工具、RAG 和技能稳定性上仍有优势。

这不是引擎实现发生了根本变化，而是**提示词和动作语义适配**带来的巨大差异。它也说明：

> 做 Agent 性能对比时，不能只比“框架 vs 手写”，必须同时报告 prompt 设计、工具 schema 和动作协议，否则结论很容易被提示词长度主导。

---

## 9. 有效性与局限

### 9.1 适用范围

- 单模型：`deepseek-chat`
- 单温度：0.7
- 7 个任务、每个 3 次
- 单机串行
- 自动检查 + 人工抽查，不是完整人工评分

### 9.2 主要偏差

1. **三种 system prompt 仍不同**：这是引擎方案的一部分，不是纯循环开销。
2. **模型随机性**：技能任务 CodeAgent 出现 1 步和 7 步两种极端。
3. **工具延迟**：RAG 重排序和天气 MCP 会增加 time，本次未记录逐工具耗时。
4. **样本量小**：3 次只能看趋势，不能做显著性检验。
5. **自动检查偏粗**：通过检查不等于文案质量、RAG 建议质量完全一致。
6. **v2 直接调整了天气工具输出格式**：三个引擎同时受益，保证了对内公平，但和 v1 的绝对数值不是完全同条件。

### 9.3 如果要发表

建议补充：

- 每任务 10 次以上，报告中位数、均值、p50/p95；
- 固定随机种子或 temperature=0 做稳定性测试；
- 增加逐工具 trace 和每次工具耗时；
- 增加人工 1–5 分质量评分；
- 增加“同 prompt、同工具 schema”的消融实验，单独量化控制循环差异；
- 至少再加一个非 DeepSeek 模型。

---

## 10. 复现

```bash
cd zzx-ai-agent-backend
conda activate zzx-ai-agent
python scripts/benchmark_agents.py --runs 3 --out ../docs/dev/agent-benchmark-v2-adapted.json
```

可选：

```bash
python scripts/benchmark_agents.py --runs 3 --tasks multi_tool,code_compute
python scripts/benchmark_agents.py --runs 3 --engines react,code
```

前置条件：

- MySQL、Redis 可用（RAG 引擎初始化需要本地环境）
- MCP 天气服务运行在 `http://127.0.0.1:19317/mcp`
- 首次 RAG 查询会自动加载 embedding/reranker，脚本已做 warm-up

原始数据：

- v2：[agent-benchmark-v2-adapted.json](agent-benchmark-v2-adapted.json)
- v1：[agent-benchmark-v1-smolagents-prompts.json](agent-benchmark-v1-smolagents-prompts.json)

---

## 11. 博客发布版结论

> 这一轮最重要的发现是：**Agent 引擎的成本，不由“框架 or 手写”决定，而由提示词、动作协议和步数共同决定。**
>
> 第一版直接搬 smolagents 的提示词时，CodeAgent 是最贵的；把提示词改成项目专用、删掉无关 few-shot 和 planning、允许直接 `final_answer` 之后，同一个 CodeAgent 在同一批任务上 token 降低 70.9%、steps 降低 35.3%、time 降低 30.8%，反而成为三项综合最优。
>
> 但这不意味着 CodeAgent 全面胜出。RAG 任务它仍然比 ReAct 多一步、贵 76%；技能写作虽然中位数极好，却出现过 7 步、19.3k tokens 的长尾。真正可靠的结论是：
>
> **简单问答/单工具/RAG 选 ReAct；多工具和计算选 CodeAgent；需要结构化工具审计选 ToolCallingAgent。**
