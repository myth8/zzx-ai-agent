# 三引擎 Agent 性能实测：LangChain ReAct vs ToolCallingAgent vs CodeAgent

> 测试日期：2026-11-23  
> 模型：`deepseek-chat`，temperature `0.7`，max tokens `4096`  
> 样本：7 类任务 × 3 个引擎 × 3 次重复 = **63 次有效运行**  
> 原始数据：[agent-benchmark-v1-smolagents-prompts.json](agent-benchmark-v1-smolagents-prompts.json)  
> 复现脚本：[benchmark_agents.py](../../zzx-ai-agent-backend/scripts/benchmark_agents.py)  
> 相关设计文档：[多引擎 Agent 架构与实现](多引擎Agent架构与实现.md)

> **更正说明（2026-11-23）**：本报告生成时，ReAct 指标回调把天气工具内部的 MCP `get_weather` 嵌套调用也计入了 `tool_calls`，因此 `multi_tool` 的 ReAct 工具数显示为 5，实际顶层工具调用是 3。token、steps、time 不受影响；v2 报告已修复并重跑该任务。本文其余内容保留 v1 原始数据。

## 摘要

本次测试对比了项目中的三条 Agent 引擎：

1. **LangChain ReAct**：原生产基线，文本式 Thought / Action / Observation。
2. **MultiStep ToolCallingAgent**：自研多步循环 + 原生 function calling。
3. **MultiStep CodeAgent**：自研多步循环 + Python 作为动作语言。

核心发现：

- **“框架一定更费 token”的预期不成立**。本项目中 LangChain ReAct 的 prompt 更短，整体 token 反而最低：7 个任务中位数合计 **25,955 tokens**，ToolCalling 为 **44,550**，CodeAgent 为 **51,717**。
- **ReAct 的代价主要在多步场景的步数**：多工具任务用了 4 步 / 3 次顶层工具调用（旧统计 5 次含 MCP 嵌套），ToolCalling 和 CodeAgent 都是 2 步 / 3 次。
- **CodeAgent 的“减少步骤”有明确适用边界**：在多工具任务上比 ReAct 少 50% 步骤，在计算任务上比 ReAct 少 50%、比 ToolCalling 少 33%；但在无工具问答和技能写作任务上反而更差。
- **CodeAgent 换的是步骤和时延，不是 token**。它的系统提示最长，计算任务 2 步完成且最快，但技能写作因为长提示重复，token 达到 ReAct 的 2.57 倍。
- 三个引擎在 63 次运行中自动检查全部通过，**成功率均为 21/21**；但这是任务级自动检查，不等于人工质量评分。

一句话结论：

> **简单问答和单工具任务选 ReAct；多工具单轮任务选 ToolCalling；计算/数据编排任务选 CodeAgent；技能写作类任务不要默认用 CodeAgent。**

---

## 1. 测试目标与假设

### 1.1 目标

回答三个问题：

1. 在相同模型、相同工具、相同任务下，三种引擎的 **token、time、steps** 差异有多大？
2. LangChain 框架是否一定比手写引擎消耗更多 token？
3. CodeAgent 的“代码动作减少步骤”在哪些任务上成立，在哪些任务上不成立？

### 1.2 假设

| 编号 | 假设 | 检验结果 |
|---|---|---|
| H1 | LangChain ReAct 因为框架封装，token 消耗应高于手写引擎 | **不成立**。本项目中 ReAct prompt 更紧凑，整体 token 最低 |
| H2 | CodeAgent 在需要循环/组合工具的任务上能减少步骤 | **部分成立**。多工具和计算任务减少 33%–50%，简单任务和技能任务没有优势 |
| H3 | ToolCallingAgent 在多工具任务上比 ReAct 更高效 | **成立**。2 步完成，ReAct 需要 4 步，时间少 35% |

> 假设只是实验前预期，下面按实际数据修正，不为了迎合预期删改结果。

---

## 2. 测试对象与指标口径

### 2.1 三个引擎

| 引擎 | 动作协议 | 控制循环 | 系统提示来源 |
|---|---|---|---|
| LangChain ReAct | 文本 `Action / Action Input` | LangChain `AgentExecutor` | 项目 `AGENT_TEMPLATE` |
| ToolCallingAgent | OpenAI 原生 `tool_calls` | 自研 `MultiStepAgent` | 复制并精简自 smolagents 的 `toolcalling_agent.yaml` |
| CodeAgent | Python 代码块 | 自研 `MultiStepAgent` | 复制自 smolagents 的 `code_agent.yaml` |

### 2.2 指标定义

| 指标 | 定义 | 采集方式 |
|---|---|---|
| `steps` | **模型决策次数**，即 LLM 调用次数 | ReAct：`on_llm_end` 回调；MultiStep：`llm_calls` |
| `tool_calls` | 真正执行的工具调用次数，不含 `final_answer` | ReAct：`on_tool_start`；ToolCalling：工具执行前计数；CodeAgent：包装真实 ToolSpec 后计数 |
| `tool_errors` | 工具执行失败/未知工具次数 | 各引擎异常分支；本次所有运行均为 0 |
| `prompt_tokens` | 所有模型调用的输入 token 总和 | 模型返回 usage |
| `completion_tokens` | 所有模型调用的输出 token 总和 | 模型返回 usage |
| `total_tokens` | `prompt_tokens + completion_tokens` | 由前两项相加 |
| `duration_ms` | 服务端 Agent 循环墙钟耗时 | 从模型/工具循环开始到最终答案生成结束；不含浏览器网络与数据库落库 |
| `success` | 是否通过任务级自动检查 | 见 3.3 |

这些指标与前端顶部统计条、`[META]` 事件完全同源。

---

## 3. 实验设计

### 3.1 任务矩阵

共 7 个任务，覆盖不同的动作语言需求：

| ID | 类别 | 提示词 | 设计意图 |
|---|---|---|---|
| `no_tool` | baseline | 用三句话解释 ReAct Agent 和普通 Chain 的区别，不要调用任何工具。 | 观察纯对话下的固定 prompt/循环开销 |
| `single_time` | single-tool | 现在几点了？请调用工具获取准确时间，并直接回答。 | 单工具、低计算量 |
| `single_calc` | single-tool | 请计算 (128 * 7 - 56) / 4，最终只给出结果。 | 单工具、数学计算 |
| `multi_tool` | multi-tool | 一次回答里同时告诉我三件事：1) 现在几点；2) 23 * 17 的结果；3) 上海现在的天气。 | 多工具聚合，检验一次动作编排能力 |
| `rag_advice` | rag | 异地恋总是没有安全感，有什么具体可执行的建议？请先检索知识库，再分点回答。 | RAG 检索 + 长上下文生成 |
| `code_compute` | computation-heavy | 请计算 1 到 100 中所有偶数的和，并告诉我其中有多少个偶数能被 3 整除。请使用可用工具或代码完成，不要凭记忆直接给答案。 | 循环/聚合计算，CodeAgent 的主场 |
| `skill_confession` | skills | 我想今晚向女朋友表白，帮我写一段约 200 字的表白文案。 | Skills 渐进式披露 + 内容创作 |

### 3.2 控制变量

为保证对比尽量公平，固定以下条件：

- **同一模型**：`deepseek-chat`
- **同一温度**：`0.7`（与 LangChain 基线一致）
- **同一工具集**：`get_time`、`calc`、`get_now_weather`、`rag_search`、`list_skills`、`read_skill`
- **同一系统角色**：三者使用同一个 `SYSTEM_PROMPT`
- **同一最大步数**：15
- **同一台机器、串行执行**：避免并发干扰
- **预热**：正式测试前加载 RAG embedding/reranker、天气 MCP，并对三个引擎各做一次不记录的 warm-up
- **每次运行独立**：不复用上一轮 Agent 实例或记忆
- **统计口径**：使用引擎返回的 `[META]`，与前端显示一致
- **不使用 Flask/HTTP**：直接调用引擎，排除 JWT、SSE、数据库落库和浏览器网络差异

必须承认：三种引擎的 system prompt 本身不同，这正是“引擎设计成本”的一部分。本实验比较的是**完整引擎方案**，不是单一控制循环。

### 3.3 成功判定

| 任务 | 自动检查 |
|---|---|
| `no_tool` | 答案 ≥ 20 字符，且 `tool_calls == 0` |
| `single_time` | 答案包含 `HH:MM` 形式时间 |
| `single_calc` | 答案包含 `210` |
| `multi_tool` | 答案包含 `391`、时间，以及上海天气描述 |
| `rag_advice` | 答案 ≥ 80 字符，且包含沟通/安全感/信任/建议等关键词 |
| `code_compute` | 答案同时包含 `2550` 和 `16` |
| `skill_confession` | 答案 100–700 字符，且包含喜欢/爱/表白等关键词 |

这套检查只验证关键事实和格式，不评价文采、逻辑深度和事实完整性；因此“成功率 100%”不代表质量完全相同。

### 3.4 统计方法

- 每个任务 × 每个引擎运行 **3 次**。
- 数值指标取 **中位数**，降低单次抖动。
- 汇总表使用“7 个任务中位数之和”，仅用于横向概览，不是严格的加权平均。
- 额外记录每次运行的 min–max，观察稳定性。

---

## 4. 测试环境

| 项目 | 配置 |
|---|---|
| 日期 | 2026-11-23 |
| 模型 | `deepseek-chat` |
| 温度 | 0.7 |
| 最大输出 | 4096 tokens |
| 最大步数 | 15 |
| LangChain 版本 | `langchain==0.3.28` / `langchain-openai==0.3.35` |
| Python | 3.13（conda `zzx-ai-agent`） |
| 本机 | macOS，Apple Silicon |
| 依赖服务 | MySQL、Redis、MCP 天气服务均运行 |
| 预热 | RAG 检索、天气工具、三引擎各一次 warm-up |

运行命令：

```bash
cd zzx-ai-agent-backend
conda activate zzx-ai-agent
python scripts/benchmark_agents.py --runs 3 --out ../docs/dev/agent-benchmark-v1-smolagents-prompts.json
```

脚本会先预热工具与引擎，再按任务顺序执行 63 次运行，最后输出原始 JSON 和终端汇总表。

---

## 5. 测试结果

### 5.1 总体结果

| 引擎 | 成功 | Steps 合计 | Tool Calls 合计 | Tokens 合计 | Time 合计 |
|---|---:|---:|---:|---:|---:|
| LangChain ReAct | 21/21 | 19 | 12 | **25,955** | 30.9 s |
| MultiStep ToolCalling | 21/21 | 17 | 14 | 44,550 | 29.4 s |
| MultiStep CodeAgent | 21/21 | 17 | 10 | 51,717 | **28.3 s** |

> 合计为 7 个任务中位数之和。

从总体看：

- **Token**：ReAct 最低，ToolCalling 是 ReAct 的 **1.72 倍**，CodeAgent 是 **1.99 倍**。
- **Steps**：ToolCalling 和 CodeAgent 都是 17，比 ReAct 的 19 少 **10.5%**。
- **Tool Calls**：ReAct 和 ToolCalling 都是 14，CodeAgent 为 10，少 **28.6%**。
- **Time**：三者接近，CodeAgent 最快，但只比 ReAct 快 **8.3%**。

### 5.2 分任务结果

| 任务 | 引擎 | 成功 | Steps | Tools | Tokens | Time (ms) |
|---|---|---|---:|---:|---:|---:|
| no_tool | ReAct | 3/3 | **1** | 0 | **1,104** | **1,515** |
| no_tool | ToolCalling | 3/3 | 2 | 0 | 4,934 | 3,246 |
| no_tool | CodeAgent | 3/3 | 2 | 0 | 5,802 | 3,211 |
| single_time | ReAct | 3/3 | 2 | 1 | **2,078** | **1,794** |
| single_time | ToolCalling | 3/3 | 2 | 1 | 4,437 | 2,165 |
| single_time | CodeAgent | 3/3 | 2 | 1 | 5,082 | 1,989 |
| single_calc | ReAct | 3/3 | 2 | 1 | **2,074** | **1,759** |
| single_calc | ToolCalling | 3/3 | 2 | 1 | 4,466 | 2,006 |
| single_calc | CodeAgent | 3/3 | 2 | 1 | 5,080 | 2,128 |
| multi_tool | ReAct | 3/3 | 4 | 5 | **4,686** | 4,947 |
| multi_tool | ToolCalling | 3/3 | **2** | **3** | 4,786 | 3,220 |
| multi_tool | CodeAgent | 3/3 | **2** | **3** | 5,407 | **2,953** |
| rag_advice | ReAct | 3/3 | 2 | **1** | **3,210** | **7,164** |
| rag_advice | ToolCalling | 3/3 | 2 | 2 | 6,703 | 8,449 |
| rag_advice | CodeAgent | 3/3 | 2 | 2 | 6,254 | 7,766 |
| code_compute | ReAct | 3/3 | 4 | 3 | 5,580 | 7,434 |
| code_compute | ToolCalling | 3/3 | 3 | 4 | 7,421 | 4,646 |
| code_compute | CodeAgent | 3/3 | **2** | **0** | **5,515** | **2,474** |
| skill_confession | ReAct | 3/3 | **4** | 3 | **7,223** | 6,288 |
| skill_confession | ToolCalling | 3/3 | **4** | 3 | 11,803 | **5,687** |
| skill_confession | CodeAgent | 3/3 | 5 | 3 | 18,577 | 7,827 |

### 5.3 Token 效率：每步 prompt 开销

这是解释“为什么 token 差这么多”的关键。

| 引擎 | 总 Steps | 总 Prompt Tokens | 平均 Prompt Tokens / 步 | 平均 Completion Tokens / 步 |
|---|---:|---:|---:|---:|
| ReAct | 58 | 72,953 | **1,257.8** | 104.8 |
| ToolCalling | 52 | 130,409 | 2,507.9 | 163.5 |
| CodeAgent | 54 | 160,085 | **2,964.5** | 133.4 |

ReAct 每一步的 prompt 大约只有 ToolCalling 的 **50%**、CodeAgent 的 **42%**。

原因不是“框架没有开销”，而是本项目的 LangChain ReAct prompt 相对紧凑；ToolCalling 和 CodeAgent 的 prompt 直接继承 smolagents 的完整模板，包含大量工具示例、规则和 Python 说明。

### 5.4 CodeAgent 的步骤减少

| 任务 | ReAct | ToolCalling | CodeAgent | Code vs ReAct | Code vs ToolCalling |
|---|---:|---:|---:|---:|---:|
| no_tool | 1 | 2 | 2 | **+100%（更差）** | 0% |
| single_time | 2 | 2 | 2 | 0% | 0% |
| single_calc | 2 | 2 | 2 | 0% | 0% |
| multi_tool | 4 | 2 | 2 | **-50%** | 0% |
| rag_advice | 2 | 2 | 2 | 0% | 0% |
| code_compute | 4 | 3 | 2 | **-50%** | **-33%** |
| skill_confession | 4 | 4 | 5 | **+25%（更差）** | **+25%（更差）** |

结论：**CodeAgent 的步骤优势只出现在“多工具/循环/计算适合放进一段代码”的任务上**，不是所有任务固定减少 30%。

### 5.5 Token 相对 ReAct 的倍率

| 任务 | ToolCalling / ReAct | CodeAgent / ReAct |
|---|---:|---:|
| no_tool | 4.47× | 5.26× |
| single_time | 2.14× | 2.45× |
| single_calc | 2.15× | 2.45× |
| multi_tool | 1.02× | 1.15× |
| rag_advice | 2.09× | 1.95× |
| code_compute | 1.33× | **0.99×** |
| skill_confession | 1.63× | 2.57× |

CodeAgent 只在 `code_compute` 上追平 ReAct 的 token；其余任务因为长 prompt 重复，token 更高。

### 5.6 时间对比

| 任务 | ReAct (ms) | ToolCalling (ms) | CodeAgent (ms) | 最快引擎 |
|---|---:|---:|---:|---|
| no_tool | 1,515 | 3,246 | 3,211 | ReAct |
| single_time | 1,794 | 2,165 | 1,989 | ReAct |
| single_calc | 1,759 | 2,006 | 2,128 | ReAct |
| multi_tool | 4,947 | 3,220 | **2,953** | CodeAgent |
| rag_advice | **7,164** | 8,449 | 7,766 | ReAct |
| code_compute | 7,434 | 4,646 | **2,474** | CodeAgent |
| skill_confession | 6,288 | **5,687** | 7,827 | ToolCalling |

时间与 steps 不完全一致：RAG 和天气工具的网络/检索延迟会放大 time；CodeAgent 在计算任务上同时赢 steps 和 time，但在技能任务上因为额外步骤而变慢。

### 5.7 波动范围

部分任务对模型行为非常敏感：

| 任务 / 引擎 | Tokens 范围 | Steps 范围 |
|---|---|---|
| no_tool / ToolCalling | 2,527–5,234 | 1–2 |
| rag_advice / ToolCalling | 6,123–10,250 | 2–3 |
| rag_advice / CodeAgent | 3,440–10,077 | 1–3 |
| code_compute / ReAct | 5,161–7,172 | 4–5 |
| skill_confession / CodeAgent | 17,605–27,640 | 5–7 |

这说明 3 次重复只能看趋势，不能当作严格统计显著性结论。正式发表或做采购决策时，建议每任务至少 5–10 次，并报告中位数和 p50/p95。

---

## 6. 结果分析

### 6.1 为什么 ReAct 的 token 反而最低？

H1 的假设是“框架会自己加 prompt，所以 ReAct 更贵”。实测结果相反，原因是：

1. **本项目的 ReAct prompt 本身很短**。`AGENT_TEMPLATE` 虽然有格式规则和 Skills 说明，但每步 prompt 约 1.26k tokens。
2. **手写引擎继承了 smolagents 的完整提示词**。ToolCalling 和 CodeAgent 的提示词包含大量 few-shot 示例、规则和 Python 工具说明，每步 prompt 约 2.5k–3.0k tokens。
3. **框架开销不是免费的，但也不是必然更大**。它取决于提示词设计、工具数量和步数。

更准确的说法是：

> **ReAct 用“更短的 prompt × 更多步”换执行稳定性；ToolCalling/CodeAgent 用“更长的 prompt × 更少步”换结构化执行。**

在 `multi_tool` 中，ReAct 用了 4 步、3 次顶层工具调用（旧统计 5 次），token 仍只有 4,686，与 ToolCalling 的 2 步、3 次工具调用（4,786）几乎持平，正说明“每步便宜”抵消了“步数更多”。

### 6.2 为什么 ReAct 在多工具任务上需要 4 步？

`multi_tool` 只需要 3 个事实：时间、`23*17`、上海天气。ToolCalling 和 CodeAgent 都稳定做到 3 次工具调用、2 步完成；ReAct 中位数是 4 步、3 次顶层工具调用。旧统计的 5 次把天气工具内部 MCP `get_weather` 的嵌套调用也算进去了。

可能原因：

- 文本 ReAct 每一步只做一个动作，模型需要把三个子任务拆成多轮；
- 模型在某些运行中重复调用了工具（例如再次获取时间/天气）；
- 框架不会像原生 tool calling 那样在一个 assistant turn 中并行返回多个工具调用。

这不是 ReAct 的错误，而是**动作协议粒度的差异**：一次只允许一个文本 Action，天然不适合“一次问三件事”。

### 6.3 CodeAgent 什么时候真的更快？

CodeAgent 的优势来自“一段代码里可以完成循环、变量复用和多工具组合”。本次数据支持两类场景：

1. **多工具聚合**：`multi_tool` 从 ReAct 的 4 步降到 2 步，时间从 4.95s 降到 2.95s。
2. **计算/循环**：`code_compute` 从 ReAct 的 4 步降到 2 步，从 ToolCalling 的 3 步降到 2 步；时间只有 ReAct 的 33%、ToolCalling 的 53%。

但 CodeAgent 也有明显反例：

- **无工具问答**：为了强制以 `final_answer` 结束，CodeAgent 需要 2 步；ReAct 1 步完成。
- **技能写作**：CodeAgent 需要读取技能、获取时间、生成文案，且每一步都要重复约 3k tokens 的长 prompt；本次中位数 5 步、18.6k tokens、7.8s，均不如 ReAct。

所以，“Code Actions 减少 30% 步骤”应理解为：

> 在适合代码编排的基准/任务上，代码动作可以把多个工具调用和计算压缩进更少的模型决策；**不是普遍固定减少 30%**。本次 `multi_tool`、`code_compute` 上减少 33%–50%，但整体只有约 10%，且部分任务变差。

### 6.4 ToolCallingAgent 的位置

ToolCallingAgent 在本次测试中表现最“均衡”，但不是所有指标都最好：

- **多工具任务**：2 步、3 次工具调用，时间比 ReAct 少 35%，是它最典型的优势场景。
- **单工具任务**：步数与 ReAct 相同，token 约 2.1 倍，主要成本是长 prompt。
- **计算任务**：3 步完成，但调用 4 次工具、7.4k tokens；它仍需要多轮工具调用来完成聚合。
- **技能任务**：4 步完成，时间最快，但 token 是 ReAct 的 1.63 倍。

一句话：**ToolCalling 适合“工具明确、参数结构化、一轮可以发起多个调用”的任务，不适合把 prompt 成本看得比步骤更重的场景。**

### 6.5 技能任务为什么 CodeAgent 反而最贵？

`skill_confession` 是一个反直觉但很典型的案例：

- 三个引擎都需要 `list_skills`、`read_skill`、`get_time`，工具调用数都是 3；
- 技能正文本身较长；
- CodeAgent 每一步都要把“长系统提示 + 技能正文 + 历史代码/观察”重新塞回模型；
- 本次 CodeAgent 还出现了 5–7 步的波动，导致 token 达到 17.6k–27.6k。

结论：

> **Skills 是内容生成任务，不是代码编排任务。** 用 CodeAgent 读取长技能文档，会把长 prompt 的成本重复放大；这类任务应优先 ReAct 或 ToolCalling。

### 6.6 时间与 token 为什么不是同向变化？

- ReAct token 最低，但多步任务 time 不低（`multi_tool` 4.95s、`code_compute` 7.43s），因为步数多、每步都有一次模型往返。
- ToolCalling token 高，但 `multi_tool` time 3.22s，因为 2 步就完成。
- CodeAgent 在 `code_compute` 上同时降低 steps 和 time，因为一段 Python 直接完成计算，不需要反复调用 calc。
- RAG 任务 time 普遍 6–8s，主要受检索、重排序和长上下文影响，不能只用 steps 解释。

---

## 7. 场景建议

| 场景 | 推荐引擎 | 理由 |
|---|---|---|
| 日常问答、简单解释、无需工具 | **ReAct** | 1 步完成，token 最低 |
| 单工具查询（时间、天气、计算） | **ReAct** | 步数与 ToolCalling 相同，token 明显更低 |
| 一轮多工具（时间 + 计算 + 天气） | **ToolCalling** 或 **CodeAgent** | 都能 2 步完成；ToolCalling 更符合结构化工具调用，CodeAgent 时间略快 |
| 数据处理、循环、聚合计算 | **CodeAgent** | 2 步完成，token 与 ReAct 相当，时间显著更低 |
| RAG 长回答 | **ReAct** | ReAct 中位数 1 次工具调用、token/time 最低；ToolCalling/CodeAgent 中位数 2 次工具调用，成本更高（本次未记录逐次工具名称，具体是重复检索还是补充调用未拆分） |
| Skills 内容创作（表白文案等） | **ReAct** 或 **ToolCalling** | CodeAgent 长 prompt 重复导致 token 和时延上升 |
| 生产默认 | **ReAct** | 成本最低、行为稳定、兼容既有会话 |
| 结构化工具链/权限审计 | **ToolCalling** | 每次工具调用参数明确，便于校验和审计 |
| 复杂代码/数据任务 | **CodeAgent** | 用代码换步骤和时延，但必须接受更高 token 成本和执行器风险 |

---

## 8. 假设复盘

| 假设 | 预期 | 实测 | 结论 |
|---|---|---|---|
| H1：ReAct 更费 token | 框架加 prompt → 更贵 | ReAct 25,955，Tool 44,550，Code 51,717 | **否定**，本项目的 ReAct prompt 更短 |
| H2：CodeAgent 减少步骤 | 约 30% | 多工具 -50%、计算 -50%/-33%，整体 -10.5%，技能 +25% | **部分成立**，只在代码编排型任务上成立 |
| H3：ToolCalling 多工具高效 | 比 ReAct 少步 | 2 步 vs 4 步，时间 -35% | **成立** |

---

## 9. 有效性与局限

### 9.1 结论适用范围

- 单一模型：`deepseek-chat`
- 单一温度：0.7
- 7 个任务、每个 3 次
- 单机、串行、无并发
- 自动检查为主，没有人工质量评分

因此结论应表述为“**在本项目、本模型、本任务集下**”，不能直接外推到所有 Agent 基准。

### 9.2 主要偏差来源

1. **System prompt 天然不同**：本实验比较完整引擎方案，无法单独隔离“框架开销”和“提示词设计开销”。
2. **模型随机性**：temperature 0.7 下，同一任务不同运行可能从 1 步变 2 步，RAG/技能任务尤其明显。
3. **工具延迟**：RAG 重排序、天气 MCP 网络请求会显著影响 time；本次只记录了总时长，没有逐工具 trace。
4. **自动检查较粗**：通过检查不等于答案质量相同；技能文案和 RAG 建议仍需人工评分。
5. **未记录逐工具 trace**：本次 `[META]` 只有工具调用总次数，没有记录每次调用的工具名、参数和耗时；因此无法进一步拆分“重复检索”和“必要补充检索”。
6. **样本量小**：每个任务 3 次只能看趋势；要发表严谨结论应增加到 5–10 次并做置信区间。
7. **无缓存隔离**：同一进程内 RAG 模型常驻，已通过 warm-up 减少首轮偏差，但工具延迟仍有波动。

### 9.3 如果要发论文/正式博客，建议补充

- 每任务 10 次以上，报告中位数、均值、p50/p95；
- 增加“同 prompt、同工具 schema”的消融实验，单独量化框架循环开销；
- 增加逐工具耗时 trace；
- 增加人工 1–5 分质量评分和“每个成功任务成本”；
- 覆盖更多模型（至少再加一个非 DeepSeek 模型）；
- 将任务分为“简单/多工具/计算/RAG/Skills”五层，分层报告。

---

## 10. 复现

### 10.1 命令

```bash
cd zzx-ai-agent-backend
conda activate zzx-ai-agent
python scripts/benchmark_agents.py --runs 3 --out ../docs/dev/agent-benchmark-v1-smolagents-prompts.json
```

可选参数：

```bash
# 只跑部分任务
python scripts/benchmark_agents.py --runs 3 --tasks multi_tool,code_compute

# 只跑部分引擎
python scripts/benchmark_agents.py --runs 3 --engines react,code

# 跳过预热（不建议）
python scripts/benchmark_agents.py --runs 3 --no-warmup
```

### 10.2 前置服务

- MySQL、Redis 正常运行（本脚本不直接使用，但 RAG 引擎初始化依赖本地环境）。
- MCP 天气服务运行在 `http://127.0.0.1:19317/mcp`。
- 首次 RAG 查询会加载 embedding/reranker，脚本已做 warm-up。

### 10.3 原始数据

完整逐次运行数据、答案文本、token、steps、time 见：

[agent-benchmark-v1-smolagents-prompts.json](agent-benchmark-v1-smolagents-prompts.json)

每条记录包含：

```json
{
  "task_id": "code_compute",
  "engine": "code",
  "run": 1,
  "success": true,
  "steps": 2,
  "tool_calls": 0,
  "tool_errors": 0,
  "prompt_tokens": 5089,
  "completion_tokens": 426,
  "total_tokens": 5515,
  "duration_ms": 2474,
  "answer": "..."
}
```

---

## 11. 博客发布版结论

可以直接用下面这段作为文章结尾：

> 这次实测最有价值的发现，不是“谁绝对更好”，而是三种引擎的成本结构完全不同。
>
> LangChain ReAct 用更短的 prompt 和更多的步数换取稳定；ToolCallingAgent 用更长的 prompt 换取结构化、少步数的多工具执行；CodeAgent 用最长的 prompt 换取代码级编排能力，在计算和多工具任务上显著减少 steps 和 time，但在简单问答和技能写作上反而更贵。
>
> “框架一定更费 token”和“Code Actions 固定减少 30% 步骤”都不成立。真正决定成本的是：**每一步的 prompt 有多长、要跑多少步、以及工具调用能否被压缩进同一个动作。**
