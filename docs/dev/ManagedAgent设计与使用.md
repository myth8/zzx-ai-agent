# ManagedAgent 设计与使用

> 版本：v1（单层 MVP）  
> 实现：`app/agent_core/managed_agents.py`  
> 默认状态：随父 Agent 启用  
> 参考：smolagents 的 ManagedAgent 设计

---

## 一、目标

把子 Agent 注册成父 Agent 的工具：

```text
父 Agent
  ├─ get_time
  ├─ calc
  ├─ rag_search
  ├─ research_agent   ← 子 Agent
  ├─ code_analyst     ← 子 Agent
  └─ love_advisor     ← 子 Agent
```

父 Agent 只看到：

```text
工具名：research_agent
参数：{"task": "具体调研任务"}
返回：子 Agent 的最终报告
```

## 二、整体流程图

```text
父 Agent
  │
  ├─ 普通工具：get_time / calc / rag_search
  │
  └─ ManagedAgentTool：research_agent / code_analyst / love_advisor
        │
        │ 输入：{"task": "具体子任务"}
        ▼
   agent_factory()
        │
        ▼
   创建全新子 Agent
     ├─ 独立 Memory
     ├─ 独立 system prompt
     ├─ 普通工具集
     └─ run(task)
        │
        ▼
   子 Agent 最终报告 + 运行指标
        │
        ▼
   父 Agent 收到一次工具 Observation
        │
        ▼
   父 Agent 继续推理或输出最终答案
```

### 单层隔离图

```text
父 Agent tools
  ├─ base tools
  ├─ research_agent
  ├─ code_analyst
  └─ love_advisor

子 Agent tools
  ├─ base tools only
  └─ 不包含 ManagedAgentTool

结果：子 Agent 不能再委派，避免递归
```

子 Agent 的 memory、中间步骤和内部工具结果默认不进入父 Agent 上下文。

---

## 三、MVP 边界

第一版只做：

- 单层委派；
- 子 Agent 每次调用使用全新实例；
- 子 Agent 只返回最终答案；
- 子 Agent 不注册 ManagedAgent，因此不会递归；
- 父 Agent 单独统计子 Agent 的 steps / llm_calls / tokens / duration；
- 不做并行、不做取消、不做子 Agent 流式透传。

---

## 四、当前三个子 Agent

| 名称 | 类型 | 工具集 | 职责 |
|---|---|---|---|
| `research_agent` | ToolCallingAgent | `rag_search` | RAG 调研、资料整理、研究报告 |
| `code_analyst` | CodeAgent | `calc` | 循环、聚合、预算、多方案计算 |
| `love_advisor` | ToolCallingAgent | `rag_search`、`list_skills`、`read_skill` | 情感与亲密关系咨询 |

每个子 Agent：

- 拥有独立 system prompt；
- 拥有独立 Memory；
- 最多 6 步；
- 不启用 Planning；
- 输出会按 `MANAGED_AGENT_MAX_OUTPUT_CHARS` 截断。

---

## 五、实现方式

### 1. ManagedAgentTool

`ManagedAgentTool` 继承 `ToolSpec`：

```text
name
description
inputs: {task: string}
agent_factory
stats
trace
```

父 Agent 调用时：

```text
ToolSpec.invoke(arguments)
  → 取 task
  → agent_factory() 创建全新子 Agent
  → child.run(task)
  → 拿 RunResult.output
  → 累计 child steps / llm_calls / tokens / duration
  → 返回最终字符串
```

### 2. 递归隔离

父 Agent 构建子 Agent 时只传普通工具：

```text
research_agent: [rag_search]
code_analyst:   [calc]
love_advisor:   [rag_search, list_skills, read_skill]
```

不会把 `research_agent` / `code_analyst` / `love_advisor` 再传给子 Agent，所以第一版不存在无限递归。

### 3. 指标

父 Agent META 新增：

```text
managed_agent_calls
managed_agent_steps
managed_agent_llm_calls
managed_agent_prompt_tokens
managed_agent_completion_tokens
managed_agent_duration_ms
managed_agent_errors
total_prompt_tokens
total_completion_tokens
total_llm_calls
```

口径：

- `steps` / `llm_calls`：父 Agent 自身；
- `managed_agent_*`：所有子 Agent 汇总；
- `total_*`：父 + 子；
- 子 Agent 的耗时包含在父 Agent 的 `duration_ms` 中，不重复累加总耗时。

### 4. Trace

父子事件写入父 Agent 的 Trace：

```text
managed_agent_start
managed_agent_end
managed_agent_error
```

只记录：

- 子 Agent 名称；
- 任务字符数；
- steps、token、耗时、输出字符数；
- 错误类型。

不记录子 Agent 的完整输入输出。

### 5. Telemetry

- `context.managed_agents` 保存子 Agent 汇总；
- 管理员观测台显示“子 Agent”开销条；
- 时间线显示子 Agent 开始/完成/失败事件。

---

## 六、配置

```dotenv
MANAGED_AGENT_MAX_STEPS=6
MANAGED_AGENT_MAX_OUTPUT_CHARS=6000
```

父 Agent 仍然使用：

```dotenv
MULTISTEP_MAX_STEPS=15
```

子 Agent 的最终答案会作为父 Agent 的一次工具 observation 返回。

---

## 七、测试提示词

### 1. research_agent

```text
请调用 research_agent 调研异地恋中如何建立安全感，并给出 3 条可执行建议。
```

更自然的说法：

```text
帮我调研一下异地恋中如何建立安全感，先检索知识库，再给我一份带结论的报告。
```

### 2. code_analyst

```text
请调用 code_analyst 计算 1 到 100 中所有偶数的和，以及其中能被 3 整除的偶数个数。
```

```text
请让 code_analyst 比较三种旅行方案的总价和人均价，并给出推荐。
```

### 3. love_advisor

```text
请调用 love_advisor 帮我分析：我和女朋友异地恋半年，最近因为回复慢经常吵架，应该怎么改善？
```

```text
我和伴侣最近沟通变少，想要一个 30 天的关系改善计划，请让 love_advisor 先检索知识库再回答。
```

### 4. 多子 Agent 组合

```text
请先让 research_agent 调研异地恋安全感，再让 code_analyst 计算一个每月沟通时间预算，
最后综合两份结果给我一份执行计划。
```

### 5. 对照测试

```text
现在几点了？请直接调用时间工具，不要委派子 Agent。
```

用于确认父 Agent 不会把所有请求都无脑交给子 Agent。

---

## 八、一次实测结果

### research_agent

```text
父 steps=2
managed_agent_calls=1
managed_agent_steps=3
managed_agent_llm_calls=3
managed_agent_prompt_tokens=6,826
managed_agent_completion_tokens=1,522
managed_agent_duration_ms=42,823
managed_agent_errors=0
```

### code_analyst

```text
父 steps=2
managed_agent_calls=1
managed_agent_steps=1
managed_agent_llm_calls=1
managed_agent_prompt_tokens=775
managed_agent_completion_tokens=407
managed_agent_duration_ms=2,588
managed_agent_errors=0
```

### love_advisor

```text
父 steps=2
managed_agent_calls=1
managed_agent_steps=3
managed_agent_llm_calls=3
managed_agent_prompt_tokens=8,803
managed_agent_completion_tokens=1,878
managed_agent_duration_ms=16,562
managed_agent_errors=0
```

结论：

- 注册与调用链路可用；
- research_agent 的 RAG 成本最高；
- code_analyst 的子 Agent 成本最低；
- love_advisor 介于两者之间；
- 子 Agent 会增加总 token 和耗时，不能替代直接工具调用。

---

## 九、适用与不适用

### 适合

- 需要独立上下文和专用 Prompt 的任务；
- RAG 调研、报告整理；
- 复杂计算/代码分析；
- 情感咨询等垂直领域；
- 父 Agent 只需要最终结果、不需要子步骤的任务。

### 不适合

- 简单时间、天气、单次计算；
- 需要低延迟的场景；
- 需要父 Agent 精细控制每一步的任务；
- 多层嵌套委派；
- 并行多 Agent 工作流。

---

## 十、已知限制

1. 只支持单层；
2. 不支持并行和取消；
3. 子 Agent 中间步骤不向前端透传；
4. 子 Agent 复用同一模型，成本会叠加；
5. 子 Agent 输出会被截断；
6. 没有子 Agent 独立 Telemetry run，只在父 run 中聚合；
7. `ManagedAgentTool` 的描述最长会被工具 Prompt 截断到约 180 字符。
