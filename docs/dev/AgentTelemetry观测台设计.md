# Agent Telemetry 观测台设计

> 目标：借鉴 DSH 的 Telemetry 设计思想，把 Agent 的 run/step 记录持久化，并提供仅管理员可见的观测页面。  
> 相关设计：[Agent上下文管理与可观测性](Agent上下文管理与可观测性.md)  
> Token 计算：[三引擎Token计算与代码位置详解](三引擎Token计算与代码位置详解.md)  
> 部署脚本 / 提交计划：[多引擎Agent提交计划](多引擎Agent提交计划.md)

---

## 一、借鉴了 DSH 的什么

DSH 的 Telemetry 相关包（安装版中的 `@deepseek-ai/dsh-otel` 与 `@deepseek-ai/dsh-session-telemetry-otel`）有几个值得借鉴的设计：

1. **统一的 Session / event 结构**：每条记录都能关联 session、request、event sequence；
2. **显式 redaction**：记录不直接包含用户原文、工具参数等敏感内容；
3. **best-effort 传输**：观测失败不能中断主业务；
4. **独立通道**：产品行为、Session 记录互不混用；
5. **有界队列 / 批量**：避免观测写入拖垮请求。

本项目没有直接接入 OTel exporter，而是实现了一个**轻量本地 Telemetry 通道**：

```text
DSH OTel 思路
  ├─ 结构化事件
  ├─ session / request 关联
  ├─ 显式脱敏
  ├─ best-effort
  └─ 独立观测通道
        │
        ▼
本项目实现
  ├─ agent.trace JSON 事件
  ├─ MySQL run / event 两张表
  ├─ 只存长度、计数、耗时、工具名
  ├─ 写失败不阻断对话
  └─ 管理员 Telemetry 页面
```

> 这是“借鉴设计”，不是把 DSH 的 OTel exporter 搬进项目。后续如果要把数据发到 OTLP collector，可以在 `TelemetryRecorder` 后接一个 exporter。

---

## 二、数据模型

新增两张表：

### 2.1 `agent_telemetry_runs`

一次 Agent 运行一行。

| 字段 | 含义 |
|---|---|
| `id` | run ID，UUID |
| `request_id` | Flask 请求 ID |
| `session_id` | 会话 ID |
| `user_id` | 用户 ID |
| `engine` | react / toolcalling / code |
| `status` | running / succeeded / failed / cancelled |
| `started_at` / `finished_at` | UTC 时间 |
| `duration_ms` | 服务端 Agent 循环耗时 |
| `steps` | 模型调用次数 |
| `tool_calls` / `tool_errors` | 工具调用 / 失败次数 |
| `prompt_tokens` / `completion_tokens` / `total_tokens` | token 统计 |
| `context` | 上下文预算统计 JSON |
| `output_chars` | 最终答案字符数 |
| `input_text` | 原始问题，仅管理员页展示 |
| `output_text` | 最终回答，仅管理员页展示 |
| `error_type` | 异常类型 |
| `created_at` | 记录创建时间 |

### 2.2 `agent_telemetry_events`

一次运行的多条事件。

| 字段 | 含义 |
|---|---|
| `id` | 自增主键 |
| `run_id` | 关联 run |
| `seq` | 运行内序号 |
| `event_type` | run_start / llm_end / tool_start / step_end / run_finish ... |
| `payload` | 脱敏后的 JSON 事件 |
| `created_at` | 事件时间 |

索引：

- run 按 `started_at`、`engine + started_at`、`session_id` 查询；
- event 按 `run_id + seq`、`event_type + created_at` 查询。

迁移文件：

- `migrations/versions/20261124_0003_agent_telemetry.py`

执行：

```bash
cd zzx-ai-agent-backend
alembic upgrade head
```

---

## 三、事件流

```text
Agent 运行
  │
  ▼
TelemetryRecorder.start()
  ├─ 写入 agent_telemetry_runs
  └─ 生成 run_id
  │
  ▼
AgentTrace(run_id, sink=recorder.record)
  │
  ├─ run_start
  ├─ llm_end
  ├─ tool_start / tool_error
  ├─ plan_start / plan_end / plan_error
  ├─ step_end / stream_step
  ├─ max_steps_reached
  └─ run_finish / run_error
        │
        ▼
TelemetryRecorder.record()
  ├─ INSERT agent_telemetry_events
  └─ run_finish / run_error 时更新 run 汇总
```

实现位置：

- `app/telemetry.py` → `TelemetryRecorder`
- `app/agent_core/observability.py` → `AgentTrace`
- `app/agent_core/runner.py` → MultiStep run 注入
- `app/llm/agent.py` → ReAct run 注入

### 3.1 脱敏边界

trace 事件只记录：

- 长度：task_chars、output_chars；
- 数量：tools、steps、tool_calls；
- token、耗时；
- 工具名；
- 错误类型；
- 上下文预算统计。

`agent.trace` 日志仍然不记录用户消息、模型回复、工具参数、工具返回或代码正文。

但管理员观测页需要复盘问题与答案，因此在 `agent_telemetry_runs` 中额外保存：

- `input_text`：原始问题；
- `output_text`：最终回答。

这两列只通过管理员 API 返回，不写入 `agent.trace` 日志，也不进入 OTel/外部通道。它们属于“管理员可见的业务内容”，不是通用 trace payload。

### 3.2 best-effort

`TelemetryRecorder` 的所有写入都包在 try/except 中：

- 表不存在：禁用当前 run 的 telemetry，对话继续；
- DB 写入失败：禁用当前 run，记录 warning；
- 没有 Flask app context（例如 benchmark 直接调用）：自动禁用。

因此，**Telemetry 永远不能成为对话失败的原因**。

---

## 四、管理员 API

后端：

- `GET /api/admin/telemetry/conversations`
  - 参数：`engine`、`limit`
  - 按 `session_id` 聚合会话，返回会话标题、引擎、运行次数、token、成功/失败、最近运行时间
- `GET /api/admin/telemetry/runs`
  - 参数：`engine`、`status`、`session_id`、`limit`、`offset`
- `GET /api/admin/telemetry/runs/<run_id>`
  - 返回 run 详情 + 按 seq 排序的事件
- `GET /api/admin/telemetry/summary`
  - 参数：`hours`，默认 24
  - 返回 runs / succeeded / failed / running / success_rate / total_tokens / avg_duration_ms / tool_errors

权限：

- `@admin_required`
- `@admin_read_rate_limit`

文件和路由：

- `app/routes/telemetry_admin.py`
- `app/telemetry.py`
- `app/__init__.py` 注册 blueprint

示例：

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:18317/api/admin/telemetry/runs?engine=code&limit=20"
```

---

## 五、前端观测页

路由：

```text
/telemetry-admin
```

入口：

- 首页管理员的第 4 张卡片「Agent 观测台」；
- 路由 meta `requiresAdmin: true`；
- 后端接口再次校验 `admin_required`。

页面结构：

```text
智能体观测台
  ├─ 24 小时汇总
  │    ├─ 运行次数
  │    ├─ 成功率
  │    ├─ Token 用量
  │    ├─ 平均耗时
  │    └─ 工具错误
  ├─ 筛选：引擎 / 状态 / 自动刷新
  ├─ 第一列：会话列表
  │    ├─ 全部会话
  │    └─ 按 session_id 聚合的会话
  │         ├─ 会话标题
  │         ├─ 引擎
  │         ├─ 运行次数
  │         ├─ 累计 token
  │         └─ 最近运行时间
  ├─ 第二列：运行记录
  │    ├─ 时间 / 状态
  │    ├─ 步数 / 工具 / token
  │    └─ 耗时
  └─ 第三列：运行详情
       ├─ 运行元信息
       ├─ 原始问题 / 最终回答
       ├─ 规划开销（调用次数 / token / 计划步数 / 耗时）
       ├─ 步数 / 工具 / Token / 输入 / 输出 / 耗时
       ├─ 上下文预算
       ├─ 异常类型
       └─ 事件时间线
            ├─ 中文事件名
            ├─ 事件摘要
            └─ 可展开的原始 payload
```

### 5.1 视觉与交互参考

本项目前端是 Vue 3，而 [assistant-ui](https://www.assistant-ui.com/) 是 React/TypeScript 组件库，不能直接作为 Vue 组件引入。直接迁移到 React 会牵动整个前端工程，风险大于收益。

因此这次采用“借鉴交互模式、保留 Vue 实现”的方式：

- 借鉴 assistant-ui 的 thread list / thread view / composer 分层；
- Telemetry 页面改成“会话 → 运行 → 事件”三级结构；
- 中文优先的标签、状态和空状态；
- 保留现有 Vue Router、Axios、SSE 和登录体系。

如果后续确认要使用 assistant-ui 的原生组件，建议单独立项做 React 前端迁移，而不是在当前 Vue 工程里引入 React island。

文件：

- `src/views/TelemetryAdmin.vue`
- `src/router/index.js`
- `src/api/index.js`
- `src/views/Home.vue`

页面支持每 10 秒自动刷新；关闭自动刷新后可以手动刷新。

---

## 六、与 DSH Telemetry 的差异

| DSH Telemetry | 本项目 |
|---|---|
| OTel SDK / OTLP exporter | MySQL 本地存储 |
| 独立 channel、批量队列 | 每事件一次 best-effort 写入 |
| Session log / event envelope | run + event 两张表 |
| 反馈授权、匿名身份 | 登录用户 + admin 权限 |
| 外部 collector | 暂无；可后续接 OTel exporter |
| redaction 由部署方负责 | trace 只存长度/计数/工具名；问题与答案单独存管理员表 |

当前实现优先满足“本机可看、可查、可复现”，不引入 OTel 依赖。后续要做跨机采集时，可以在 `TelemetryRecorder.record()` 后增加 exporter，把 `payload` 转成 OTLP log record。

---

## 七、Langfuse 接入评估：暂不接入

在设计本地观测台时，也评估过接入 [Langfuse](https://langfuse.com/) 的可行性。结论是：**保留扩展点，但当前阶段不接入。**

### 7.1 评估过的方案

| 方案 | 工程成本 | 运行成本 | 适合场景 |
|---|---|---|---|
| Langfuse Cloud + 只同步元数据 | 0.5–1 天 | Hobby 免费 50k units/月；Core 约 $29/月起 | 快速验证、小团队 |
| Langfuse Cloud + 完整 trace / LLM generation | 1.5–3 天 | 按用量计费 | 需要完整调用链 |
| 自建 Langfuse + 完整接入 | 3–5 天 + 运维 | 免费开源核心，但需 Postgres / ClickHouse / Redis / S3 | 数据敏感、内网、长期使用 |

参考：

- [Langfuse Pricing](https://langfuse.com/pricing)
- [Langfuse Self-hosting](https://langfuse.com/docs/deployment/self-host)
- [Langfuse OpenTelemetry](https://langfuse.com/integrations/native/opentelemetry)

### 7.2 暂不接入的原因

1. **当前页面已经覆盖核心需求**  
   本地观测台已经能按会话、运行、步骤查看 token、耗时、工具调用、上下文预算和事件时间线，足以支撑当前项目的排障和博客展示。

2. **避免重复维护两套观测链路**  
   Langfuse 会引入新的 SDK、配置、数据模型和查询界面。当前项目已经有 MySQL run/event 表和管理员页，短期双写会增加维护成本，而不是减少。

3. **隐私和合规成本不低**  
   当前原始问题与最终回答只保存在本地 MySQL，且只有管理员可访问。接入 Langfuse Cloud 意味着把业务内容发到外部服务；如果只发元数据，又和现有页面能力高度重叠。自建 Langfuse 虽然数据留在内网，但需要额外的基础设施和运维。

4. **自建不是“装一个 Docker”这么简单**  
   Langfuse 的完整部署涉及 Postgres、ClickHouse、Redis、对象存储和 Web/Worker。对一个以业务功能为主的项目来说，当前收益不足以抵消这套基础设施的长期维护成本。

5. **现有架构已经保留了接入点**  
   `AgentTrace` 的 `sink` 和 `TelemetryRecorder.record()` 本来就是可组合的。未来只需要增加一个 `LangfuseSink`，不需要重写 Agent 循环：

```text
AgentTrace
  ├─ MySQL TelemetryRecorder  → 当前管理员观测台
  └─ LangfuseSink             → 未来可选的 Langfuse
```

6. **先保证“可观测性最小闭环”**  
   当前优先级是把 run / step / token / tool / 上下文预算稳定记录下来，并确保写入失败不会影响对话。等这些数据稳定后，再评估外部平台更合理。

### 7.3 什么情况下再接

建议在出现以下需求时重新评估：

- 需要跨机器、跨服务的统一 trace；
- 需要多人协作、按项目/环境管理 trace；
- 需要 Prompt 管理、数据集、评测、在线评分；
- 需要 LangChain / 非 Python 服务的统一观测；
- 需要对外提供观测数据或接入企业现有 OTel 体系；
- 有明确的用户授权和内容脱敏方案。

### 7.4 如果未来接入，建议的顺序

1. 先接 Langfuse Cloud，只同步元数据（engine、steps、tokens、tools、duration、error）；
2. 保留现有 MySQL 观测台作为兜底；
3. 加入 `LANGFUSE_ENABLED` 开关和失败隔离；
4. 确认价值后，再决定是否同步原始问题/回答，或迁移到自建实例；
5. 最后再考虑替换本地观测台。

> 暂不接入 Langfuse 不代表否定它，而是当前项目的观测规模、隐私边界和维护成本还不匹配。当前设计刻意保留了 sink 扩展点，后续可以低成本接入。

---

## 八、局限

1. **没有真实 OTel exporter**：这是本地 MySQL 观测台，不是 collector；
2. **每事件同步写 DB**：事件多时会有少量延迟，后续可改成批量队列；
3. **没有 retention 自动清理**：目前需要手动清理或后续加定时任务；
4. **没有采样**：`AGENT_TELEMETRY_ENABLED=1` 时全量记录；
5. **running 状态可能残留**：客户端断开或进程崩溃时，run 可能停在 running；
6. **没有反馈授权/匿名身份**：当前是登录用户 + 管理员查看，不是 DSH 的 feedback-only 模式；
7. **原始问题与最终回答属于业务内容**：虽然只对管理员开放，但仍需要配合保留期、访问审计和删除策略；当前尚未实现自动清理。

---

## 九、配置

```dotenv
AGENT_TRACE_LOG_ENABLED=1
AGENT_TELEMETRY_ENABLED=1
```

- `AGENT_TRACE_LOG_ENABLED`：控制 `agent.trace` JSON 日志；
- `AGENT_TELEMETRY_ENABLED`：控制 MySQL 持久化。

关闭持久化：

```dotenv
AGENT_TELEMETRY_ENABLED=0
```

---

## 十、博客总结

> DSH 的 Telemetry 设计最值得借鉴的不是“接一个 OTel SDK”，而是：  
> **结构化事件、session/request 关联、显式脱敏、best-effort、独立观测通道。**  
>
> 本项目把这套思路落到 MySQL 和 Vue 管理页：  
> Agent 每次运行、每一步、每次 LLM 调用和工具调用都可以追踪，但页面只展示 token、耗时、步数、工具名和上下文预算，不展示用户内容或工具参数。  
>
> 这样既有了可观测性，又没有把观测系统本身变成新的风险点。
