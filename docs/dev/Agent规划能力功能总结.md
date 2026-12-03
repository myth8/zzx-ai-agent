# Agent 规划能力功能总结

> 版本：v1  
> 范围：MultiStepAgent（ToolCallingAgent / CodeAgent）  
> 默认状态：关闭  
> 相关实现：`app/agent_core/planner.py`、`app/agent_core/agents.py`、`app/agent_core/memory.py`

---

## 一、功能目标

给 MultiStepAgent 增加一个**可选的 Planning 阶段**，用于长任务的任务拆解：

```text
用户任务
  → 是否启用规划？
      ├─ 否 → 原有 ReAct 主循环
      └─ 是 → 生成 TaskPlan
                → 写入 Memory
                → 进入原有 ReAct 主循环
```

### 整体流程图

```text
开始
  │
  ├─ planning_interval=0 ───────────────────────────┐
  │                                                │
  └─ planning_interval>0                            │
       │                                            │
       ▼                                            │
  是否到达规划步？                                  │
  （第 1 步或每 N 个 action step）                  │
       ├─ 否 ──────────────────────────────────────┤
       └─ 是                                        │
            ▼                                       │
       Planner 模型调用                             │
            ▼                                       │
       解析 TaskPlan                               │
         ├─ JSON 成功 ───────────────┐              │
         ├─ 列表降级 ────────────────┤              │
         └─ 解析失败 → 跳过规划 ─────┤              │
                                     ▼              │
                              PlanningStep 入 Memory │
                                     │              │
                                     └──────────────┤
                                                    ▼
                                              Action 主循环
                                                ├─ 工具/代码执行
                                                ├─ Observation 回填
                                                ├─ 继续下一步 → 重新判断规划
                                                └─ final_answer → 输出
```

### 规划降级流程图

```text
Planner 输出
  │
  ├─ 标准 JSON ──────────────► TaskPlan
  ├─ ```json 代码块 ─────────► TaskPlan
  ├─ 编号/项目符号列表 ──────► TaskPlan（parse_fallback）
  ├─ 空 steps ───────────────► 跳过本次计划
  └─ 模型异常 ───────────────► 跳过本次计划
                                      │
                                      ▼
                              继续 Action 主循环
```

设计参考 smolagents 的 `planning_interval`：

- 第 1 个 action step 前生成初始计划；
- 每 N 个 action step 前刷新计划；
- Planning 是独立模型调用，不改变工具执行逻辑；
- 规划失败自动降级，不阻断主任务。

第一版只支持：

```text
planning_interval=0   关闭
planning_interval=3   初始规划 + 每 3 个 action step 重规划
```

---

## 二、核心设计

### 1. 触发规则

```text
step_number == 1
或 (step_number - 1) % planning_interval == 0
```

`step_number` 是 action step 编号，Planning 本身不计入 `steps`。

例如 `planning_interval=3`：

```text
Step 1 前：初始规划
Step 2：执行
Step 3：执行
Step 4 前：更新规划
Step 5：执行
...
```

### 2. 规划输出

Planner 输出 JSON：

```json
{
  "goal": "为用户制定 30 天关系改善计划",
  "steps": [
    "检索知识库中的沟通与信任内容",
    "按周拆解行动",
    "补充可量化检查点"
  ],
  "success_criteria": "输出按周组织，并包含检查点"
}
```

约束：

- 3–6 步；
- 只写高层步骤，不写具体工具参数；
- 不调用工具；
- 不编造不存在的工具；
- 默认使用简体中文。

### 3. Plan 进入 Memory

新增 `PlanningStep`：

```text
SystemPromptStep
TaskStep
PlanningStep
ActionStep 1
ActionStep 2
PlanningStep（重规划）
ActionStep 4
...
```

`PlanningStep.to_messages()` 生成：

```text
assistant: ## 执行计划 ...
user: 请按上述计划继续执行任务。
```

第二个 user 消息用于角色切换，避免模型把计划当成未完成的 assistant 输出继续续写。

PlanningStep 在上下文压缩时不会被整步丢弃；如果计划本身过长，会按消息截断规则处理。

> `planner.md` 只用于独立的规划模型调用，不会注入 `project_toolcalling.md` 或 `project_code.md`。Action 引擎看到的是 `TaskPlan.to_text()` 生成的计划文本，而不是 planner Prompt 原文。

### 4. 规划失败降级

以下情况不会阻断任务：

- Planner 模型调用异常；
- 输出不是合法 JSON；
- JSON 中没有有效 `steps`；
- 计划为空。

降级策略：

```text
JSON 解析失败
  → 尝试编号/项目符号列表解析
  → 仍失败则跳过本次计划
  → 继续执行原有 ReAct 主循环
```

同时记录：

- `planning_errors`；
- `plan_error` Trace 事件；
- `error_type`。

### 5. 重规划历史

更新计划时，Planner 接收：

- 用户任务；
- 最近的 action / observation；
- 不包含 system prompt；
- 不包含历史 PlanningStep。

这样避免旧计划过度影响新计划，同时保留执行进展。

---

## 三、配置

```dotenv
# 0 = 关闭；3 = 初始规划 + 每 3 个 action step 重规划
MULTISTEP_PLANNING_INTERVAL=0

# 计划最多拆成多少步
MULTISTEP_PLANNING_MAX_STEPS=6
```

请求级覆盖：

```text
GET /api/ai/manus/chat?engine=code&planning_interval=3
```

规则：

- 不传：使用全局配置；
- `0`：关闭；
- `1`：每个 action step 前规划；
- `3`：初始 + 每 3 步；
- 允许范围：0–20；
- 只对 `toolcalling` / `code` 生效，ReAct 忽略该参数。

> 前端 ToolCalling / CodeAgent 工具栏已提供「规划」开关，默认关闭；开启后使用 `planning_interval=3`。

---

## 四、指标与可观测性

### 1. META 字段

```text
steps                      action step 数
llm_calls                  planning + action 的总模型调用数
planning_interval          本次配置
planning_calls             规划调用次数
planning_prompt_tokens     规划输入 token
planning_completion_tokens 规划输出 token
planning_duration_ms       规划耗时
plan_steps                 最后一次有效计划的步骤数
planning_errors            规划失败次数
prompt_tokens              总输入 token（含规划）
completion_tokens          总输出 token（含规划）
duration_ms                总墙钟时间（含规划）
```

### 2. 关键口径

- `steps` 仍然是 action 主循环步数，保持与历史 benchmark 可比；
- `llm_calls` 才包含 planning；
- `prompt_tokens` / `completion_tokens` 包含 planning；
- 不能只用 `steps` 比较开启 planning 前后的成本。

### 3. Trace 事件

```text
plan_start   规划开始
plan_end     规划完成
plan_error   规划失败
```

`plan_end` 记录：

- step；
- 是否初始计划；
- 计划步数；
- 是否使用降级解析；
- prompt / completion token；
- 耗时。

不记录完整计划正文，避免 Trace 泄漏用户任务内容。

### 4. Telemetry

- `plan_start / plan_end / plan_error` 会写入事件时间线；
- `context.planning` 保存规划汇总；
- 管理员观测台显示规划开销：调用次数、token、计划步数、耗时、失败次数。

---

## 五、长任务评估场景提示词

> 以下提示词用于评估 Planning，不代表当前推荐默认开启。实测结论见第七节。

### 1. 30 天关系改善计划

```text
我和女朋友异地恋半年，最近经常因为回复慢和未来规划吵架。
请先检索知识库，再为我制定一个 30 天关系改善计划。
要求：
1. 按周拆成 4 周；
2. 每周包含沟通、信任、冲突处理三类行动；
3. 每周给出可量化检查点；
4. 最后给出 3 条最容易执行、但最容易被忽视的建议。
```

### 2. 多文档观点对比

```text
请基于知识库中关于“异地恋安全感”的内容，整理一份对比报告。
要求：
1. 提炼至少 3 种不同观点；
2. 比较它们的适用前提；
3. 指出哪些建议存在冲突；
4. 给出综合建议；
5. 最后列出引用来源。
```

### 3. 周末出行规划

```text
帮我规划一个上海周末两天的出行方案。
要求：
1. 先查询当前天气；
2. 预算控制在 1500 元以内；
3. 第一天偏室内，第二天偏户外；
4. 给出时间表、交通方式和预算明细；
5. 如果天气不适合户外，给出替代方案。
```

### 4. 7 天内容运营计划

```text
我要为情感咨询账号做 7 天内容运营。
请先查看可用技能和知识库，再输出：
1. 7 天选题表；
2. 每天一条标题；
3. 每天的核心观点；
4. 每条内容适合的目标用户；
5. 最后给出发布节奏建议。
```

### 5. 三方案成本对比

```text
请比较三种情侣旅行方案的性价比。
每种方案包含交通、住宿、餐饮三项费用，人数分别为 2 人。
要求：
1. 先列出每种方案的计算过程；
2. 计算总价和人均价；
3. 按预算、舒适度、时间三个维度排序；
4. 最后给出推荐方案和理由。
```

---

## 六、实现文件

| 文件 | 作用 |
|---|---|
| `app/agent_core/planner.py` | 规划器、JSON/列表解析、失败降级 |
| `app/agent_core/prompts/planner.md` | 初始/更新规划 Prompt |
| `app/agent_core/types.py` | `TaskPlan` |
| `app/agent_core/memory.py` | `PlanningStep`、计划消息注入、上下文统计 |
| `app/agent_core/agents.py` | `planning_interval`、规划调用、指标累计 |
| `app/agent_core/observability.py` | `plan_start / plan_end / plan_error` |
| `app/agent_core/runner.py` | 请求级 planning 参数、META 字段 |
| `app/routes/manus.py` | `planning_interval` 查询参数 |
| `scripts/benchmark_agents.py` | `--planning-interval` 对比开关 |
| `tests/test_agent_core.py` | 解析、降级、重规划、指标测试 |
| `TelemetryAdmin.vue` | 规划开销与事件展示 |

---

## 七、性能结果与分析

> 完整数据：[Agent 规划能力性能对比报告](Agent规划能力性能对比报告.md)  
> 实验：2 个引擎 × 2 种模式 × 3 次重复 × 12 个任务，共 144 次运行。

### 1. 短任务

| 引擎 | 模式 | Steps 合计 | Tokens 合计 | Time 合计 |
|---|---|---:|---:|---:|
| ToolCalling | 关闭 | 48 | 92,333 | 53.4s |
| ToolCalling | 开启 | 51 | 131,248 | 92.9s |
| CodeAgent | 关闭 | 33 | 50,842 | 64.5s |
| CodeAgent | 开启 | 50 | 94,518 | 110.3s |

相对关闭：

- ToolCalling：Steps +6.2%，Tokens +42.1%，Time +73.7%；
- CodeAgent：Steps +51.5%，Tokens +85.9%，Time +71.0%。

### 2. 长任务

| 引擎 | 模式 | Steps 合计 | Tokens 合计 | Time 合计 |
|---|---|---:|---:|---:|
| ToolCalling | 关闭 | 40 | 111,947 | 144.2s |
| ToolCalling | 开启 | 40 | 150,993 | 204.9s |
| CodeAgent | 关闭 | 34 | 89,634 | 192.5s |
| CodeAgent | 开启 | 62 | 205,643 | 317.1s |

相对关闭：

- ToolCalling：Steps 0%，Tokens +34.9%，Time +42.0%；
- CodeAgent：Steps +82.4%，Tokens +129.4%，Time +64.7%。

### 3. 分任务观察

- 短任务中，Planning 基本没有减少 Steps，反而增加一次规划调用和计划上下文；
- CodeAgent 在 `single_time`、`single_calc` 等简单任务上从 1 步变成 2 步；
- CodeAgent 在 `skill_confession` 上从 1 步变成 4 步，Tokens 从 1,293 升到 12,154；
- 长任务中，CodeAgent 的 `long_travel` 从 1 步变成 5 步，`long_content` 从 1 步变成 6 步；
- 唯一明显收益是 ToolCalling 的 `long_cost`：

```text
Steps:  2 → 1
Tokens: 4,433 → 2,880
Time:   3.6s → 4.7s
```

该任务是“多方案计算 + 排序 + 推荐”，计划可以提前明确，Planning 帮助 ToolCalling 一次收敛。

### 4. 为什么会出现回退

1. **固定 overhead**：Planning 至少增加一次模型调用；
2. **计划文本常驻上下文**：每一步都要重复支付计划 token；
3. **计划诱导过度执行**：模型看到步骤后会继续探索，而不是尽早给最终答案；
4. **CodeAgent 动作语义不匹配**：自然语言计划容易被模型拆成多个代码动作，破坏“一次代码动作完成组合任务”的优势；
5. **计划缺少进度更新**：当前只做初始规划 + 固定间隔重规划，没有“当前完成到第几步”的结构化状态；
6. **任务本身不够长**：当前 12 个任务中，多数任务并不需要显式计划。

---

## 八、Planning 的优缺点

### 优点

| 优点 | 说明 |
|---|---|
| 显式任务拆解 | 多约束任务可以先形成步骤，减少遗漏 |
| 计划可观测 | 计划步数、调用次数、token、耗时可单独统计 |
| 失败安全 | 规划失败自动降级，不阻断主任务 |
| 可控开关 | 默认关闭，配置/API/前端均可控制 |
| 便于对比 | 与无计划基线共用同一套指标 |
| 可扩展 | 后续可做计划覆盖率、动态重规划、计划步骤状态 |

### 缺点

| 缺点 | 说明 |
|---|---|
| 固定成本 | 至少多一次模型调用 |
| 上下文膨胀 | 计划文本在每一步重复进入上下文 |
| 可能过度规划 | 简单任务被拆成更多步骤 |
| CodeAgent 不匹配 | 自然语言计划与代码动作协议容易冲突 |
| 计划未必被执行 | 当前没有强制的步骤完成状态 |
| 自动重规划成本高 | `planning_interval=3` 在长任务中可能多次调用 |

---

## 九、适用场景与使用建议

### 推荐使用

| 场景 | 推荐配置 | 原因 |
|---|---|---|
| 多方案对比、预算计算、排序推荐 | ToolCalling + `planning_interval=3` | 计划可以提前明确，步骤收敛收益最大 |
| 多约束、长输出、需要覆盖检查点的任务 | ToolCalling + 手动开启 | 计划可以帮助覆盖约束，但要关注 token |
| 需要展示 Agent 规划过程的管理员调试 | ToolCalling + 开启 | Telemetry 可观察规划开销 |

### 暂不推荐

| 场景 | 建议 |
|---|---|
| 简单问答、单工具、天气/时间查询 | 关闭 |
| RAG 直查、知识库单轮问答 | 关闭 |
| 创意写作、表白文案 | 关闭 |
| CodeAgent 的简单计算和组合任务 | 关闭 |
| CodeAgent 的复杂长任务 | 暂不开启，先优化计划表达方式 |

### 决策建议

```text
是否开启 Planning？
  ├─ 任务只是单轮问答 / 单工具
  │    └─ 关闭
  ├─ 任务有多个约束，但 ToolCalling 已经能稳定完成
  │    └─ 关闭，先观察
  ├─ 任务是结构化多方案对比 / 计算 / 排序
  │    └─ ToolCalling + planning_interval=3，小流量验证
  └─ 任务是 CodeAgent 复杂长任务
       └─ 暂不开启，先优化计划注入方式
```

当前建议：

```text
默认关闭
ToolCalling 结构化长任务可人工开启
CodeAgent 暂不开启
```

---

## 十、已知限制

1. 第一版只支持固定间隔，不做动态 auto 判断；
2. 计划是高层步骤，不保证模型严格按计划执行；
3. Planning 会额外增加一次模型调用，短任务可能反而变慢；
4. 重规划使用最近 action 历史，不包含旧计划；
5. 计划没有结构化的“当前完成到第几步”状态；
6. 计划质量依赖模型，JSON 解析失败会降级为无计划；
7. CodeAgent 目前没有代码化计划，是性能回退的主要原因之一。

---

## 十一、验证记录

已完成：

- `python -m unittest discover -s tests`：91 个测试通过，3 个 MySQL 集成测试跳过；
- `npm run build`：通过；
- 实际 ToolCalling 请求 `planning_interval=3`：
  - `planning_calls=1`
  - `plan_steps=3`
  - `planning_prompt_tokens=355`
  - `planning_completion_tokens=53`
  - `planning_duration_ms=906`
- `benchmark_agents.py --planning-interval 3` 烟测通过，输出包含
  `planning_calls`、`planning_tokens`、`plan_steps`；
- Telemetry 中确认：
  - `context.planning` 汇总存在；
  - 事件时间线包含 `plan_start`、`plan_end`。
- 完成 144 次 planning 开关对比：
  - 短任务：ToolCalling tokens +42.1%，CodeAgent tokens +85.9%；
  - 长任务：ToolCalling tokens +34.9%，CodeAgent tokens +129.4%；
  - 仅 ToolCalling 的 `long_cost` 出现 Steps 2→1、Tokens 4,433→2,880；
  - 结论：当前默认关闭，详见 [Agent 规划能力性能对比报告](Agent规划能力性能对比报告.md)。

## 十二、结论

Planning 是一个**默认关闭、可请求级开启**的增强能力：

- 当前 144 次实测没有证明 Planning 普遍降低 Steps 或 Token；
- 仅 ToolCalling 的结构化成本对比任务出现明确收敛；
- CodeAgent 当前不适合开启 Planning；
- 失败降级、独立指标和可观测性已经具备；
- 下一步应优先优化计划注入方式，而不是扩大默认开启范围。

推荐策略：

```text
默认：关闭
ToolCalling 结构化长任务：人工开启
CodeAgent：暂不开启
后续：先优化计划注入，再评估 auto 模式
```
