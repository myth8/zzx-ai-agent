# 并行工具调用设计与实现

> 版本：v1  
> 范围：只支持 ToolCallingAgent  
> 默认状态：关闭  
> 相关实现：`app/agent_core/tools.py`、`app/agent_core/agents.py`、`app/agent_core/runner.py`

---

## 一、目标

让 ToolCallingAgent 在一次模型回复包含多个**互不依赖且明确标记为 `parallel_safe`** 的工具调用时，并发执行这些工具。

不是并行多个 Agent step，而是并行同一个 assistant message 里的多个 tool call：

```text
模型一次返回：
  get_time()
  calc("2 + 3")
        │
        ▼
  ThreadPoolExecutor
        │
        ▼
  按原始 tool_call 顺序写回 Memory
```

---

## 二、整体流程图

```text
ToolCallingAgent 收到 tool_calls
        │
        ▼
开关 parallel_tool_calls 是否开启？
  ├─ 否 ──────────────────────────────┐
  └─ 是                              │
       │                             │
       ▼                             │
  是否只有 1 个调用？ ── 是 ──────────┤
       │                             │
       └─ 否                        │
            │                        │
            ▼                        │
  是否所有工具都是 parallel_safe？   │
       ├─ 否 ────────────────────────┤
       └─ 是                        │
            │                        │
            ▼                        │
      ThreadPoolExecutor             │
        ├─ 工具 A                   │
        ├─ 工具 B                   │
        └─ 工具 C                   │
            │                        │
            ▼                        │
       futures 完成                  │
            │                        │
            ▼                        │
  按原始 tool_call 顺序排序           │
            │                        │
            ▼                        │
  写回 tool_responses / Memory        │
            │                        │
            ▼                        │
      继续下一次模型调用              │
                                      ▼
                                 串行执行
```

---

## 三、并行安全工具

`ToolSpec.parallel_safe` 默认是 `False`。

当前明确标记为 `True`：

| 工具 | 原因 |
|---|---|
| `get_time` | 纯函数，只读系统时间 |
| `calc` | 纯数学计算，无共享状态 |
| `list_skills` | 只读内存中的技能目录 |
| `read_skill` | 只读技能正文 |

明确保持 `False`：

| 工具 | 原因 |
|---|---|
| `rag_search` | Chroma、BM25、Embedding、Reranker 可能共享模型/索引状态 |
| `get_now_weather` | MCP 客户端 + `asyncio.run` |
| `research_agent` | 子 Agent 内部还有模型调用与统计 |
| `code_analyst` | 同上 |
| `love_advisor` | 同上 |
| `final_answer` | 结束标记，不是真实工具 |

第一版策略：

```text
本次 batch 中只要有一个工具不是 parallel_safe
  → 整个 batch 串行
```

不做“安全工具并行 + 不安全工具串行”的混合执行，避免结果顺序和 Observation 拼接复杂化。

---

## 四、开关

```dotenv
# 默认关闭
MULTISTEP_PARALLEL_TOOL_CALLS=0

# 最大并行线程数
MULTISTEP_MAX_TOOL_WORKERS=4
```

请求级覆盖：

```text
GET /api/ai/manus/chat?engine=toolcalling&parallel_tools=1
```

规则：

- `parallel_tools=0`：串行；
- `parallel_tools=1`：允许并行，但只有全部工具安全时才真正并行；
- 不传：使用全局配置；
- 只对 ToolCallingAgent 生效，CodeAgent 永远串行。

---

## 五、执行与顺序

### 1. 结果顺序

并行完成顺序不固定，但写回 Memory 时必须按原始 tool_call 顺序：

```text
原始调用：A, B, C
完成顺序：B, A, C
写回顺序：A, B, C
```

这样模型下一轮看到的 tool response 顺序稳定，避免因并发引入不可复现的差异。

### 2. 指标

新增 META：

```text
parallel_tool_calls    本次是否允许并行
parallel_batches       实际并行执行的 batch 数
```

`tool_calls` / `tool_errors` 仍然是顶层工具计数。

### 3. Trace

并行工具使用：

```text
tool_start  tool=... parallel=true
tool_end    tool=... parallel=true
```

串行工具保持原有：

```text
tool_start  tool=...
tool_end    tool=...
```

---

## 六、实现细节

```text
ToolSpec.parallel_safe
  → build_tool_specs 标记白名单

ToolCallingAgent._can_parallelize()
  → 检查开关、数量、final_answer、parallel_safe

ToolCallingAgent._parallel_tool_calls()
  → ThreadPoolExecutor
  → as_completed 收集
  → 按 index 排序
  → 写 tool_responses
```

管理 Agent 的工具默认 `parallel_safe=False`，所以第一版子 Agent 仍串行。

---

## 七、与 smolagents 的对比

smolagents 的 ToolCallingAgent 也使用线程池并发执行同一轮的多个工具调用。它的几个设计点值得借鉴：

| 设计点 | smolagents | 当前实现 |
|---|---|---|
| 单工具调用 | 不创建线程池，直接执行 | ✅ 一致 |
| 线程池生命周期 | 每个动作批次临时创建 | ✅ 一致 |
| 最大线程数 | `max_tool_threads` | ✅ `MULTISTEP_MAX_TOOL_WORKERS` |
| 完成顺序收集 | `as_completed()` | ✅ 使用 `as_completed()` 收集 |
| 上下文传播 | `copy_context()` | ⚠️ 暂未应用 |
| 结果写回顺序 | 按 tool_call id 排序 | ✅ 按模型原始 index 排序，更稳定 |
| 工具安全约束 | 默认假设工具可并行 | ✅ 新增 `parallel_safe` 白名单 |
| 默认行为 | 由线程数参数控制 | ✅ 默认关闭，显式开启 |
| CodeAgent 并行 | 不并行代码动作 | ✅ 强制串行 |
| ManagedAgent 并行 | 可被当作工具并发 | ✅ 第一版保持串行 |

### 1. smolagents 的巧思

1. **单工具绕过线程池**：避免为一个调用付出线程创建和调度成本；
2. **每个 batch 独立 Executor**：生命周期清晰，不长期占用线程；
3. **`copy_context()` 保留 contextvars**：request id、日志和 tracing 上下文不会在子线程丢失；
4. **`as_completed()` 完成即收集**：先完成的工具先产生结果；
5. **结果集中后统一写回 Memory**：避免并发完成顺序直接影响模型上下文。

### 2. 当前实现的选择

- 保留“单工具不建池”和“每 batch 临时池”；
- 使用 `as_completed()` 收集结果，但最终按 **原始 tool_call index** 排序写回；
- 增加 `parallel_safe` 白名单，默认关闭；
- 并行工具数量受 `MULTISTEP_MAX_TOOL_WORKERS` 限制；
- CodeAgent、RAG、MCP 和 ManagedAgent 不参与第一版并行；
- 暂未应用 `copy_context()`，因为当前安全工具不依赖请求上下文；后续接入 tracing/request context 时需要补上。

### 3. 一个可改进点

当前实现是“先收集全部结果，再按原始顺序 yield”。  
smolagents 更接近“完成一个就 yield 一个”。后续可以改成：

```text
future 完成 → 立即 yield 完成事件
全部完成 → 再按原始 index 写回 Memory
```

这样既保留实时反馈，也保证上下文顺序。

---

## 八、验证结果

> 完整 3 次重复对比：[并行工具调用性能测试报告](Parallel工具调用性能测试报告.md)。

### 1. 功能验证

真实 API 测试：

```text
用户：请同时调用 get_time 和 calc 计算 2+3
engine=toolcalling
parallel_tools=1
```

结果：

```text
tool_calls=2
parallel_tool_calls=true
parallel_batches=1
tool_errors=0
```

SSE 顺序：

```text
[STEP] 并行调用工具 get_time
[STEP] 并行调用工具 calc
[STEP] 工具 get_time 执行完成
[OBSERVE] 2026-11-30 15:58:45
[STEP] 工具 calc 执行完成
[OBSERVE] 5
```

---

### 2. 单次性能烟测

`parallel_safe_pair` 任务：

```text
串行：duration_ms=1477，parallel_batches=0
并行：duration_ms=1556，parallel_batches=1
Tokens 基本一致
```

结果说明：

- 并行链路生效；
- 但 `get_time` / `calc` 太快，线程池创建与调度开销可能抵消收益；
- 后续对比测试应加入带受控延迟的测试工具，或等待更慢的安全工具出现。
- 3 次重复的 `parallel_safe_pair` 中位数：串行 2,019ms，并行 1,814ms，约 -10.2%。完整报告见 [并行工具调用性能测试报告](Parallel工具调用性能测试报告.md)。

## 九、适用与限制

### 适合

- 一次回复调用多个独立安全工具；
- 时间和计算类工具并发；
- 未来可将只读技能查询纳入；
- 不影响 Token，只优化工具执行延迟。

### 不适合

- RAG、MCP、ManagedAgent 默认并行；
- 有依赖关系的工具；
- CodeAgent；
- 需要严格按调用顺序产生副作用的工具。

### 已知限制

1. 只支持 ToolCallingAgent；
2. 只有全部工具安全时才并行；
3. 结果按原始顺序写回，不按完成顺序流式展示；
4. RAG/MCP/ManagedAgent 暂时串行；
5. 并行收益取决于工具本身的 I/O/计算耗时。


---

## 十、简历与面试表达

### 简历精简版

```text
- 实现 ToolCallingAgent 并行安全工具调用：基于 ThreadPoolExecutor
  批量执行独立工具，按原始 tool_call 顺序回写 Memory；通过
  ToolSpec.parallel_safe 白名单和默认关闭开关控制风险，
  RAG/MCP/ManagedAgent/CodeAgent 保持串行。
```

### 简历技术版

```text
- 设计 ToolCallingAgent 的并行工具调用链路：单工具绕过线程池，
  多工具按 batch 创建 ThreadPoolExecutor，使用 as_completed 收集结果，
  再按模型原始 index 写回 Memory，避免并发完成顺序污染上下文。
- 增加 parallel_safe 工具白名单与并行批次指标，明确
  get_time/calc/list_skills/read_skill 可并行，
  RAG/MCP/ManagedAgent/CodeAgent 第一版保持串行，默认关闭。
```

### 面试展开

如果面试官问“为什么要自己控制并行”，可以回答：

> 并行工具调用本身不复杂，难点是线程安全、结果顺序和可观测性。  
> 我参考 smolagents 的 ThreadPoolExecutor 思路，但增加了 `parallel_safe` 白名单，默认关闭，并只允许无共享状态的安全工具并行。结果按模型原始 tool_call 顺序写回，避免并发完成顺序影响下一轮上下文。RAG、MCP、ManagedAgent 和 CodeAgent 暂时保持串行。

如果问“与 smolagents 有什么不同”：

> smolagents 更激进，默认认为工具可以并行；我在当前项目里选择更保守的边界：先标记安全工具，默认关闭，整批全安全才并行。  
> smolagents 用 `copy_context()` 保留上下文，这一点值得借鉴；当前安全工具不依赖 request context，所以暂时没有引入，但后续接入 tracing 时会补上。
