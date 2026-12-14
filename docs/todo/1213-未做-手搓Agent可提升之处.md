三条我都对着代码验了一遍。结论：**前两条的骨架是真的，第三条只做了一半**；而“成本”那条最关键的证明（缓存命中率）项目里根本没采集，面试被追问会露馅。逐条说。

| 图中的检查项                                              | 项目现状                                             | 判定                                 |
| --------------------------------------------------------- | ---------------------------------------------------- | ------------------------------------ |
| 可观测：每步输入/工具/返回值/token 全摊开，能插桩、能拦截 | 内存里全摊开；落盘时刻意脱敏；无循环内 hook          | ✅ 结构完整，⚠️ 线上只有“长度级”可观测 |
| 成本：分层压缩 + 前缀对齐，让 prompt caching 不被打断     | 三层压缩真实存在；前缀有两个断点；**没有命中率指标** | ✅ 压缩是真的，⚠️ 对齐未度量           |
| 调度：只读并发 / 写串行 / 超时中断                        | 并发白名单 + 保序写回 + 代码超时；工具与整轮无超时   | ✅ 秩序与速度都有，⚠️ 中断不完整       |

---

## 一、可观测：做到了“每步可摊开”，但没做到“全落盘”

**证据（结构上确实完整）：**

- 每步一个 `ActionStep`，字段覆盖模型入参、模型输出、tool_calls、tool_responses、observations、code_action、error、token_usage、timing —— 见 [memory.py](zzx-ai-agent-backend/app/agent_core/memory.py:29)。这是“全摊开”的载体，回放一步所需的东西都在。
- step 级是**差分统计**：每步开始前存快照，`finally` 里算出本步的 `llm_calls / prompt_tokens / completion_tokens / tool_calls / tool_errors / duration_ms`，还带上上下文压缩统计 —— [agents.py](zzx-ai-agent-backend/app/agent_core/agents.py:491)。
- 工具级有 `tool_start / tool_end / tool_error`，带 `duration_ms` 和 `parallel` 标记；CodeAgent 用 `counted_tool` 把计数钉在真实调用点，而不是用正则数代码 token（注释里专门解释了这个坑）—— [agents.py](zzx-ai-agent-backend/app/agent_core/agents.py:862)。
- 能插桩：`AgentTrace` 是旁路，sink 可替换（可接 OTel），写失败只吞异常不影响 run —— [observability.py](zzx-ai-agent-backend/app/agent_core/observability.py:54)。
- 能拦截：模型被 `OpenAIChatModel` 收口成 `generate()`，工具被 `ToolSpec` 收口，两处都是可替换边界。

**缺口（必须自己先知道）：**

1. **trace 是刻意脱敏的**：只记长度、耗时、token 增量、工具计数，**不记原始 prompt、工具参数、答案**（[observability.py](zzx-ai-agent-backend/app/agent_core/observability.py:1) 开头就写明，还有测试 `test_structured_trace_events_are_json_and_content_free` 守着）。所以“全摊开”只存在于进程内存，`ActionStep` 不落库，进程一结束就没了。
2. 没有 `step_callbacks` 这类**循环内前置钩子**（smolagents 有，本项目刻意没做）。现在的“拦截”是替换组件，不是 hook 住每一步。
3. 给浏览器的观察文本是 `compact_text` 截到 4000 字符（[utils.py](zzx-ai-agent-backend/app/agent_core/utils.py:145)），不是原文。

> 面试讲法：**“步骤对象里什么都留得下，但线上 trace 按隐私要求只留指标；要回放某一步，得先决定是否把 ActionStep 落盘。”** 别说成“全量日志”，一查就穿。

## 二、成本：三层压缩是真的，“缓存没被打断”目前只是推断

**分层压缩确实分了三层，而且方向是对的：**

| 层     | 位置                 | 做法                                                         |
| ------ | -------------------- | ------------------------------------------------------------ |
| 写入时 | 工具返回进 memory 前 | `compact_text` 默认 4000 字符，**保留头尾、砍中间**（[utils.py](zzx-ai-agent-backend/app/agent_core/utils.py:40)） |
| 组装时 | 每步重建 messages    | 只留最近 8 步、整步丢弃、单条上限 6000、总预算 32000 循环收缩（[memory.py](zzx-ai-agent-backend/app/agent_core/memory.py:133)） |
| 展示时 | SSE 下发             | 代码动作/观察各自 `compact_text`                             |

其中两个设计值得在面试里单独讲：

- **整步丢弃而不是逐条丢**：否则 assistant 的 `tool_calls` 会和它的 `tool` 响应分家，模型 API 直接 400。这是“压缩必须懂协议”的典型例子。
- **截断发生在写入时**：内容一进 memory 字节就固定了，后面每步重放的是同一段字节 —— **这才是前缀能对齐的前提**。反过来，组装时才截断，每步都可能抖。

**但“前缀对齐”有两个真实断点，而且没有度量：**

1. **压缩标记本身在变**：`[上下文压缩] 已省略较早的 N 个执行步骤` 里的 N 会随步数增长，每多删一步这段文本就变一次，从断点往后**全部缓存 miss**。把 N 去掉、改成固定文案就能修。
2. **多轮摘要会重写 system 段**：对话历史是拼进 instructions 的（[runner.py](zzx-ai-agent-backend/app/agent_core/runner.py:97)），追加式增长本来是天然对齐的，但 `update_summary` 一重写历史，整个前缀就变了。
3. **最要命的**：`models.py` 只读了 `prompt_tokens / completion_tokens`，**没读 DeepSeek 返回的 `prompt_cache_hit_tokens / prompt_cache_miss_tokens`**。全仓库 grep 不到任何 cache 字段，META 和观测台里也没有命中率。所以“让 prompt caching 不被打断”现在**没有任何证据**，只有设计意图。

> 面试讲法：**“我做了写入时截断和固定前缀顺序，理论上有利于前缀缓存；但命中率我还没接指标，下一步是把 cache_hit_tokens 打进 META。”** 这句话比硬说“缓存没被打断”强十倍。

## 三、调度：秩序这一半很扎实，中断这一半缺位

**做到的部分（而且有测试护着）：**

- **默认串行**：`parallel_safe` 默认 `False`，注释的理由很实在——多数工具带副作用（写库、扣费、调外部 API），误并发会重复执行（[tools.py](zzx-ai-agent-backend/app/agent_core/tools.py:39)）。
- **只读白名单**只有 `get_time / calc / list_skills / read_skill`（[tools.py](zzx-ai-agent-backend/app/agent_core/tools.py:198)），且要求**整批**都 safe 才并发；有测试 `test_only_allowlisted_tools_are_parallel_safe`。
- **顺序不因并发而乱**：并发执行，但结果按模型原始 `tool_calls` 下标排序后写回 memory，observation 顺序与串行完全一致（[agents.py](zzx-ai-agent-backend/app/agent_core/agents.py:384)），有测试 `test_parallel_batch_preserves_order_and_tracks_metrics`。
- **并发批内异常不外抛**，转成 tool response 交给模型自救，否则整批 future 一起失败。
- **CodeAgent 强制关闭并发**，因为无法判定模型代码里的副作用顺序（[agents.py](zzx-ai-agent-backend/app/agent_core/agents.py:836)）。这条很关键：**同一套调度策略不能跨动作语言复用**，按动作语言分别定策略才是对的。
- 超时：模型调用 120s、代码执行 30s（线程池实现，Windows 可用），失败降级成 observation 而不是中断整轮。

**缺口：**

1. **普通工具没有单次超时**。`ToolSpec.invoke` 直接调底层 callable，卡在 HTTP 上就只能等。真正有超时的只有模型调用和 Python 代码。
2. **没有整轮 deadline**。ReAct 有 `max_execution_time=90`，MultiStep 没有等价物；15 步 × (120s + 工具) 的理论上限远大于 90s。
3. **没有取消/断开处理**。[sse.py](zzx-ai-agent-backend/app/utils/sse.py:39) 不检测客户端断开，用户关页面后后端仍在跑完并计费。
4. 线程池超时**杀不掉线程**（代码注释自己承认），只是让调用方先返回。

> 面试讲法：**“我的调度原则是默认串行、只读白名单才并发、并发结果按原序回写；超时目前覆盖模型和代码执行，工具级超时和客户端断开还没做。”**

---

## 如果要把这三条补成“真的能讲”

按性价比排序，前两条都是小改动：

1. **把 `prompt_cache_hit_tokens` 打进 META 和 telemetry**（`models.py` 的 usage 解析 + `TokenUsage` 加字段 + `[META]` 加一项）。一行数据就能把“缓存有没有被打断”从推断变成实测，这是图上第 2 条唯一的硬伤。
2. **压缩文案去掉可变数字**，减少人为制造的 miss。
3. **工具级超时 + 整轮 deadline + 客户端断开中止**，把图上第 3 条的“中断”补齐。

要的话我可以直接把第 1 条改掉（涉及 `models.py`、`types.py`、`runner.py` 和一条测试），改完你就能在 META 里看到真实命中率。