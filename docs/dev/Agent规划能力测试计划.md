# Agent 规划能力测试计划

> 对应功能：[Agent 规划能力功能总结](Agent规划能力功能总结.md)  
> 目标：验证 Planning 的触发、解析、降级、指标、上下文和长任务收益。  
> 首轮实测结果见：[Agent 规划能力性能对比报告](Agent规划能力性能对比报告.md)。

---

## 一、测试范围

### 后端单元测试

文件：`zzx-ai-agent-backend/tests/test_agent_core.py`

覆盖：

- JSON 计划解析；
- Markdown 代码块包裹的 JSON；
- 编号列表降级解析；
- 空/非法计划降级；
- 计划最大步数截断；
- planning_interval=0 关闭；
- planning_interval=1 初始规划；
- planning_interval=2 每 2 步重规划；
- 规划失败不阻断任务；
- PlanningStep 进入 Memory；
- 计划按时间顺序注入；
- 规划历史不包含旧计划；
- META 中 planning 字段。

### 后端集成测试

- `/api/ai/manus/chat?planning_interval=0|3`；
- 非法 `planning_interval` 返回 400；
- ReAct 忽略 planning 参数；
- SSE 中出现规划提示；
- `[META]` 字段完整；
- Telemetry `context.planning` 与事件时间线。

### 前端验证

- ToolCalling / CodeAgent 工具栏显示「规划」开关，ReAct 隐藏；
- 开启规划后请求带 `planning_interval=3`；
- 统计条显示规划步数 / 调用次数；
- 观测台显示“规划开销”条；
- 事件时间线显示“规划开始 / 规划完成 / 规划失败”；
- 运行详情不因缺少 planning 字段报错；
- `npm run build` 通过。

### 性能测试

- 现有 7 个短任务：planning=0 vs planning=3；
- 新增 5 个长任务：planning=0 vs planning=3；
- ToolCalling / CodeAgent 各 3 次重复；
- 记录成功率、Steps、LLM Calls、Token、耗时、计划覆盖率。

---

## 二、单元测试清单

| 用例 | 输入 | 预期 |
|---|---|---|
| JSON 解析 | 合法 JSON 3 步 | 读取 goal / steps / success_criteria |
| 代码块 JSON | ```json ... ``` | 正确剥离代码块 |
| 超出步数 | 4 步，max=3 | 截断为 3 步 |
| 编号列表 | `1. ... 2. ...` | 降级解析成功，`parse_fallback=True` |
| 空输出 | `""` | 无有效计划，不抛异常 |
| 关闭规划 | interval=0 | 不增加模型调用 |
| 初始规划 | interval=1 | 模型调用 +1，Memory 有 PlanningStep |
| 周期重规划 | interval=2，3 个 action | 2 次规划，第 2 次 `is_initial=False` |
| 规划失败 | 空计划 + 正常 final | 任务成功，`planning_errors=1` |
| 计划顺序 | action1 / plan2 / action2 | 消息顺序为 action1 → plan2 → action2 |
| 计划历史 | 重规划 | Planner 历史不含旧 PlanningStep |
| META | Runner FakeAgent | `steps` 与 `llm_calls` 分离 |

运行：

```bash
cd zzx-ai-agent-backend
python -m unittest tests.test_agent_core -v
```

---

## 三、手动接口测试

### 1. 关闭规划

```bash
curl -N -H "Authorization: Bearer $TOKEN" \
  --get \
  --data-urlencode "message=用一句话介绍 Agent 观测台" \
  --data-urlencode "engine=code" \
  --data-urlencode "planning_interval=0" \
  http://127.0.0.1:18317/api/ai/manus/chat
```

预期：

- 没有“正在生成执行计划”；
- `[META].planning_calls=0`；
- `steps == llm_calls`（无 final fallback 时）。

### 2. 开启规划

```bash
curl -N -H "Authorization: Bearer $TOKEN" \
  --get \
  --data-urlencode "message=请制定一个 30 天关系改善计划，先检索知识库，再按周拆解" \
  --data-urlencode "engine=code" \
  --data-urlencode "planning_interval=3" \
  http://127.0.0.1:18317/api/ai/manus/chat
```

预期：

- 出现“正在生成执行计划 / 已生成 N 步执行计划”；
- `[META].planning_calls>=1`；
- `[META].plan_steps>=1`；
- `prompt_tokens` 包含规划 token；
- `duration_ms` 包含规划耗时。

### 3. 非法参数

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:18317/api/ai/manus/chat?message=test&engine=code&planning_interval=-1"
```

预期：HTTP 400，错误码 `PLANNING_INVALID`。

### 4. ReAct 兼容

```bash
curl -N -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:18317/api/ai/manus/chat?message=你好&engine=react&planning_interval=3"
```

预期：正常 ReAct 回复，忽略 planning。

### 5. 规划失败降级

在测试环境让 Planner 返回：

```text
not a valid plan
```

或者 mock 模型异常。  
预期：

- 对话仍然完成；
- META 中 `planning_errors=1`；
- 事件时间线有 `plan_error`；
- 不出现前端错误页。

---

## 四、集成测试

### Telemetry 观测台

1. 发起一次 `planning_interval=3` 的 run；
2. 打开 `/telemetry-admin`；
3. 选择运行；
4. 检查：
   - “规划开销”显示调用次数、token、计划步数、耗时、失败数；
   - 时间线包含“规划开始 / 规划完成”；
   - 原始 payload 中有 `plan_end`；
5. 检查旧 run 没有 planning 字段时不报错。

### 数据库降级

- 不启动 Flask app context 时，Telemetry 仍应禁用；
- 规划事件写入失败不应影响 Agent 主循环。

---

## 五、Benchmark 对比

### 命令

关闭规划：

```bash
cd zzx-ai-agent-backend
python scripts/benchmark_agents.py \
  --runs 3 \
  --engines toolcalling,code \
  --planning-interval 0 \
  --out ../docs/dev/agent-benchmark-planning-off.json
```

开启规划：

```bash
python scripts/benchmark_agents.py \
  --runs 3 \
  --engines toolcalling,code \
  --planning-interval 3 \
  --out ../docs/dev/agent-benchmark-planning-on.json
```

### 任务矩阵

#### 短任务（用于观察 overhead）

- `no_tool`
- `single_time`
- `single_calc`
- `multi_tool`

#### 长任务（用于观察收益）

- 30 天关系改善计划
- 多文档观点对比
- 周末出行规划
- 7 天内容运营计划
- 三方案成本对比

可将长任务加入 benchmark 的 `TASKS` 列表，或单独维护 planning benchmark JSON。

### 指标

| 指标 | 说明 |
|---|---|
| success_rate | 任务成功率 |
| steps | action 步数 |
| llm_calls | 总模型调用数 |
| planning_calls | 规划调用次数 |
| planning_tokens | 规划 token |
| total_tokens | 总 token |
| duration_ms | 总耗时 |
| plan_steps | 计划步数 |
| plan_coverage | 最终答案覆盖计划步骤的比例 |
| plan_order | 计划顺序是否合理（人工 0–3 分） |

### 预期分析

- 短任务：planning 大概率增加 token 和耗时；
- 长任务：planning 可能减少 action steps，但不必然减少总 token；
- CodeAgent 可能比 ToolCalling 更受益于计划；
- 需要验证 planning 的额外调用是否被减少的步骤抵消。

---

## 六、验收标准

### 功能

- [ ] `planning_interval=0` 行为与改造前一致；
- [ ] `planning_interval=3` 在第 1、4、7… 步前规划；
- [ ] 规划失败不阻断任务；
- [ ] 计划进入 Memory，并在上下文中按时间顺序出现；
- [ ] `[META]` 中 steps 与 llm_calls 分离；
- [ ] Telemetry 可查看规划事件与开销。

### 稳定性

- [ ] 后端全量测试通过；
- [ ] 前端构建通过；
- [ ] 规划失败路径有测试覆盖；
- [ ] 空计划、非法 JSON、代码块 JSON 均不抛异常。

### 性能

- [ ] 产出 planning off/on 对比 JSON；
- [ ] 报告中区分 action steps、总 LLM calls、planning tokens；
- [ ] 给出“什么场景值得开启 planning”的结论。

---

## 七、回归风险

1. `steps` 口径改变可能影响旧 benchmark 对比；本次已保持 `steps=action steps`，新增 `llm_calls`；
2. PlanningStep 注入可能增加 system 上下文长度；
3. 重规划历史过滤可能丢失部分细节；
4. 规划失败如果未捕获，会中断主任务；必须保留降级测试；
5. Telemetry 旧数据没有 planning 字段，前端必须使用可选链。
