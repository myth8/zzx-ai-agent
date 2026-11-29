# 三引擎 Token 计算与代码位置详解

> 目标：解释 ReAct、ToolCallingAgent、CodeAgent 的 token 是怎么算出来的，每一步发生在哪段代码，以及为什么同样的任务 token 会不同。  
> 适用版本：project-adapted-v2  
> 完整实测：[三引擎Agent性能测试报告](三引擎Agent性能测试报告.md)  
> 架构设计：[多引擎Agent架构与实现](多引擎Agent架构与实现.md)

---

## 一、先理解 Token 的计费边界

一次 Agent 运行的总 token，不是“用户输入 + 最终回答”这么简单。

```text
总 Tokens
  ├─ Prompt Tokens
  │    ├─ system prompt
  │    ├─ 工具 schema 或工具签名
  │    ├─ 对话历史
  │    ├─ 之前的 Action / Observation
  │    ├─ 之前的代码与 print 输出
  │    └─ 错误反馈
  └─ Completion Tokens
       ├─ 普通文本回答
       ├─ 工具调用参数 tool_calls
       ├─ Python 代码块
       └─ final_answer 参数
```

两个容易误解的点：

1. **工具执行本身不消耗模型 token**。  
   `calc`、RAG、天气 MCP、Python 代码执行都不调用 LLM；它们的结果只会在**下一次模型请求**中作为上下文出现，从而影响下一次的 prompt tokens。

2. **最终回答之后不会再计费**。  
   如果 `final_answer` 已经结束循环，它的内容只算本次 completion，不会再次进入 prompt。

因此，总 token 可以近似理解为：

```text
总 Tokens
  = Σ 每次模型调用的 Prompt Tokens
  + Σ 每次模型调用的 Completion Tokens
  = 模型调用次数 × 每次请求的平均上下文成本
```

这也解释了为什么“步数”是 token 的核心变量之一：**每一步通常就是一次新的模型调用，都要重新发送 system prompt 和逐渐增长的上下文。**

---

## 二、三种引擎的调用链

### 2.1 LangChain ReAct

```text
用户消息
  │
  ▼
build_context（可选：历史摘要 + 最近消息）
  │
  ▼
create_agent：AGENT_TEMPLATE + 工具
  │
  ▼
AgentExecutor.stream
  │
  ├─→ ChatOpenAI 第 1 次调用
  │      ├─ Action 文本
  │      └─ 工具执行
  │
  ├─→ ChatOpenAI 第 2 次调用
  │      ├─ 新的 Action 或 Final Answer
  │      └─ 循环
  │
  └─→ 最终输出
        │
        ▼
stream_agent 发送 [FINAL] + [META]
```

ReAct 每轮 LLM 调用由 LangChain 的 `AgentExecutor` 发起，模型需要输出：

```text
Thought: ...
Action: ...
Action Input: ...
```

工具执行后，Observation 进入下一轮 prompt。因此 ReAct 的每个动作通常会对应一次新的 LLM 调用。

### 2.2 ToolCallingAgent

```text
用户消息
  │
  ▼
MultiStepAgent.run_stream
  │
  ▼
OpenAIChatModel.generate
  │
  ├─ assistant 返回 tool_calls
  │      ├─ get_time()
  │      ├─ calc()
  │      └─ get_now_weather()
  │
  ├─ ToolSpec.invoke 逐个执行
  │
  ├─ 工具结果写入 tool response
  │
  ├─ 下一次 generate
  │      └─ final_answer 或继续调用工具
  │
  └─ 结束
```

ToolCalling 的一次模型调用可以返回多个 `tool_calls`，但工具执行完通常还需要一次模型调用来生成 `final_answer` 或决定下一步。

### 2.3 CodeAgent

```text
用户消息
  │
  ▼
MultiStepAgent.run_stream
  │
  ▼
OpenAIChatModel.generate
  │
  ├─ 返回 Python 代码块
  │
  ├─ LocalPythonExecutor 执行
  │      ├─ 调用 ToolSpec
  │      ├─ 循环、计算、变量赋值
  │      ├─ print 输出
  │      └─ final_answer(...)
  │
  ├─ 执行结果写入 Observation
  │
  └─ 如果有下一步，再 generate
```

CodeAgent 的 Python 执行不调用 LLM。它可以在一个代码块里完成多个工具调用、循环、计算和最终回答。因此 CodeAgent 的“步数”通常少于 ReAct，但每一步的 completion 可能更长（因为要生成代码）。

---

## 三、Token 计数的代码级实现

### 3.1 ReAct：OpenAI streaming usage + LangChain callback

ReAct 使用共享的 `ChatOpenAI`，位置：

- `zzx-ai-agent-backend/app/llm/__init__.py`

关键配置：

```python
llm = ChatOpenAI(
    model=Config.DEEPSEEK_MODEL,
    api_key=Config.DEEPSEEK_API_KEY,
    base_url=Config.DEEPSEEK_API_BASE,
    temperature=0.7,
    stream_usage=True,
)
```

`stream_usage=True` 的作用是让模型在流式响应中返回 usage 信息，否则 DeepSeek 的流式调用可能没有 token 统计。

回调实现：

- `zzx-ai-agent-backend/app/llm/agent_metrics.py`

入口：

```python
class AgentMetricsCallback(BaseCallbackHandler):
    def on_llm_end(self, response, **kwargs):
        self.llm_calls += 1
        prompt, completion = _extract_token_usage(response)
        self.prompt_tokens += prompt
        self.completion_tokens += completion
```

`_extract_token_usage` 的读取顺序：

1. `response.llm_output["token_usage"]`
2. `response.llm_output["usage"]`
3. `response.generations[*].message.usage_metadata`

兼容不同 LangChain/模型提供商的 usage 结构。

`on_tool_start` / `on_tool_error` 统计工具调用，并处理了一个细节：

```text
get_now_weather（顶层工具）
  └─ get_weather（MCP 内部工具）
```

旧实现会把嵌套工具也计入 `tool_calls`；当前实现通过 `active_tools` 记录顶层工具 run_id，避免重复计数。这个问题只影响工具数，不影响 token。

ReAct 的循环和 META 输出：

- `zzx-ai-agent-backend/app/llm/agent.py` → `stream_agent()`
- `AgentExecutor.stream(..., config={"callbacks": [metrics]})`
- 循环结束后组装：

```python
meta = {
    "engine": "react",
    "steps": metrics.llm_calls,
    "tool_calls": metrics.tool_calls,
    "tool_errors": metrics.tool_errors,
    "prompt_tokens": metrics.prompt_tokens,
    "completion_tokens": metrics.completion_tokens,
    "duration_ms": duration_ms,
}
yield "[META] " + json.dumps(meta, ensure_ascii=False)
```

注意：ReAct 的 `steps` 是 `metrics.llm_calls`，不是工具调用数。

### 3.2 ToolCalling / Code：直接读取 OpenAI usage

两个 MultiStep 引擎共用模型适配器：

- `zzx-ai-agent-backend/app/agent_core/models.py` → `OpenAIChatModel.generate()`

核心逻辑：

```python
payload = {
    "model": self.model_id,
    "messages": [...],
    "temperature": self.temperature,
    "max_tokens": self.max_tokens,
}
if tools:
    payload["tools"] = [tool.to_openai_schema() for tool in tools]
    payload["tool_choice"] = "auto"

response = self.client.chat.completions.create(**payload)

usage = response.usage
return ChatMessage(
    role=MessageRole.ASSISTANT,
    content=message.content,
    tool_calls=tool_calls,
    token_usage=TokenUsage(
        input_tokens=usage.prompt_tokens,
        output_tokens=usage.completion_tokens,
    ),
)
```

每次 `generate()` 返回的 `ChatMessage` 都带有本次调用的 usage。

累计发生在：

- `zzx-ai-agent-backend/app/agent_core/agents.py` → `MultiStepAgent._record_usage()`

```python
def _record_usage(self, message: ChatMessage) -> None:
    self.llm_calls += 1
    self.token_usage.add(message.token_usage)
```

两个子引擎在每次模型响应后调用：

- `ToolCallingAgent._step_stream()`
- `CodeAgent._step_stream()`

所以：

```text
agent.token_usage.input_tokens
agent.token_usage.output_tokens
agent.llm_calls
```

就是本轮运行的累计值。

### 3.3 MultiStepAgent 如何累计和输出

主循环：

- `zzx-ai-agent-backend/app/agent_core/agents.py` → `MultiStepAgent.run_stream()`

每次循环：

```text
self.step_count += 1
  │
  ▼
子类 _step_stream()
  │
  ├─ OpenAIChatModel.generate()
  ├─ _record_usage(chat_message)
  ├─ 执行工具或 Python
  └─ ActionStep 写入 memory
```

最终：

- `self.token_usage` 保存累计 token；
- `self.llm_calls` 保存模型调用次数；
- `self.duration_seconds` 保存循环耗时。

Runner 负责把对象转成 `[META]`：

- `zzx-ai-agent-backend/app/agent_core/runner.py` → `stream_multistep_agent()`

```python
meta = {
    "engine": engine,
    "steps": getattr(agent, "llm_calls", agent.step_count),
    "tool_calls": agent.tool_call_count,
    "tool_errors": getattr(agent, "tool_error_count", 0),
    "prompt_tokens": agent.token_usage.input_tokens,
    "completion_tokens": agent.token_usage.output_tokens,
    "duration_ms": int(agent.duration_seconds * 1000),
}
yield "[META] " + json.dumps(meta, ensure_ascii=False)
```

---

## 四、每一步的 prompt 里到底有什么

### 4.0 上下文预算与 trace

当前 `AgentMemory.to_messages()` 会按字符预算保留最近步骤、整步丢弃旧步骤，并对单条消息做截断；服务端还会输出 `agent.trace` JSON 日志。详见：[Agent上下文管理与可观测性](Agent上下文管理与可观测性.md)。

### 4.1 AgentMemory 的重建过程

核心代码：

- `zzx-ai-agent-backend/app/agent_core/memory.py`
  - `ActionStep.to_messages()`
  - `AgentMemory.to_messages()`

每一步构造消息的顺序：

```text
system prompt
  │
  ▼
TaskStep：用户任务
  │
  ▼
ActionStep 1
  ├─ assistant 输出
  ├─ tool response / Observation
  └─ error（如果有）
  │
  ▼
ActionStep 2
  ├─ assistant 输出
  ├─ tool response / Observation
  └─ error（如果有）
  │
  ▼
下一次模型请求
```

这意味着：

- 历史越长，下一次 prompt 越大；
- 工具结果越长，下一次 prompt 越大；
- 错误信息也会进入下一次 prompt；
- CodeAgent 的 `print()` 输出会作为 Observation 进入下一次 prompt。

### 4.2 工具结果何时计费

```text
工具执行
  │
  ├─ 不调用 LLM
  ├─ 不产生 completion token
  └─ 结果写入 memory
          │
          ▼
     下一次模型调用
          │
          └─ 结果进入 prompt → 计为 prompt tokens
```

所以“调用 RAG 很便宜”是不准确的：检索本身不耗模型 token，但检索出来的长文本会在下一轮 prompt 里被重新发送。

### 4.3 CodeAgent 的 print 和 final_answer

- `print()` 输出：进入 Observation，下一步作为用户消息再次发送；
- `final_answer(...)`：抛出 `FinalAnswerException`，结束循环；
- 如果 `final_answer` 是最后一步，它的输出只算本次 completion，不再进入下一轮。

---

## 五、用一个 trace 算一遍

以 `code_compute` 为例，模型需要计算 1–100 偶数和，以及能被 3 整除的偶数个数。

### ReAct

```text
第 1 次模型调用
  ├─ prompt：system + tools + 用户任务
  └─ completion：Action calc(长表达式)
        │
        ▼
  calc 失败，错误 Observation

第 2 次模型调用
  ├─ prompt：system + tools + 任务 + 上次 Action + 错误
  └─ completion：Action calc(公式)

第 3 次模型调用
  ├─ prompt：再增加 Observation
  └─ completion：Action calc(96/6)

第 4 次模型调用
  ├─ prompt：已包含 3 次工具结果
  └─ completion：Final Answer
```

本次 trace 约 **4 步、5.7k tokens**。  
其中失败的工具调用也占一轮，错误 Observation 还会重复进入后续 prompt。

### ToolCalling

```text
第 1 次模型调用
  ├─ tool_calls：两个 calc（参数是 Python 风格表达式）
  └─ 两个都失败

第 2 次模型调用
  ├─ 上下文包含两个错误
  └─ tool_calls：两个合法 calc

第 3 次模型调用
  └─ 直接文本回答
```

本次 trace 约 **3 步、5.3k tokens**。

### CodeAgent

```text
第 1 次模型调用
  ├─ prompt：system + 工具签名 + 任务
  └─ completion：一段 Python

LocalPythonExecutor 执行：
  ├─ range / sum / len 计算
  ├─ calc 校验
  └─ final_answer(...)
```

本次 trace 约 **1 步、1.2–1.4k tokens**。

这里 CodeAgent 的优势不是“模型更聪明”，而是：

- 不需要把循环翻译成多轮 `calc` 表达式；
- 不需要为最终回答再调用一次模型；
- 工具执行和计算都在一次代码块里完成。

---

## 六、为什么同任务 token 不同

### 6.1 ReAct 的特点

- 每步 prompt 较短（实测平均约 1,247 tokens/步）；
- 但一次只做一个 Action，步数多；
- 每一步都要重新发送逐渐增长的 scratchpad；
- 工具失败会多一轮。

### 6.2 ToolCalling 的特点

- 一次可以返回多个 tool_calls，步数比 ReAct 少；
- 每次请求都携带完整的 OpenAI tools schema；
- 每步 prompt 最重（实测约 1,784 tokens/步）；
- 工具参数是结构化 JSON，解析失败率较低。

### 6.3 CodeAgent 的特点

- 一段 Python 可以完成多个工具调用、循环、计算和 final_answer；
- 每步 prompt 约 1,437 tokens；
- completion 可能更长，因为要生成代码；
- 步数最少时，总 token 最低；
- 遇到长上下文任务（RAG、Skills），额外步骤会抵消优势。

---

## 七、指标准确性边界

### 7.1 Token

Token 来自模型服务返回的 usage：

- DeepSeek 正常返回 `prompt_tokens` / `completion_tokens`；
- 如果某个兼容服务不返回 usage，统计会是 0；
- 这不是计费级账单，而是“本轮 Agent 调用的模型 usage 汇总”。

### 7.2 Steps

`steps` 是**模型调用次数**，不是工具调用次数。

```text
1 step
  ├─ 可能调用 0 个工具
  ├─ 可能调用 1 个工具
  └─ 可能调用 3 个工具（CodeAgent / ToolCalling）
```

### 7.3 Tool Calls

Tool Calls 是顶层工具执行次数：

- 不含 `final_answer`；
- 不含 ToolCalling 的文本回答；
- 不重复计算 MCP 内部嵌套工具；
- CodeAgent 只统计真实 ToolSpec 调用，不统计 `print()`、`sum()` 等 Python 内置函数。

### 7.4 Time

`duration_ms` 是服务端 Agent 循环耗时：

- 包含 LLM 调用和工具执行；
- 不包含浏览器网络、JWT 校验、数据库落库和摘要生成；
- ReAct 从 `executor.stream` 开始计时；
- MultiStep 使用 `agent.duration_seconds`。

### 7.5 不持久化

`[META]` 只属于当前一轮：

- 刷新页面不会保留上一轮统计；
- 重新进入会话也不会恢复；
- 需要对比时请重新运行任务。

---

## 八、如何自己验证

### 8.1 搜索关键函数

```bash
cd zzx-ai-agent-backend

grep -n "stream_usage" app/llm/__init__.py
grep -n "class AgentMetricsCallback\|def on_llm_end" app/llm/agent_metrics.py
grep -n "def stream_agent" app/llm/agent.py
grep -n "class OpenAIChatModel\|def generate" app/agent_core/models.py
grep -n "def _record_usage\|def run_stream" app/agent_core/agents.py
grep -n "def stream_multistep_agent" app/agent_core/runner.py
```

### 8.2 看前端 META 解析

- `zzx-ai-agent-frontend/src/api/index.js` → `connectSSE()`
- `zzx-ai-agent-frontend/src/views/SuperAgent.vue` → `[META]` 分支
- `zzx-ai-agent-frontend/src/components/ChatRoom.vue` → 统计条

前端解析逻辑：

```javascript
else if (data.startsWith('[META]')) {
  runStats.value = JSON.parse(data.slice(6).trim())
}
```

### 8.3 运行单元测试

```bash
cd zzx-ai-agent-backend
conda activate zzx-ai-agent
python -m unittest tests.test_agent_core -v
```

### 8.4 运行真实 benchmark

```bash
python scripts/benchmark_agents.py --runs 3 --tasks code_compute
```

---

## 九、代码位置索引

> 行号会随代码演进变化，建议用函数名定位；下表的“位置”以当前实现为准。

| 关注点 | 文件 | 函数/位置 |
|---|---|---|
| ReAct 模型 usage 开启 | `app/llm/__init__.py` | `ChatOpenAI(..., stream_usage=True)` |
| ReAct usage 提取 | `app/llm/agent_metrics.py` | `_extract_token_usage()` |
| ReAct LLM/Tool 回调 | `app/llm/agent_metrics.py` | `AgentMetricsCallback.on_llm_end/on_tool_start` |
| ReAct 循环与 META | `app/llm/agent.py` | `stream_agent()` |
| MultiStep 模型 usage | `app/agent_core/models.py` | `OpenAIChatModel.generate()` |
| MultiStep token 累计 | `app/agent_core/agents.py` | `MultiStepAgent._record_usage()` |
| MultiStep 主循环 | `app/agent_core/agents.py` | `MultiStepAgent.run_stream()` |
| ToolCalling 单步 | `app/agent_core/agents.py` | `ToolCallingAgent._step_stream()` |
| CodeAgent 单步 | `app/agent_core/agents.py` | `CodeAgent._step_stream()` |
| 记忆重建与上下文预算 | `app/agent_core/memory.py` | `ActionStep.to_messages()` / `AgentMemory.to_messages()` |
| 结构化 Trace 日志 | `app/agent_core/observability.py` | `AgentTrace` |
| 上下文/Trace 配置 | `app/config.py` | `MULTISTEP_CONTEXT_*` / `AGENT_TRACE_LOG_ENABLED` |
| 请求 ID 安全获取 | `app/utils/responses.py` | `get_request_id()` |
| Telemetry 持久化 | `app/telemetry.py` | `TelemetryRecorder` / `list_runs()` |
| Telemetry 管理 API | `app/routes/telemetry_admin.py` | `/api/admin/telemetry/*` |
| Telemetry 页面 | `zzx-ai-agent-frontend/src/views/TelemetryAdmin.vue` | 管理员观测台 |
| Runner META | `app/agent_core/runner.py` | `stream_multistep_agent()` |
| Flask 引擎路由 | `app/routes/manus.py` | `chat()` / `_resolve_engine()` |
| SSE 编码 | `app/utils/sse.py` | `sse_response()` |
| 前端 SSE | `zzx-ai-agent-frontend/src/api/index.js` | `connectSSE()` |
| 前端 META 展示 | `zzx-ai-agent-frontend/src/views/SuperAgent.vue` | `[META]` 分支、`runStats` |
| 引擎测试 | `tests/test_agent_core.py` | `AgentMetricsCallbackTest` 等 |
| 基准脚本 | `scripts/benchmark_agents.py` | `run_once` / `_summarize` |

---

## 十、博客版总结

> Token 不是“输入加输出”这么简单，而是每一轮模型调用的 prompt 加上 completion 的总和。  
> ReAct 的每一步 prompt 短，但步数多；ToolCalling 的步数少，但每步带完整工具 schema；CodeAgent 把多个工具、循环、计算和最终回答压进更少的 Python 动作里，因此步数最少时总 token 最低。  
> 真正决定成本的公式是：**总 token ≈ 模型调用次数 × 每步上下文成本**。  
> 优化 Agent 成本，先看提示词和步数，再看框架；先减少无效工具重试和重复上下文，再讨论“哪个引擎更省”。
