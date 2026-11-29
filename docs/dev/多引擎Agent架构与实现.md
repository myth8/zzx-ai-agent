# 多引擎 Agent 架构与实现：LangChain ReAct / ToolCallingAgent / CodeAgent

> 本文记录项目从单一 LangChain ReAct Agent 扩展为三引擎架构的设计与实现。目标不是把 smolagents 搬进项目，而是借鉴其 **MultiStepAgent 控制循环**，用当前项目的数据模型、认证、SSE 与会话体系重新实现一套可读、可对比、可扩展的手写 Agent 引擎。
>
> 图表说明：为兼容掘金等不支持 Mermaid 的发布平台，本文架构图、类图、时序图和路由图统一使用 `text` 代码块绘制，按从上到下的顺序阅读。

## 1. 为什么需要第二条引擎

原来的超级智能体只有一条链路：

```
用户消息 → LangChain AgentExecutor(ReAct) → ChatOpenAI → 文本 Action 解析 → 工具 → Final Answer
```

它足够稳定，但存在两个问题：

1. **动作协议被文本绑定**。模型必须严格输出 `Thought / Action / Action Input`，解析器、提示词和模型能力强耦合。
2. **无法公平比较不同的 Agent 循环**。LangChain 内部封装了记忆、解析、工具调用和重试，很难单独观察“多步循环”本身的成本。

因此新增一条**手写引擎线**：

- `MultiStepAgent`：只负责多步运行、记忆、步数控制、最终答案兜底。
- `ToolCallingAgent`：每一步由模型返回原生 function calling。
- `CodeAgent`：每一步由模型返回一小段 Python，由受限解释器执行。

最终项目共有三种可选引擎：

| 前端引擎 | 后端 chat_type | 动作语言 | 控制循环 |
|---|---|---|---|
| LangChain ReAct | `agent` | 文本 Action | LangChain AgentExecutor |
| MultiStep · ToolCallingAgent | `toolcalling` | JSON Tool Calls | 项目自研 MultiStepAgent |
| MultiStep · CodeAgent | `code` | Python Code | 项目自研 MultiStepAgent |

> 原有 `chain`（AI 恋爱大师）保持不变，仍属于 Chain 模式，不属于 Agent 引擎。

## 2. 总体架构

```text
前端
  ├─→ 首页
  └─→ /super-agent 引擎选择
            │
            ▼
   /api/ai/manus/chat
            │
            ▼
      engine 路由校验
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
  ├─→ 时间 / 计算
  ├─→ 天气 MCP
  ├─→ RAG 检索
  └─→ Skills
            │
            ▼
      SSE + META 返回前端
            │
            ▼
      MySQL 会话与消息
```

核心原则：

- **引擎只负责“怎么想、怎么动”**，不负责认证、限流、会话持久化和 SSE 编码。
- **三条引擎共享同一套工具实现**，避免基准测试时比较的是不同工具而不是不同循环。
- **三种引擎使用独立会话空间**，通过 `sessions.chat_type` 隔离，不能用同一 session 中途切换引擎。

## 3. 目录结构

```text
zzx-ai-agent-backend/app/
├── agent_core/
│   ├── __init__.py
│   ├── agents.py                  # MultiStepAgent / ToolCallingAgent / CodeAgent
│   ├── memory.py                  # TaskStep / ActionStep / AgentMemory
│   ├── types.py                   # ChatMessage / ToolCall / AgentEvent / RunResult
│   ├── models.py                  # OpenAI 兼容模型适配器
│   ├── tools.py                   # ToolSpec + LangChain Tool 适配 + final_answer
│   ├── registry.py                # engine ↔ chat_type 映射
│   ├── runner.py                  # 引擎构建 + SSE 事件 + 结果持久化
│   ├── observability.py           # 统一 JSON trace 日志
│   ├── prompts.py                 # 项目化提示词加载 / Jinja2 渲染
│   ├── local_python_executor.py   # 借鉴 smolagents 的 AST 解释器
│   ├── utils.py                   # 代码块解析 / 截断 / 安全工具
│   └── prompts/
│       ├── project_toolcalling.md # 面向本项目的 ToolCalling 提示词
│       └── project_code.md        # 面向本项目的 CodeAgent 提示词
├── telemetry.py                   # Telemetry 持久化 / 管理员查询
├── llm/
│   ├── tool_registry.py           # 三条引擎共享的工具目录
│   ├── agent.py                   # 原 LangChain ReAct
│   └── skill_middleware.py        # Skills
└── routes/
    ├── manus.py                   # 引擎路由入口
    └── telemetry_admin.py         # 管理员 Telemetry API
```

## 4. MultiStepAgent：只负责“多步”

`MultiStepAgent` 是整个新引擎的抽象基类，职责与 smolagents 的 `MultiStepAgent` 一致：

1. 初始化 system prompt 与 memory；
2. 把用户任务写入 `TaskStep`；
3. 循环调用子类的 `_step_stream()`；
4. 每一步产生 `ActionStep`，写回记忆；
5. 捕获可恢复错误，把错误作为 observation 反馈给模型；
6. 达到最大步数时调用 `provide_final_answer()` 兜底；
7. 汇总 token、耗时、工具调用次数，返回 `RunResult`。

### 4.1 类图

```text
MultiStepAgent（抽象基类）
  ├─ 属性：tools / model / memory / max_steps
  ├─ 方法：run / run_stream / provide_final_answer
  └─ 抽象方法：initialize_system_prompt / _step_stream
        ├─→ ToolCallingAgent
        │     └─ 原生 tool_calls
        └─→ CodeAgent
              └─ Python 解释器

AgentMemory
  ├─ SystemPromptStep
  └─ TaskStep / ActionStep

ActionStep
  ├─ model_output_message
  ├─ tool_calls / tool_responses
  ├─ observations / code_action
  └─ action_output / error

ToolSpec
  ├─ name / description / inputs
  ├─ OpenAI tools schema
  └─ Python 函数签名
```

### 4.2 主循环伪代码

```python
def run_stream(task):
    memory = AgentMemory(system_prompt)
    memory.append(TaskStep(task))

    while step_count < max_steps:
        step = ActionStep(step_number=step_count + 1)
        try:
            for event in self._step_stream(step):
                if event is final_answer:
                    return event.output
                yield event
        except AgentError as exc:
            step.error = exc          # 错误会在下一步变成 observation
            yield observation(exc)
        finally:
            memory.append(step)

    return provide_final_answer(task)
```

这份控制逻辑与 smolagents 的 `_run_stream()` 保持同构，但去掉了 managed agents、planning、callback、rich 日志、Hub 序列化等本项目暂不需要的部分。

### 4.3 上下文预算

`AgentMemory.to_messages()` 不是无限重放所有步骤，而是：

- 保留 system prompt 和 TaskStep；
- 只保留最近 N 个 ActionStep；
- 超预算时整步丢弃旧步骤，避免拆散 tool_call 与 tool_response；
- 单条 Observation 超过字符上限时截断；
- 丢弃后插入一条 `[上下文压缩]` 提示。

详细设计见：[Agent上下文管理与可观测性](Agent上下文管理与可观测性.md)。

## 5. ToolCallingAgent：结构化工具调用

### 5.1 设计目标

`ToolCallingAgent` 是 LangChain ReAct 的**同条件对照实现**：

- 相同模型：`deepseek-chat`
- 相同工具：`get_time`、`calc`、`get_now_weather`、`rag_search`、`list_skills`、`read_skill`
- 相同多轮上下文与会话存储
- 唯一变量：**动作协议从文本 ReAct 变为原生 function calling**

### 5.2 单步流程

```text
ToolCallingAgent 读取 memory
      │
      ▼
OpenAIChatModel.generate
      │
      ├─→ final_answer ─→ 结束循环
      └─→ 普通 tool_calls
                │
                ▼
          ToolSpec.invoke
                │
                ▼
      LangChain / RAG / MCP
                │
                ▼
        observation 写回 memory
                │
                ▼
             下一步
```

### 5.3 与 LangChain ReAct 的区别

| 维度 | LangChain ReAct | MultiStep ToolCallingAgent |
|---|---|---|
| 动作表达 | 文本 `Action:` / `Action Input:` | 模型 API 原生 `tool_calls` |
| 参数解析 | 字符串解析 + 容错 | JSON Schema 约束 |
| 循环控制 | AgentExecutor | 项目自研 MultiStepAgent |
| 工具目录 | `@tool` | `ToolSpec` 包装同一批 `@tool` |
| 失败反馈 | 解析错误文本 | 错误写入 tool response |
| 可观测性 | 框架内部 | 每步可见，token/耗时独立统计 |

### 5.4 关键实现

`app/agent_core/tools.py` 中的 `ToolSpec` 负责把 LangChain 工具转成引擎无关的工具描述：

```python
spec = ToolSpec(
    name=tool.name,
    description=tool.description,
    inputs=properties,      # 从 args_schema.model_json_schema() 提取
    required=required,
    func=lambda **kwargs: tool.invoke(kwargs),
)
```

这样既能生成 OpenAI tools schema，也能生成 CodeAgent 需要的 Python 函数签名，保证两个子引擎面对同一套工具。

## 6. CodeAgent：Python 作为动作语言

### 6.1 核心思想

CodeAgent 不是“让模型写代码给用户看”，而是：

> 让 Agent 把 Python 当作可执行的思考与行动语言，用一小段程序动态编排工具、处理结果并控制任务流程。

与 ToolCallingAgent 相比，CodeAgent 的单步动作是一段完整程序：

```python
results = []
for city in ["上海", "广州"]:
    results.append(rag_search(query=f"{city} 天气建议"))
print(results)
```

这段代码可以：

- 循环调用工具；
- 把工具结果暂存到变量；
- 做条件判断、计算、字符串处理；
- 在同一个动作里完成多步编排；
- 跨步保留变量（执行器 state 持久化）。

### 6.2 单步流程

```text
CodeAgent 读取 memory
      │
      ▼
OpenAIChatModel.generate
      │
      ▼
解析 Python 代码块
      │
      ▼
LocalPythonExecutor 执行
  ├─→ 调用 ToolSpec
  ├─→ 保留跨步变量
  └─→ 捕获 final_answer
            │
            ▼
print / output 写入 Observation
      │
      ├─→ final_answer ─→ 结束循环
      └─→ 普通代码 ─→ 下一步
```

### 6.3 执行器设计

`local_python_executor.py` 复制自 smolagents 的 `LocalPythonExecutor`，保留其核心安全与可读性设计：

- 使用 `ast.parse` 后逐节点解释，而不是直接 `exec()`；
- 只允许白名单内置函数（`len`、`sum`、`max`、`range` 等）；
- 禁止 dunder 属性访问；
- 只允许白名单模块导入（`math`、`random`、`statistics`、`datetime`、`re` 等）；
- 限制操作数、while 循环次数、执行时间（默认 30 秒）和打印输出长度；
- `final_answer(...)` 通过 `BaseException` 中断执行，避免被用户代码中的 `except Exception` 吞掉；
- 执行状态在同一个 Agent 实例内跨步保留。

> **安全边界说明**：这是“受限解释器”，不是真正的安全沙箱。它显著缩小了攻击面，但生成的代码仍在后端进程内运行。生产环境如果需要执行不可信代码，应替换为 Docker / E2B / Modal 等隔离执行器。当前项目的代码执行仅面向登录用户，并配合限流、日志与会话隔离。

### 6.4 项目化提示词

第一版使用 smolagents 的 YAML 原版提示词，验证了控制循环语义，但实测发现通用 few-shot、planning、managed agents 内容会显著增加每一步的 prompt 成本。

第二版改为 `prompts/project_code.md` 和 `prompts/project_toolcalling.md`：

- 只保留当前项目需要的工具、Skills、RAG/MCP 和中文输出约束；
- CodeAgent 只保留一个最小示例，不再搬运大量通用 Python 示例；
- 明确 `final_answer` 的用法、允许导入列表和工具返回 dict 的处理方式；
- ToolCallingAgent 允许“无工具调用但有正常文本”时直接作为最终回答，避免 smolagents 式的强制重试；
- 天气工具输出归一化为简短自然语言，避免原始 JSON 进入最终答案。

项目化后：

| 引擎 | v1 system prompt 字符数 | v2 system prompt 字符数 | 平均 prompt tokens/步 |
|---|---:|---:|---:|
| ToolCallingAgent | 4,747 | 1,642 | 2,508 → 1,784 |
| CodeAgent | 9,925 | 2,732 | 2,965 → 1,437 |

详细实测见：[三引擎 Agent 性能测试报告](三引擎Agent性能测试报告.md)。

## 7. 工具层：一套工具，两种调用方式

```text
LangChain 工具
      │
      ▼
ToolSpec 适配器
  ├─→ OpenAI tools schema
  │     └─→ ToolCallingAgent
  └─→ Python 函数签名
        └─→ CodeAgent

LangChain ReAct
      └─→ 直接使用 LangChain 工具
```

`app/llm/tool_registry.py` 是唯一工具目录：

```python
BASE_TOOLS = [get_time, calc, get_now_weather, rag_search]

def build_agent_tools():
    return BASE_TOOLS + skill_middleware.get_tools()
```

好处：

1. 新增工具只改一处，三个引擎同时生效；
2. 基准测试使用完全相同的工具实现与参数；
3. `ToolCallingAgent` 与 LangChain ReAct 的差异只来自循环与动作协议；
4. `CodeAgent` 可以在代码里多次调用同一个工具，观察其额外能力。

## 8. 引擎路由与会话隔离

### 8.1 后端路由

统一入口：

```http
GET /api/ai/manus/chat?message=...&session_id=...&engine=react|toolcalling|code
```

解析规则：

1. 有 `session_id`：先读取 `sessions.chat_type`，得到会话所属引擎；
2. 显式传入 `engine`：必须与会话 `chat_type` 匹配，否则返回 `409 ENGINE_INVALID`；
3. 无 `session_id`：使用传入 engine，默认 `react`；
4. `react` 与 `langchain` 是别名，持久化值仍为 `agent`，兼容历史会话。

映射表：

```python
ENGINE_CHAT_TYPES = {
    "react": "agent",
    "langchain": "agent",
    "toolcalling": "toolcalling",
    "code": "code",
}
```

`chat_type` 仍是 `varchar(20)`，不需要数据库迁移。`ALLOWED_CHAT_TYPES` 增加 `toolcalling` 与 `code`。

### 8.2 前端路由

```text
/super-agent                    引擎选择页
/super-agent/react               LangChain ReAct 会话列表
/super-agent/toolcalling         ToolCallingAgent 会话列表
/super-agent/code                CodeAgent 会话列表
/super-agent/:engine/:sessionId  对应引擎的对话页
```

用户体验：

- 首页“AI 超级智能体”卡片进入**引擎选择页**，用三张卡片解释差异；
- 会话列表页顶部有引擎切换 Tab，可随时切换引擎空间；
- 对话页右上角有引擎下拉框，切换后回到对应引擎的会话列表；
- 每个引擎有独立强调色：ReAct 青色、ToolCalling 紫色、Code 绿色；
- 对话页展示本轮 `steps / tool_calls / tokens / time` 统计，便于直观对比；
- 管理员首页增加「Agent 观测台」入口，查看 run 列表、trace 时间线和上下文预算。

```text
首页
  │
  ▼
引擎选择 /super-agent
  ├─→ ReAct 会话列表
  │     └─→ ReAct 对话
  ├─→ ToolCalling 会话列表
  │     └─→ ToolCalling 对话
  └─→ CodeAgent 会话列表
        └─→ CodeAgent 对话
```

## 9. SSE 事件协议

新引擎沿用原有 SSE 前缀，并增加两个事件类型：

| 事件 | 含义 | 前端展示 |
|---|---|---|
| `[THINK]` | 当前阶段/第几步 | THINKING |
| `[CODE]` | CodeAgent 本轮 Python 动作 | PYTHON ACTION |
| `[STEP]` | 工具调用开始/完成 | ACTION |
| `[OBSERVE]` | 工具结果或执行输出（截断） | OBSERVATION |
| `[FINAL]` | 最终回答 | ANSWER |
| `[META]` | 本轮统计 JSON | 顶部统计条 |

三种引擎现在都会在 `[FINAL]` 之后发送 `[META]`，LangChain ReAct 通过 callback 采集，两个 MultiStep 引擎在循环内部采集。

除了面向前端的 `[META]`，服务端还会输出 `agent.trace` JSON 日志，覆盖 `run_start / llm_end / tool_start / step_end / run_finish` 等事件。日志只记录长度、耗时和计数，不记录用户内容、工具参数或代码正文。详见：[Agent上下文管理与可观测性](Agent上下文管理与可观测性.md)。

这些事件还会 best-effort 写入 MySQL，并通过仅管理员可见的 `/telemetry-admin` 页面展示。设计见：[Agent Telemetry 观测台设计](AgentTelemetry观测台设计.md)。

`[META]` 示例：

```json
{
  "engine": "code",
  "engine_label": "MultiStep · CodeAgent",
  "steps": 3,
  "tool_calls": 2,
  "tool_errors": 0,
  "prompt_tokens": 3120,
  "completion_tokens": 486,
  "duration_ms": 8421
}
```

### 9.1 指标定义与准确性

| 指标 | 定义 | 采集方式 |
|---|---|---|
| `steps` | 本轮 Agent 的**模型决策次数**，即 LLM 调用次数 | MultiStepAgent 在每次模型响应后 `llm_calls += 1`；ReAct 通过 `on_llm_end` 回调计数 |
| `tool_calls` | 真正执行的工具调用次数，不含 `final_answer` | ToolCallingAgent 在工具执行前计数；CodeAgent 包装每个 ToolSpec，在函数被调用时计数；ReAct 通过 `on_tool_start` 计数 |
| `tool_errors` | 工具执行失败次数，包含未知工具、工具抛错 | ToolCallingAgent 在异常/未知工具分支计数；CodeAgent 在包装函数捕获异常时计数；ReAct 通过 `on_tool_error` 计数 |
| `prompt_tokens` | 所有模型调用的输入 token 总和 | 读取模型响应 usage；DeepSeek 会返回 |
| `completion_tokens` | 所有模型调用的输出 token 总和 | 同上 |
| `duration_ms` | Agent 循环的墙钟耗时 | 从第一次模型调用前开始，到最终答案生成结束 |

几个容易误解的点：

1. **STEPS 不是工具调用次数**。一次模型决策可能调用 0 个、1 个或多个工具，所以 `steps` 和 `tool_calls` 通常不相等。
2. **CodeAgent 的 TOOL CALLS 现在不是正则估算**。之前用 `len(re.findall(r"\w+\(", code))` 会把 `print()`、`final_answer()`、函数定义都算进去；现在改为包装真实 ToolSpec，只有实际工具函数被调用时才计数。
3. **`final_answer` 不算工具调用**。它是结束循环的标记，不是外部工具。
4. **TOKENS 依赖模型服务返回 usage**。DeepSeek 正常返回；如果某个兼容服务不返回 usage，该项会是 0，不能据此判断没有消耗。
5. **TIME 是服务端 Agent 循环耗时**。包含模型调用和工具执行，不包含浏览器网络、请求排队、数据库落库和摘要生成；单次测量抖动较大，做基准时应取中位数或 p50/p95。
6. **统计是单轮的，不持久化**。刷新页面或重新进入会话后不会保留上一轮的 META，需要重新跑一次。
7. **ReAct 的统计也覆盖最终兜底调用**。LangChain 在 max_iterations 触发 `early_stopping_method="generate"` 时产生的额外模型调用会计入 steps/tokens。

## 10. 配置项

新增环境变量（`.env.example` 已同步）：

```dotenv
MULTISTEP_MODEL=deepseek-chat
MULTISTEP_TEMPERATURE=0.7
MULTISTEP_MAX_TOKENS=4096
MULTISTEP_TIMEOUT_SECONDS=120
MULTISTEP_MAX_STEPS=15
MULTISTEP_CODE_TIMEOUT_SECONDS=30
MULTISTEP_MAX_OUTPUT_CHARS=20000
MULTISTEP_MAX_CODE_CHARS=6000
```

| 配置 | 作用 |
|---|---|
| `MULTISTEP_MODEL` | 新引擎模型，默认与 LangChain 引擎一致 |
| `MULTISTEP_TEMPERATURE` | 默认 0.7，与现有 LangChain 引擎保持一致，便于公平对比 |
| `MULTISTEP_MAX_STEPS` | 多步循环上限（默认 15，与 LangChain 的 max_iterations 对齐） |
| `MULTISTEP_CODE_TIMEOUT_SECONDS` | 单次 Python 动作执行上限 |
| `MULTISTEP_MAX_OUTPUT_CHARS` | print 输出上限 |
| `MULTISTEP_MAX_CODE_CHARS` | 下发给前端的代码展示上限 |
| `MULTISTEP_CONTEXT_MAX_CHARS` | 单次模型请求的消息字符预算 |
| `MULTISTEP_CONTEXT_KEEP_STEPS` | 保留最近多少个 ActionStep |
| `MULTISTEP_CONTEXT_MESSAGE_CHARS` | 单条 Observation / 代码消息字符上限 |
| `AGENT_TRACE_LOG_ENABLED` | 是否输出 `agent.trace` JSON 日志 |
| `AGENT_TELEMETRY_ENABLED` | 是否把 run/event 持久化到 MySQL |

## 11. 两种 MultiStep 引擎的适用场景

| 场景 | 推荐引擎 | 原因 |
|---|---|---|
| 日常问答、稳定优先 | LangChain ReAct | 生态成熟，行为可预测 |
| 多工具、参数结构化 | ToolCallingAgent | JSON Schema 约束参数，解析成本低 |
| 需要与 LangChain 做 A/B 对比 | ToolCallingAgent | 同工具、同模型、同上下文 |
| 数据分析、批量处理、循环调用工具 | CodeAgent | Python 原生循环、变量、计算能力 |
| 一次动作编排多个工具 | CodeAgent | 代码块内可组合多个工具调用 |
| 高风险/强审计工具 | ToolCallingAgent | 每次只执行一个明确的工具调用 |
| 不可信代码执行 | 都不推荐直接本地执行 | 需要 Docker/E2B 等隔离执行器 |

## 12. 与 smolagents 的对应关系

| smolagents | 本项目 | 说明 |
|---|---|---|
| `MultiStepAgent` | `MultiStepAgent` | 保留多步循环、记忆、最大步数、final fallback |
| `ToolCallingAgent` | `ToolCallingAgent` | 保留原生 tool_calls 思路 |
| `CodeAgent` | `CodeAgent` | 保留 Python 动作与 `final_answer` |
| `AgentMemory` | `AgentMemory` | 简化序列化与 Hub 逻辑 |
| `ChatMessage` | `ChatMessage` | 保留 role/content/tool_calls/usage |
| `Tool` | `ToolSpec` | 适配 LangChain 工具，便于对比 |
| `LocalPythonExecutor` | 复制并适配 | 保留 AST 解释与安全限制 |
| `prompts/*.yaml` | `prompts/project_*.md` | 从原版语义重写为项目化短提示词，删除未使用的 few-shot/planning |
| managed agents / planning / hub | 未实现 | 当前项目不需要，留作扩展点 |

## 13. 测试

新增 `tests/test_agent_core.py`，使用脚本化 Fake Model，不调用真实模型：

- ToolSpec 覆盖 LangChain 工具目录；
- ToolSpec 参数调用与 OpenAI schema；
- CodeAgent 计算 + `final_answer`；
- CodeAgent 执行错误后恢复；
- CodeAgent 拒绝危险 import；
- ToolCallingAgent 工具调用 + final_answer；
- 模型不返回工具调用时的重试；
- 未知工具的 observation 反馈；
- Runner 的 SSE 事件与 META 统计；
- 引擎注册表与会话引擎校验。

运行：

```bash
cd zzx-ai-agent-backend
conda activate zzx-ai-agent
python -m unittest tests.test_agent_core -v
```

本次实现新增引擎与指标测试，全部后端测试通过（其中 3 个 MySQL 集成测试按配置跳过），前端生产构建通过。

## 14. 基准测试建议

> 实际执行的 63 次三引擎对比、完整结果与结论见：[三引擎 Agent 性能测试报告](三引擎Agent性能测试报告.md)。


为了公平比较 LangChain ReAct 与 ToolCallingAgent，建议固定：

- 同一模型、同一 temperature、同一 max_tokens；
- 同一批工具与同一份 Skills；
- 同一组任务（建议 20～50 条，覆盖：单工具、多工具、无需工具、工具失败、长上下文）；
- 同一超时与最大步数；
- 每个任务重复 3 次取中位数。

建议记录：

| 指标 | 含义 |
|---|---|
| success_rate | 是否给出可验证正确答案 |
| steps | 平均模型决策次数 |
| tool_calls | 平均工具调用次数 |
| tool_errors | 平均工具失败次数 |
| prompt_tokens / completion_tokens | 成本 |
| latency_p50 / p95 | 端到端耗时 |
| parse_error_rate | 动作解析失败率 |
| tool_error_recovery | 工具失败后能否恢复 |
| final_answer_quality | 人工/LLM 评审 |

CodeAgent 另外记录：

- 每步代码行数；
- 单步工具组合数；
- 执行错误率；
- 执行超时率；
- 相同任务的步数节省比例。

## 15. 已知取舍与后续扩展

### 当前取舍

1. **不做 planning step**：当前 `MultiStepAgent` 只保留 ReAct 主循环。planning 适合长任务，但会增加一轮模型调用与提示词复杂度，先不引入。
2. **工具串行执行**：ToolCallingAgent 逐个执行 tool_calls，便于日志与顺序可控；smolagents 支持并行工具调用，可作为后续优化。
3. **不流式输出 token**：当前按“步”流式，前端能看到思考/代码/观察；最终答案一次性返回。后续可接入 token streaming。
4. **本地解释器非强隔离**：已在安全说明中明确，生产环境应替换执行器。
5. **会话不能中途换引擎**：这是有意设计，避免不同动作协议污染同一段记忆。

### 可扩展点

- `PlanningStep`：每 N 步生成/更新计划；
- `ManagedAgent`：把子 Agent 注册成工具；
- 并行工具执行；
- 远程代码执行器（Docker/E2B）；
- 引擎级 A/B 实验开关与指标落库；
- 将 `[META]` 写入 `chat_runs`，做长期性能看板。

## 16. 一句话总结

- **LangChain ReAct**：稳定的生产基线。
- **ToolCallingAgent**：把动作协议从文本升级为结构化 tool calls，是公平对比 LangChain 的对照组。
- **CodeAgent**：把 Python 变成 Agent 的动作语言，用代码编排工具与数据，是复杂任务的上限更高的选择。

三条引擎共享工具、认证、会话与 SSE 基础设施，但在“如何思考、如何行动”上彼此独立。这正是多引擎架构的价值：不是替换，而是让任务选择最合适的推理方式。
