# 三引擎 Agent 方案设计与性能测试总结

> 项目：ZZX-AI-AGENT  
> 主题：在 LangChain ReAct 之外，引入手写 MultiStepAgent 引擎，并对比 ToolCallingAgent 与 CodeAgent  
> 测试模型：`deepseek-chat`，temperature 0.7，max tokens 4096，max steps 15  
> 测试规模：7 类任务 × 3 个引擎 × 3 次重复 = **63 次运行**  
> 说明：本文是面向博客和汇报的总结版；完整实验数据、逐次运行记录和复现命令见文末链接。
>
> 图表说明：流程图使用 `text` 代码块绘制，兼容掘金等不支持 Mermaid 的发布平台。
>
> Token 的逐层计算与代码位置：[三引擎Token计算与代码位置详解.md](三引擎Token计算与代码位置详解.md)。

---

## 摘要

项目原本只有一条 LangChain ReAct Agent 链路。为了比较不同的 Agent 控制循环与动作协议，我们新增了一条手写的 MultiStepAgent 引擎线，并实现了两个子引擎：

- **ToolCallingAgent**：用原生 function calling 返回结构化工具调用；
- **CodeAgent**：用 Python 作为 Action Language，把代码当成可执行的思考与行动方式。

前端通过路由和引擎选择页进行切换，三个引擎拥有独立会话空间；后端统一通过 `engine` 参数路由，并输出统一的 `[META]` 统计，让 token、steps、time、tool calls 可以直接对比。

第一版直接迁移了 smolagents 的提示词。实测发现：**token 成本主要被提示词长度和步数主导，而不是“框架 or 手写”本身**。于是第二版把两个新引擎的提示词和结束语义重写为项目专用版本，并重新跑了同一套 63 次实验。

最终结果：

| 引擎 | Steps | Tokens | Time | 成功率 |
|---|---:|---:|---:|---:|
| LangChain ReAct | 19 | 25,797 | 30.9s | 21/21 |
| ToolCallingAgent v2 | 16 | 30,890 | 23.7s | 21/21 |
| CodeAgent v2 | **11** | **15,051** | **19.6s** | 21/21 |

与第一版相比：

- ToolCalling token 降低 **30.7%**
- CodeAgent token 降低 **70.9%**
- CodeAgent steps 降低 **35.3%**
- CodeAgent time 降低 **30.8%**

一句话结论：

> **简单问答、单工具和 RAG 优先 ReAct；多工具和计算任务选 CodeAgent；需要结构化工具审计选 ToolCallingAgent。提示词适配比“框架还是手写”更能决定最终成本。**

---

## 一、方案设计

### 1.1 三条引擎线

最终项目有三种 Agent 引擎：

| 引擎 | 动作语言 | 控制循环 | 持久化 chat_type |
|---|---|---|---|
| LangChain ReAct | 文本 `Thought / Action / Observation` | LangChain `AgentExecutor` | `agent` |
| MultiStep ToolCallingAgent | 原生 `tool_calls` | 自研 `MultiStepAgent` | `toolcalling` |
| MultiStep CodeAgent | Python 代码块 | 自研 `MultiStepAgent` | `code` |

原有的 Chain 模式（AI 恋爱大师）保持不变，仍属于 `chain`，不计入 Agent 引擎对比。

### 1.2 总体架构

```text
前端 /super-agent 引擎选择
      │
      ▼
Flask /api/ai/manus/chat
      │
      ▼
engine 路由
  ├─→ react ─→ LangChain ReAct
  └─→ toolcalling / code
            │
            ▼
      MultiStepAgent Runner
        ├─→ ToolCallingAgent
        └─→ CodeAgent
                │
                ▼
          共享工具目录
  时间 / 计算 / 天气 / RAG / Skills
                │
                ▼
      SSE + META 统计
```

设计原则：

1. **引擎只负责思考与行动**，认证、限流、会话持久化、SSE 由现有 Flask 基础设施负责。
2. **三种引擎共用同一套工具实现**，避免比较的是不同工具。
3. **三种引擎使用独立会话空间**，通过 `sessions.chat_type` 隔离，不允许同一会话中途换引擎。
4. **统一指标协议**，所有引擎在结束时发送 `[META]`，前端展示同一套统计条。

### 1.3 MultiStepAgent：只负责“多步”

`MultiStepAgent` 是手写引擎的抽象基类，负责：

- 初始化 system prompt 与 memory；
- 写入 `TaskStep`；
- 循环调用子类的 `_step_stream()`；
- 记录 `ActionStep`；
- 捕获可恢复错误，把错误作为 observation 反馈给模型；
- 达到最大步数时生成兜底答案；
- 汇总 token、steps、tool calls、duration。

子类只实现“每一步具体怎么调用模型、执行动作”：

- `ToolCallingAgent`：请求模型返回原生 tool calls；
- `CodeAgent`：请求模型返回 Python 代码，由受限 AST 解释器执行。

这份控制逻辑借鉴了 smolagents 的 `MultiStepAgent`，但去掉了本项目不需要的 managed agents、planning、Hub 序列化、rich 控制台等部分。

### 1.4 ToolSpec：一套工具，两种调用方式

`ToolSpec` 是引擎无关的工具描述：

- 从 LangChain `@tool` 读取名称、描述、参数 schema；
- 可以生成 OpenAI tools schema，供 ToolCallingAgent 使用；
- 可以生成 Python 函数签名，供 CodeAgent 在代码中调用；
- 统一处理参数、异常和结果。

这样对比时，LangChain ReAct 和 ToolCallingAgent 使用的是**完全相同的工具实现**，差异只来自控制循环和动作协议。

### 1.5 CodeAgent 的执行器

CodeAgent 保留 smolagents 的 `LocalPythonExecutor` 作为执行基础设施：

- AST 解释执行，而不是直接 `exec()`；
- 禁止 dunder 属性访问；
- 只允许白名单模块导入；
- 限制操作数、while 次数、执行时间和打印长度；
- `final_answer(...)` 通过 `BaseException` 中断，避免被用户代码的 `except Exception` 吞掉；
- 变量跨步保留。

需要明确：它是“受限解释器”，不是强安全沙箱。生产环境如果要执行完全不可信代码，应替换为 Docker/E2B/Modal 等隔离执行器。

### 1.6 前端路由与会话设计

```text
/super-agent                     引擎选择页
/super-agent/react               ReAct 会话列表
/super-agent/toolcalling         ToolCalling 会话列表
/super-agent/code                CodeAgent 会话列表
/super-agent/:engine/:sessionId  对应引擎的对话页
```

每个引擎有独立的强调色和介绍，会话列表顶部有引擎切换 Tab，对话页右上角可以切换引擎；切换后进入对应引擎的会话空间，不会污染当前会话的记忆。

### 1.7 项目化适配：v2 的关键改造

第一版直接使用 smolagents 的完整 YAML 提示词，包含大量通用 few-shot、planning、managed agents 内容。它们语义正确，但不适配当前项目：

- 项目只有 6 个工具；
- 只有中文业务场景；
- 只需要 RAG、天气 MCP、Skills；
- 不需要 managed agents 和 planning。

于是第二版重写了两个引擎的提示词：

| 引擎 | v1 system prompt | v2 system prompt |
|---|---:|---:|
| ToolCallingAgent | 4,747 字符 | **1,642 字符** |
| CodeAgent | 9,925 字符 | **2,732 字符** |

同时调整了动作语义：

- ToolCallingAgent 在没有工具调用、但有正常文本时，直接作为最终答案，不再强制重试；
- CodeAgent 允许直接 `final_answer("...")`，减少无意义循环；
- 明确 `final_answer` 参数格式；
- 明确工具参数必须是具体值；
- 明确工具返回 JSON 时要提炼成自然语言；
- Skills 自动路由：`list_skills` → `read_skill`；
- 天气工具输出从原始 JSON 改为简短自然语言。

这次改造是后续性能变化的主要原因。

---

## 二、测试计划

### 2.1 测试目标

1. 在相同模型、工具和任务下，比较三个引擎的 token、steps、time；
2. 验证“LangChain 框架会加更多 prompt，所以更费 token”的假设；
3. 验证“CodeAgent 能减少约 30% 步骤”的说法；
4. 对比 v1（直接迁移 smolagents 提示词）与 v2（项目适配提示词）的差异。

### 2.2 任务矩阵

| ID | 类别 | 提示词 | 设计意图 |
|---|---|---|---|
| `no_tool` | baseline | 用三句话解释 ReAct Agent 和普通 Chain 的区别，不要调用任何工具。 | 纯对话固定开销 |
| `single_time` | single-tool | 现在几点了？请调用工具获取准确时间，并直接回答。 | 单工具、低计算量 |
| `single_calc` | single-tool | 请计算 (128 * 7 - 56) / 4，最终只给出结果。 | 单工具、数学计算 |
| `multi_tool` | multi-tool | 一次回答里同时告诉我三件事：1) 现在几点；2) 23 * 17 的结果；3) 上海现在的天气。 | 多工具聚合 |
| `rag_advice` | rag | 异地恋总是没有安全感，有什么具体可执行的建议？请先检索知识库，再分点回答。 | RAG + 长回答 |
| `code_compute` | computation-heavy | 请计算 1 到 100 中所有偶数的和，并告诉我其中有多少个偶数能被 3 整除。请使用可用工具或代码完成，不要凭记忆直接给答案。 | 循环/聚合计算 |
| `skill_confession` | skills | 我想今晚向女朋友表白，帮我写一段约 200 字的表白文案。 | Skills + 内容创作 |

### 2.3 指标口径

| 指标 | 定义 |
|---|---|
| `steps` | 本轮模型决策次数，即 LLM 调用次数 |
| `tool_calls` | 真正执行的工具调用次数，不含 `final_answer` |
| `tool_errors` | 工具失败/未知工具次数 |
| `prompt_tokens` / `completion_tokens` | 所有模型调用的输入/输出 token 总和 |
| `total_tokens` | 前两者之和 |
| `duration_ms` | 服务端 Agent 循环耗时，不含浏览器网络和数据库落库 |
| `success` | 是否通过任务级自动检查 |

统计来源与前端 `[META]` 完全一致：

- ReAct：LangChain callback（`on_llm_end` / `on_tool_start` / `on_tool_error`）；
- ToolCalling：循环内计数；
- CodeAgent：包装真实 ToolSpec，按实际函数调用计数，而不是正则估算。

### 2.4 控制变量

- 同一模型：`deepseek-chat`
- 同一温度：0.7
- 同一 max tokens：4096
- 同一 max steps：15
- 同一工具集：`get_time`、`calc`、`get_now_weather`、`rag_search`、`list_skills`、`read_skill`
- 同一系统角色 `SYSTEM_PROMPT`
- 单机、串行执行
- 正式测试前预热 RAG、天气 MCP 和三个引擎
- 每次运行独立 Agent 实例，不复用记忆
- 直接调用引擎，不经过 Flask/JWT/SSE/数据库，排除网络和持久化干扰

### 2.5 成功判定

| 任务 | 自动检查 |
|---|---|
| `no_tool` | 答案 ≥ 20 字符，且工具调用为 0 |
| `single_time` | 包含 `HH:MM` 时间 |
| `single_calc` | 包含 `210` |
| `multi_tool` | 包含 `391`、时间、上海天气描述 |
| `rag_advice` | 答案 ≥ 80 字符，包含沟通/安全感/信任/建议 |
| `code_compute` | 包含 `2550` 和 `16` |
| `skill_confession` | 100–700 字符，包含喜欢/爱/表白/女朋友/在一起等表白语义 |

自动检查只验证关键事实和格式，不代表文案质量、建议质量完全一致。

### 2.6 统计方法

- 每个任务 × 每个引擎运行 3 次；
- 数值取中位数；
- 性能中位数包含所有完成运行的样本；
- 成功率单独统计；
- 汇总表使用 7 个任务中位数之和，仅用于横向概览。

---

## 三、测试结果

### 3.1 总体结果

| 引擎 | 成功 | Steps 合计 | Tool Calls 合计 | Tokens 合计 | Time 合计 |
|---|---:|---:|---:|---:|---:|
| LangChain ReAct | 21/21 | 19 | 12 | 25,797 | 30.9 s |
| ToolCallingAgent v2 | 21/21 | 16 | 14 | 30,890 | 23.7 s |
| CodeAgent v2 | 21/21 | **11** | 11 | **15,051** | **19.6 s** |

- ToolCalling 比 ReAct：steps -15.8%，time -23.2%，tokens +19.7%
- CodeAgent 比 ReAct：steps -42.1%，time -36.5%，tokens -41.7%

### 3.2 分任务结果

| 任务 | 引擎 | Steps | Tools | Tokens | Time |
|---|---|---|---:|---:|---:|---:|
| no_tool | ReAct | 1 | 0 | **1,110** | **1,795ms** |
| no_tool | ToolCalling | 1 | 0 | 1,677 | 2,154ms |
| no_tool | CodeAgent | 1 | 0 | 1,129 | 1,951ms |
| single_time | ReAct | 2 | 1 | **2,070** | 1,908ms |
| single_time | ToolCalling | 2 | 1 | 3,126 | **1,680ms** |
| single_time | CodeAgent | 2 | 1 | 2,080 | 1,772ms |
| single_calc | ReAct | 2 | 1 | 2,072 | 2,228ms |
| single_calc | ToolCalling | 2 | 1 | 3,154 | 1,692ms |
| single_calc | CodeAgent | **1** | 1 | **1,018** | **1,022ms** |
| multi_tool | ReAct | 4 | 3 | 4,523 | 4,532ms |
| multi_tool | ToolCalling | **2** | **3** | 3,368 | 2,465ms |
| multi_tool | CodeAgent | **2** | **3** | **2,275** | **2,079ms** |
| rag_advice | ReAct | **2** | **1** | **3,215** | **6,702ms** |
| rag_advice | ToolCalling | 2 | 2 | 5,019 | 6,757ms |
| rag_advice | CodeAgent | 3 | 2 | 5,658 | 6,613ms |
| code_compute | ReAct | 4 | 3 | 5,606 | 7,021ms |
| code_compute | ToolCalling | 3 | 4 | 5,327 | 3,720ms |
| code_compute | CodeAgent | **1** | 1 | **1,414** | **2,156ms** |
| skill_confession | ReAct | 4 | 3 | **7,201** | 6,714ms |
| skill_confession | ToolCalling | 4 | 3 | 9,219 | 5,260ms |
| skill_confession | CodeAgent | **1** | 3 | **1,477** | **4,021ms** |

### 3.3 v1 → v2 对比

| 引擎 | v1 Tokens | v2 Tokens | 变化 | v1 Steps | v2 Steps |
|---|---:|---:|---:|---:|---:|
| ReAct | 25,955 | 25,797 | -0.6% | 19 | 19 |
| ToolCalling | 44,550 | 30,890 | **-30.7%** | 17 | 16 |
| CodeAgent | 51,717 | 15,051 | **-70.9%** | 17 | **11** |

时间：

| 引擎 | v1 Time | v2 Time | 变化 |
|---|---:|---:|---:|
| ReAct | 30.9 s | 30.9 s | 0% |
| ToolCalling | 29.4 s | 23.7 s | **-19.3%** |
| CodeAgent | 28.3 s | 19.6 s | **-30.8%** |

分任务 token 变化：

| 任务 | ToolCalling | CodeAgent |
|---|---:|---:|
| no_tool | 4,934 → 1,677 | 5,802 → 1,129 |
| single_time | 4,437 → 3,126 | 5,082 → 2,080 |
| single_calc | 4,466 → 3,154 | 5,080 → 1,018 |
| multi_tool | 4,786 → 3,368 | 5,407 → 2,275 |
| rag_advice | 6,703 → 5,019 | 6,254 → 5,658 |
| code_compute | 7,421 → 5,327 | 5,515 → 1,414 |
| skill_confession | 11,803 → 9,219 | 18,577 → 1,477 |

---

## 四、结果分析

### 4.1 “框架一定更费 token”不成立

ReAct 的 token 是 25,797，ToolCalling 是 30,890，CodeAgent 是 15,051。

v2 后 CodeAgent 反而最便宜，原因不是“代码天生省 token”，而是：

1. 每步 prompt 从 2,965 降到 1,437 tokens；
2. 总 steps 从 17 降到 11。

更准确的结论是：

> **Token 由“每步 prompt 长度 × 步数”决定，而不是由框架或手写决定。**

ReAct 的 prompt 更紧凑，但它在多工具、计算、技能任务上步数更多；CodeAgent 的 prompt 变短后，又用更少步数完成，因此整体反超。

### 4.2 CodeAgent 的 30% 步骤减少：部分成立

整体：

- 比 ReAct 少 42% steps；
- 比 ToolCalling 少 31% steps。

局部：

- 单工具计算：-50%
- 多工具：-50%
- 计算密集型：-75%
- RAG：反而多 50%

所以：

> **Code Actions 在“多个工具/计算/格式化可以压进一段 Python”的任务上减少 30%–75% 的步骤；在纯检索、纯对话任务上不保证减少。**

这也解释了 smolagents 宣传的“约 30%”：它来自特定基准，而不是所有任务固定值。

### 4.3 RAG 仍然是 ReAct 的主场

`rag_advice`：

- ReAct：2 步、3,215 tokens、6.7s
- ToolCalling：2 步、5,019 tokens、6.8s
- CodeAgent：3 步、5,658 tokens、6.6s

RAG 是单工具检索，没有循环和聚合；CodeAgent 还要输出代码、执行检索、处理长上下文，反而更贵。

### 4.4 技能任务存在长尾

CodeAgent 在技能任务中：

- 两次 1 步完成，token 约 1.4k；
- 一次 7 步完成，token 19.3k。

中位数看起来很好，但尾部风险明显。技能写作本质是内容生成，不是代码计算，建议优先 ReAct 或 ToolCalling。

### 4.5 ToolCalling 的定位

- 多工具：2 步、3,368 tokens、2.47s，是最均衡的结构化方案；
- 单工具：3,126 tokens，仍比 ReAct 的 2,070 贵；
- 技能：9,219 tokens，比 ReAct 贵 28%；
- 优势是结构化参数、可审计、多工具一次发起。

### 4.6 从 trace 看：CodeAgent 为什么更省

把全部 21 次运行放在一起，token 可以拆成“步数 × 每步成本”：

| 引擎 | 总 Tokens | 总 Steps | 平均 Tokens/步 |
|---|---:|---:|---:|
| ReAct | 77,049 | 57 | 1,352 |
| ToolCalling | 89,930 | 47 | 1,913 |
| CodeAgent | 58,034 | 36 | 1,612 |

- **Code vs ReAct**：steps 少 36.8%，每步 token 多 19.3%，净 token 少 **24.7%**。  
  即 CodeAgent 相对 ReAct 的节省，几乎全部来自“少跑几轮”，而不是 prompt 更短。
- **Code vs Tool**：steps 少 23.4%，每步 token 少 15.7%，两个因素叠加，净 token 少 **35.5%**。
- **Tool vs ReAct**：steps 少 17.5%，但每步 token 多 41.6%，总 token 反而多 **16.7%**。

两个代表性 trace：

`multi_tool`：

```text
ReAct：
  get_time → calc → get_now_weather → final answer
  4 次模型调用，约 4.5k tokens

CodeAgent：
  第 1 步：一段代码同时调用 get_time、calc、get_now_weather 并 print
  第 2 步：final_answer 汇总
  2 次模型调用，约 2.3k tokens
```

`code_compute`：

```text
ReAct：
  calc 尝试长表达式 → 失败
  calc 改用公式 → 2550
  calc 计算 96/6 → 16
  final answer
  4 步，约 5.7k tokens

CodeAgent：
  一段代码用 range、sum、len 完成循环和聚合
  同一代码块内 final_answer
  1 步，约 1.2–1.4k tokens
```

归纳 CodeAgent 的四个节省来源：

1. **动作合并**：一段 Python 同时调用多个工具、做循环和计算。
2. **省掉独立最终回答步骤**：`final_answer(...)` 可以和计算写在同一个代码块。
3. **避免工具表达转换损耗**：`calc` 只支持基础表达式，复杂聚合要拆多轮；Python 原生支持循环和集合。
4. **每步 prompt 更轻**：Code 不通过 OpenAI tools schema 传工具，而是在 prompt 中放精简签名，较 ToolCalling 少一块 schema 开销。

但它不是无条件更省：

- `no_tool`：没有步数优势，token 与 ReAct 接近；
- `rag_advice`：检索结果长、需要多步组织，Code 反而比 ReAct 贵；
- `skill_confession`：出现 1 步和 7 步两种极端，长技能正文会把重复上下文成本放大。

> 指标修正说明：ReAct 的天气工具内部还会调用 MCP `get_weather`。旧回调把嵌套工具也计入 `tool_calls`，导致 `multi_tool` 显示 5 次；实际顶层工具调用是 3 次。报告已按修复后的回调重跑该任务，token/steps/time 不受影响。跨引擎比较工具次数时，必须区分顶层工具与嵌套工具。

---

## 五、最终结论与选型建议

| 场景 | 推荐引擎 | 理由 |
|---|---|---|
| 日常问答、简单解释 | **ReAct** | 1 步、token 最低，行为稳定 |
| 单工具查询 | **ReAct** | 2 步、2.07k tokens，成本最低 |
| 单工具计算 | **CodeAgent** | 1 步、1.02k tokens、1.0s |
| 一轮多工具 | **CodeAgent / ToolCalling** | Code 2.28k tokens、2.08s；Tool 3.37k、2.47s |
| RAG 长回答 | **ReAct** | 3.2k tokens，最低 |
| 计算/循环/聚合 | **CodeAgent** | 1 步、1.4k tokens、2.16s |
| Skills 内容创作 | **ReAct**（稳定）或 **ToolCalling**（时延低） | CodeAgent 有 1 步极快案例，但存在 7 步长尾 |
| 生产默认 | **ReAct** | 稳定、成本可控、兼容既有会话 |
| 结构化工具链/审计 | **ToolCalling** | 参数明确、便于校验 |
| 复杂代码/数据任务 | **CodeAgent** | 用代码换 steps/time |

一句话：

> **没有全局最优引擎，只有任务匹配。ReAct 胜在稳定和短 prompt，ToolCalling 胜在结构化多工具，CodeAgent 胜在代码级编排；而提示词是否适配项目，往往比引擎选型本身影响更大。**

---

## 六、局限与后续

### 6.1 本次局限

- 单模型、单温度、7 个任务、每个 3 次；
- system prompt 天然不同，无法完全隔离“框架开销”和“提示词开销”；
- 未记录逐工具耗时和工具名称序列；
- 自动检查较粗，技能文案和 RAG 建议仍需人工评分；
- 技能任务存在明显长尾，3 次样本不足。

### 6.2 后续计划

1. 每任务增加到 10 次，报告中位数、均值、p50/p95；
2. 增加“同 prompt、同工具 schema”的消融实验；
3. 增加逐工具 trace 和每次工具耗时；
4. 增加人工质量评分；
5. 增加非 DeepSeek 模型；
6. 把 `[META]` 写入数据库，做长期性能看板。

---

## 七、复现与资料

复现命令：

```bash
cd zzx-ai-agent-backend
conda activate zzx-ai-agent
python scripts/benchmark_agents.py --runs 3 --out ../docs/dev/agent-benchmark-v2-adapted.json
```

关键资料：

- 完整实测报告：[三引擎Agent性能测试报告.md](三引擎Agent性能测试报告.md)
- 原始数据 v2：[agent-benchmark-v2-adapted.json](agent-benchmark-v2-adapted.json)
- 原始数据 v1：[agent-benchmark-v1-smolagents-prompts.json](agent-benchmark-v1-smolagents-prompts.json)
- v1 报告存档：[三引擎Agent性能测试报告-v1-smolagents提示词.md](三引擎Agent性能测试报告-v1-smolagents提示词.md)
- 架构设计：[多引擎Agent架构与实现.md](多引擎Agent架构与实现.md)
- 基准脚本：[benchmark_agents.py](../../zzx-ai-agent-backend/scripts/benchmark_agents.py)

---

## 八、博客结尾（可直接使用）

> 这次从“直接迁移 smolagents”到“项目化重写”的对比，比单纯比较三个引擎更有价值。
>
> 第一版里，框架和手写的差异被通用提示词掩盖了：CodeAgent 因为 prompt 太长而显得最贵。第二版把提示词改成项目专用、删掉无关示例、允许直接结束之后，同一个 CodeAgent 的 token 降低了 70.9%，steps 降低了 35.3%，time 降低了 30.8%。
>
> 这提醒我们：做 Agent 性能优化时，先看提示词和动作协议，再看框架；先减少无效步骤和重复上下文，再讨论“哪个引擎更快”。
>
> 没有全局最优的 Agent 引擎，只有与任务、工具和提示词匹配的引擎。
