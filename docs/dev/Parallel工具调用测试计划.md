# 并行工具调用测试计划

> 对应设计：[并行工具调用设计与实现](Parallel工具调用设计与实现.md)  
> 首轮结果：[并行工具调用性能测试报告](Parallel工具调用性能测试报告.md)  
> 目标：验证串行/并行开关、工具白名单、顺序、指标和性能差异。

---

## 一、固定测试工具

并行测试只使用以下 `parallel_safe=True` 工具：

```text
get_time
calc
list_skills
read_skill
```

性能对比建议只用：

```text
get_time + calc
```

原因：

- 两者无依赖；
- 都安全；
- 执行时间稳定；
- 不涉及 RAG/MCP/模型加载。

明确排除：

```text
rag_search
get_now_weather
research_agent
code_analyst
love_advisor
final_answer
```

---

## 二、单元测试

文件：`zzx-ai-agent-backend/tests/test_agent_core.py`

覆盖：

- `get_time / calc / list_skills / read_skill` 标记为 `parallel_safe`；
- `rag_search / get_now_weather` 不是；
- ManagedAgent 不是；
- 两个安全工具确实并发执行；
- 结果按原始 tool_call 顺序写回；
- 不安全 batch 整批串行；
- 开关关闭时 `parallel_batches=0`；
- 单个工具不并行；
- 并行指标 `parallel_batches`、`tool_calls`、`tool_errors`；
- Trace 的 `tool_start/tool_end` 带 `parallel` 字段。

运行：

```bash
cd zzx-ai-agent-backend
python -m unittest tests.test_agent_core -v
```

---

## 三、接口测试

### 1. 并行开关开启

```bash
curl -N -H "Authorization: Bearer $TOKEN" \
  --get \
  --data-urlencode 'message=请在同一轮同时调用 get_time 和 calc 计算 2+3。' \
  --data-urlencode 'engine=toolcalling' \
  --data-urlencode 'parallel_tools=1' \
  http://127.0.0.1:18317/api/ai/manus/chat
```

预期：

- SSE 出现“并行调用工具 get_time / calc”；
- `[META].parallel_tool_calls=true`；
- `[META].parallel_batches=1`；
- `tool_calls=2`；
- `tool_errors=0`。

### 2. 并行开关关闭

```bash
curl -N -H "Authorization: Bearer $TOKEN" \
  --get \
  --data-urlencode 'message=请在同一轮同时调用 get_time 和 calc 计算 2+3。' \
  --data-urlencode 'engine=toolcalling' \
  --data-urlencode 'parallel_tools=0' \
  http://127.0.0.1:18317/api/ai/manus/chat
```

预期：

- 串行调用；
- `parallel_tool_calls=false`；
- `parallel_batches=0`；
- 结果与开启时一致。

### 3. 不安全工具 batch

```text
请同时查询上海天气并检索异地恋知识库，然后总结。
```

预期：

- 即使 `parallel_tools=1`，`parallel_batches=0`；
- `get_now_weather` / `rag_search` 串行执行。

### 4. 单个安全工具

```text
现在几点了？
```

预期：

- 不创建线程池；
- `parallel_batches=0`；
- `tool_calls=1`。

### 5. CodeAgent

```text
engine=code&parallel_tools=1
```

预期：

- 仍串行；
- `parallel_batches=0`；
- 工具行为不变。

### 6. 非法参数

```text
parallel_tools=abc
```

预期：HTTP 400，错误码 `PARALLEL_INVALID`。

---

## 四、性能对比

### 串行

```bash
cd zzx-ai-agent-backend
python scripts/benchmark_agents.py \
  --runs 3 \
  --engines toolcalling \
  --tasks parallel_safe_pair,multi_tool \
  --include-parallel \
  --out ../docs/dev/parallel-benchmark-off.json
```

### 并行

```bash
python scripts/benchmark_agents.py \
  --runs 3 \
  --engines toolcalling \
  --tasks parallel_safe_pair,multi_tool \
  --include-parallel \
  --parallel-tools \
  --out ../docs/dev/parallel-benchmark-on.json
```

### 观察指标

| 指标 | 预期 |
|---|---|
| 成功率 | 两者一致 |
| `steps` | 两者一致 |
| `tool_calls` | 两者一致 |
| `total_tokens` | 两者基本一致 |
| `parallel_batches` | 串行 0，并行 ≥1 |
| `duration_ms` | 真实 I/O 工具应下降；`get_time/calc` 太快时可能持平或略升 |
| `tool_errors` | 两者一致 |

### 任务选择

- `parallel_safe_pair`：`get_time + calc`，两个工具都安全，预期产生并行 batch；
- `multi_tool`：时间 + 计算 + 天气，天气不安全，所以整批仍串行，用作对照组。

`parallel_safe_pair` 已加入 benchmark 的 `PARALLEL_TASKS`，通过 `--include-parallel` 启用，只比较 ToolCallingAgent。

初步烟测：

```text
串行：1477ms，parallel_batches=0
并行：1556ms，parallel_batches=1
Tokens 基本一致
```

`get_time` / `calc` 执行太快，线程池开销可能大于收益。  
要验证“并行收益”，应增加一个带受控 `sleep` 的测试工具，或等待 RAG/MCP 等更慢且线程安全的工具。

---

## 五、验收标准

- [ ] 默认关闭，行为与改造前一致；
- [ ] 只有全部工具 `parallel_safe` 才并行；
- [ ] 结果按原始 tool_call 顺序写回；
- [ ] 不安全 batch 自动串行；
- [ ] CodeAgent 不并行；
- [ ] ManagedAgent 不并行；
- [ ] 指标 `parallel_batches`、`tool_calls`、`tool_errors` 正确；
- [ ] 后端全量测试通过；
- [ ] 前端构建通过；
- [ ] 串行/并行 benchmark 产出对比 JSON。

---

## 六、风险

1. 安全工具内部如果未来引入共享状态，需要重新评估；
2. `list_skills/read_skill` 当前只读安全，但技能目录若支持热更新需加锁；
3. 并行完成顺序与 Memory 顺序不同，前端事件顺序需要接受；
4. `get_now_weather`、RAG、ManagedAgent 仍串行，整体延迟不一定明显下降；
5. 线程池会增加资源占用，`max_tool_workers` 不应设置过大。
