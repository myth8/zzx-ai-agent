# Agent 上下文管理与可观测性设计

> 主题：在 MultiStepAgent 三引擎架构中，借鉴 smolagents 的 Memory / Timing / TokenUsage / Monitor 思路，补齐“上下文预算”和“结构化追踪日志”。  
> 前置文档：[多引擎Agent架构与实现](多引擎Agent架构与实现.md)  
> Token 计算：[三引擎Token计算与代码位置详解](三引擎Token计算与代码位置详解.md)  
> 测试报告：[三引擎Agent性能测试报告](三引擎Agent性能测试报告.md)

---

## 一、结论先说

当前代码**已经借鉴了** smolagents 的一部分上下文与可观测性设计：

- `AgentMemory` / `TaskStep` / `ActionStep` 的步骤化记忆；
- 每一步重建消息；
- 工具观察与代码输出截断；
- `Timing`、`TokenUsage`、`[META]` 统计；
- ReAct 的 LangChain 回调指标。

但还缺两块：

1. **Agent 单次运行的上下文预算**：之前每一步都会重放全部历史步骤，长任务会无限增长；
2. **结构化可观测性日志**：之前有 `[META]` 和普通日志，但没有稳定的 JSON 事件，无法按 step / LLM / tool 追踪一次运行。

这次已经补上：

```text
上下文管理
  ├─ 会话级：chat_summaries + 最近消息（已有）
  ├─ 运行级：保留最近 N 个 ActionStep + 字符预算（新增）
  └─ 消息级：单个工具/代码 Observation 截断（已有 + 新增统一入口）

可观测性
  ├─ 运行级：[META] SSE 统计（已有）
  ├─ 步骤级：agent.trace JSON 事件（新增）
  ├─ 模型级：llm_end 事件（新增）
  └─ 工具级：tool_start / tool_error 事件（新增）
```

---

## 二、上下文管理策略

### 2.1 三层上下文

```text
用户请求
  │
  ▼
第一层：会话上下文
  ├─ chat_summaries 摘要
  └─ 最近 50 条消息
  │
  ▼
第二层：本次运行上下文
  ├─ system prompt
  ├─ 当前 task
  ├─ 最近 N 个 ActionStep
  └─ 被省略步骤的提示
  │
  ▼
第三层：单条消息
  ├─ 工具 Observation 截断
  ├─ CodeAgent print / output 截断
  └─ 超长消息按字符上限截断
  │
  ▼
模型请求
```

### 2.2 会话级：已有的摘要 + 最近消息

位置：

- `zzx-ai-agent-backend/app/chat_history.py`
  - `build_context()`
  - `load_summary()`
  - `load_recent_messages()`
  - `update_summary()`

策略：

- 保留对话摘要；
- 保留最近 50 条消息；
- 每 5 轮或累计字符超过阈值时更新摘要。

这一层负责“跨轮对话”的长期记忆，和 Agent 单次运行内部的 ReAct 记忆是两套不同的上下文。

### 2.3 运行级：AgentMemory 的字符预算

位置：

- `zzx-ai-agent-backend/app/agent_core/memory.py` → `AgentMemory.to_messages()`
- `zzx-ai-agent-backend/app/agent_core/agents.py` → `MultiStepAgent.write_memory_to_messages()`

核心策略：

1. 永远保留 system prompt 和 TaskStep；
2. 只看最近 `MULTISTEP_CONTEXT_KEEP_STEPS` 个 ActionStep；
3. 更早的 ActionStep **整步丢弃**，不拆散 assistant tool_call 和 tool response；
4. 丢弃后插入一条 `[上下文压缩]` 提示，告诉模型省略了多少步；
5. 单条消息超过 `MULTISTEP_CONTEXT_MESSAGE_CHARS` 时截断；
6. 如果总字符数仍超过 `MULTISTEP_CONTEXT_MAX_CHARS`，继续丢弃最旧的步骤，直到低于预算或只剩 1 个步骤。

```text
system prompt
      │
      ▼
TaskStep
      │
      ▼
[上下文压缩] 已省略 N 个执行步骤
      │
      ▼
最近 8 个 ActionStep
      │
      ▼
下一次模型请求
```

为什么“整步丢弃”：

- ToolCallingAgent 的 assistant 消息里包含 `tool_calls`；
- 对应的 tool response 必须在同一条历史里；
- 如果只删 tool response，OpenAI 会报“tool_call 没有对应结果”；
- 删除整个 ActionStep 可以保持配对完整。

### 2.4 消息级：Observation 和代码输出截断

已有：

- `app/agent_core/utils.py` → `truncate_content()`；
- `ToolSpec` / `ToolCallingAgent` 使用 `compact_text()`；
- `CodeAgent` 对 `print()` 和执行结果使用 `truncate_content()`；
- `MULTISTEP_MAX_OUTPUT_CHARS` 控制单次 Python 输出长度；
- `MULTISTEP_MAX_CODE_CHARS` 控制下发到前端的代码展示长度。

新增：

- `MULTISTEP_CONTEXT_MESSAGE_CHARS` 作为统一的消息级上限；
- 在 `AgentMemory.to_messages()` 中最终兜底截断。

### 2.5 配置项

```dotenv
MULTISTEP_CONTEXT_MAX_CHARS=32000
MULTISTEP_CONTEXT_KEEP_STEPS=8
MULTISTEP_CONTEXT_MESSAGE_CHARS=6000
```

| 配置 | 作用 |
|---|---|
| `MULTISTEP_CONTEXT_MAX_CHARS` | 一次模型请求的消息总字符预算，近似 token 预算 |
| `MULTISTEP_CONTEXT_KEEP_STEPS` | 至少保留最近多少个 ActionStep |
| `MULTISTEP_CONTEXT_MESSAGE_CHARS` | 单条工具/代码 Observation 的字符上限 |

> 字符预算是近似值，不是精确 token 数。不同模型 tokenizer 对中文、代码、JSON 的切分不同；精确控制需要接入对应 tokenizer。

### 2.6 ReAct 的上下文

LangChain ReAct 仍由 `AgentExecutor` 自己管理 scratchpad。  
项目在它外层提供：

- `chat_history.build_context()` 的摘要 + 最近消息；
- `stream_agent()` 的 `[META]` 和 `agent.trace` 日志。

本次没有对 ReAct 的 scratchpad 做字符预算，因为 LangChain 的 ReAct 模板和消息历史由框架内部维护，强行裁剪容易破坏 Action/Observation 格式。后续如需严格控制，可以改为自定义 `AgentExecutor` 的消息裁剪逻辑。

---

## 三、可观测性设计

### 3.1 三层可观测性

```text
第一层：前端
  └─ [META] → steps / tool_calls / tokens / time

第二层：SSE 事件
  ├─ [THINK]
  ├─ [CODE]
  ├─ [STEP]
  ├─ [OBSERVE]
  ├─ [FINAL]
  └─ [META]

第三层：服务端 JSON 日志
  └─ logger = agent.trace
       ├─ run_start
       ├─ llm_end
       ├─ tool_start
       ├─ tool_error
       ├─ stream_step
       ├─ step_end
       ├─ max_steps_reached
       ├─ run_error
       └─ run_finish
```

### 3.2 事件字段

所有 `agent.trace` 日志都是一行一个 JSON：

```json
{
  "ts": "2026-11-24T02:16:11.907271+00:00",
  "event": "step_end",
  "engine": "code",
  "session_id": "8f2c...",
  "request_id": "7f1a...",
  "step": 2,
  "duration_ms": 842,
  "llm_calls": 1,
  "prompt_tokens": 1437,
  "completion_tokens": 174,
  "tool_calls": 1,
  "tool_errors": 0,
  "error_type": null,
  "context": {
    "messages": 8,
    "chars": 6320,
    "action_steps": 3,
    "kept_steps": 3,
    "omitted_steps": 0,
    "truncated_messages": 0,
    "max_chars": 32000
  }
}
```

事件说明：

| 事件 | 时机 | 关键字段 |
|---|---|---|
| `run_start` | 一次 Agent 运行开始 | `max_steps`、`task_chars`、`tools` |
| `llm_end` | 每次模型调用结束 | `call`、`prompt_tokens`、`completion_tokens`、累计值 |
| `tool_start` | 顶层工具开始 | `tool` |
| `tool_error` | 顶层工具失败 | `tool`、`error_type` |
| `stream_step` | ReAct 每段 stream 事件 | `step`、`actions`、`observations`、`has_output` |
| `step_end` | MultiStepAgent 每步结束 | `step`、`duration_ms`、token/工具增量、上下文统计 |
| `max_steps_reached` | 达到最大步数 | `max_steps` |
| `run_error` | 运行抛异常 | `error_type`、`elapsed_ms` |
| `run_finish` | 正常运行结束 | 总 token、步数、工具数、耗时、上下文统计 |

### 3.3 隐私边界

日志只记录：

- 长度：`task_chars`、`output_chars`；
- 数量：`tools`、`observations`；
- 指标：token、耗时、步数；
- 名称：工具名、引擎名；
- 错误类型：`error_type`。

日志不记录：

- 用户原始消息；
- 模型原始输出；
- 工具参数；
- 工具返回内容；
- 代码正文。

> 管理员 Telemetry 表额外保存原始问题与最终回答，用于观测台复盘；它们不进入 `agent.trace` 日志，也不是通用 trace payload。见：[Agent Telemetry 观测台设计](AgentTelemetry观测台设计.md)。

这样既能排查问题，又不会把业务数据写进日志。

### 3.4 代码位置

| 关注点 | 文件 | 函数/位置 |
|---|---|---|
| Trace 类与 JSON 日志 | `app/agent_core/observability.py` | `AgentTrace` |
| Trace 开关 | `app/config.py` | `AGENT_TRACE_LOG_ENABLED` |
| ReAct LLM/Tool 事件 | `app/llm/agent_metrics.py` | `AgentMetricsCallback` |
| ReAct 运行事件 | `app/llm/agent.py` | `stream_agent()` |
| MultiStep 步骤事件 | `app/agent_core/agents.py` | `MultiStepAgent.run_stream()` |
| MultiStep Trace 注入 | `app/agent_core/runner.py` | `stream_multistep_agent()` |
| 请求 ID 安全获取 | `app/utils/responses.py` | `get_request_id()` |
| 前端 META 展示 | `zzx-ai-agent-frontend/src/views/SuperAgent.vue` | `runStats` / `[META]` 分支 |

### 3.5 开关与查看

```dotenv
AGENT_TRACE_LOG_ENABLED=1
AGENT_TELEMETRY_ENABLED=1
```

- `AGENT_TRACE_LOG_ENABLED`：是否输出 `agent.trace` JSON 日志；
- `AGENT_TELEMETRY_ENABLED`：是否把 run/event 持久化到 MySQL，供管理员观测台查询。

关闭：

```dotenv
AGENT_TRACE_LOG_ENABLED=0
```

查看：

- 本地运行 `python run.py` 时直接看终端；
- 生产环境按 logging 配置输出到文件或采集系统；
- 搜索 `agent_trace` 前缀即可提取 JSON。

示例：

```bash
python run.py 2>&1 | grep "agent_trace"
```

---

## 四、与 smolagents 的对应关系

| smolagents | 本项目 |
|---|---|
| `AgentMemory` / `MemoryStep` | `AgentMemory` / `TaskStep` / `ActionStep` |
| `write_memory_to_messages()` | `AgentMemory.to_messages()` + 字符预算 |
| `truncate_content()` | `utils.truncate_content()` |
| `Timing` | `Timing` + `duration_ms` |
| `TokenUsage` | `TokenUsage` |
| `Monitor.update_metrics()` | `AgentTrace.step_end()` + `[META]` |
| `AgentLogger` | 项目 logging + `agent.trace` JSON |
| `replay()` | 暂未实现；可用 trace JSON 重建 |
| managed agents / rich console | 未引入，保持项目轻量 |

---

## 五、测试

新增测试：

- `ContextManagementTest.test_old_action_steps_are_omitted_and_messages_are_truncated`
- `ContextManagementTest.test_no_compaction_without_budget`
- `ObservabilityTest.test_structured_trace_events_are_json_and_content_free`

运行：

```bash
cd zzx-ai-agent-backend
conda activate zzx-ai-agent
python -m unittest tests.test_agent_core -v
```

全量测试：

```bash
python -m unittest discover -s tests
```

---

## 六、Langfuse 接入评估

曾评估接入 Langfuse（Cloud 与自建），当前结论是**保留 sink 扩展点、暂不接入**。主要原因是本地管理员观测台已经覆盖当前需求，接入会引入额外的 SDK、数据链路和隐私边界；自建还需要维护 Postgres、ClickHouse、Redis 和对象存储。

详细评估、成本对比和未来触发条件见：[Agent Telemetry 观测台设计](AgentTelemetry观测台设计.md#七langfuse-接入评估暂不接入)。

## 七、局限与后续

### 7.1 当前局限

1. 字符预算不是 token 预算，不同 tokenizer 会有偏差；
2. 丢弃旧步骤是确定性策略，不会用 LLM 对旧步骤做语义摘要；
3. ReAct 的 scratchpad 尚未做运行级字符预算；
4. `agent.trace` 目前输出到日志，不落库，也没有 OpenTelemetry/Jaeger 接入；
5. 历史步骤被丢弃后不可回放，只能从日志看到 `omitted_steps`。

### 7.2 后续可做

- 接入模型 tokenizer，做精确 token 预算；
- 用 LLM 对旧步骤做滚动摘要；
- 把 trace 写入 `chat_runs` 或独立表，做运行看板；
- 增加 OpenTelemetry span；
- 增加 `replay` 命令，从 trace 重放一次运行；
- 为 ReAct 自定义消息裁剪逻辑。

---

## 八、博客总结

> Agent 的上下文管理不能只有“记住全部历史”。  
> 这次借鉴 smolagents 的步骤化记忆和截断思路，做了三层控制：  
> 会话级摘要、运行级最近步骤预算、消息级 Observation 截断。  
> 同时把可观测性从“一个 META 汇总”扩展到“run / step / LLM / tool”四类 JSON 事件。  
> 这样既能把 token 成本压住，也能在出问题时定位到具体步骤，而不用把用户内容和工具参数写进日志。
