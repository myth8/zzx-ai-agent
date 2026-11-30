# 多引擎 Agent 最新提交计划

> 更新时间：2026-11-24  
> 当前分支：`develop`  
> 当前 HEAD：`25fa94f feat(agent-core): 新增模型适配器与项目化提示词`
>
> 已经提交的 4 个阶段：
>
> - `85154ef chore(config): add multi-engine agent settings and chat types`
> - `3af92f9 feat(agent-core): add shared types, memory and utilities`
> - `65d0e85 feat(agent-core): 新增工具抽象与共享工具目录`
> - `25fa94f feat(agent-core): 新增模型适配器与项目化提示词`
>
> **注意：`master` 当前落后 `develop` 29 个提交。第一次总 PR 覆盖这 29 个提交；本文后面的阶段用于总 PR 合并后的后续 PR。**  
> 本文只规划**尚未提交**的代码和文档，并为每个 commit 附上对应的 PR 标题和描述；不做本地合并。  
> 提交信息统一采用 **英文 type 前缀 + 中文说明**，例如 `feat(agent-core): 新增受限 Python 执行器`。

---

## 一、提交前确认

```bash
git branch --show-current
git log --oneline -6
git status --short
```

当前应处于 `develop`，HEAD 为 `25fa94f`，本地 `master` 与 `origin/master` 一致。

当前工作区还需要提交：

- 后端：受限执行器、`agent_core` 引擎、Telemetry、路由、测试、迁移；
- 前端：引擎选择页、观测台、会话/对话改造；
- 文档：架构、Token、上下文、可观测性、性能报告、文档索引；
- README。

不要提交：

- `.DS_Store`
- `docs/.DS_Store`
- `.workbuddy-ai/`
- `.env`
- `__pycache__/`
- `chroma_db/`
- `.github/`（如果要提交，单独开一个 CI 提交）

基线检查：

```bash
git diff --check
cd zzx-ai-agent-backend
conda activate zzx-ai-agent
python -m unittest discover -s tests
cd ../zzx-ai-agent-frontend
npm run build
cd ..
```

当前基线：**61 个测试通过，3 个 MySQL 集成测试按配置跳过**。

---

## 二、剩余提交阶段总览

```text
01 受限 Python 执行器
      │
      ▼
02 上下文预算与结构化 Trace 基础
      │
      ▼
03 MultiStepAgent 与两个子引擎
      │
      ▼
04 Telemetry 持久化与 ReAct 指标
      │
      ▼
05 三引擎路由与管理员 Telemetry API
      │
      ▼
06 引擎单元测试
      │
      ▼
07 三引擎基准脚本
      │
      ▼
08 前端引擎路由、选择页与管理员观测台
      │
      ▼
09 前端会话/对话适配与汉化
      │
      ▼
10 架构、Token、上下文与观测文档
      │
      ▼
11 性能测试报告与总结
      │
      ▼
12 基准原始数据、文档索引与提交计划
      │
      ▼
13 README
      │
      ▼
推送 develop → 创建 PR → GitHub 页面合并
```

---

## 三、逐阶段命令

### 阶段 01：受限 Python 执行器

```bash
git add zzx-ai-agent-backend/app/agent_core/local_python_executor.py

git diff --cached --check
git commit -m "feat(agent-core): 新增受限 Python 执行器"
```

**PR 标题**

```text
feat(agent-core): 新增受限 Python 执行器
```

**PR 描述**

```markdown
## 变更内容
- 新增 CodeAgent 使用的受限 AST 执行器。
- 支持白名单内置函数、模块导入、执行时间和输出长度限制。
- 保留 smolagents 的 Apache-2.0 版权头。

## 验证
- `python -m py_compile app/agent_core/local_python_executor.py`
- 后续由 `tests/test_agent_core.py` 覆盖危险 import 和 final_answer 行为。

## 依赖
- 无。
```

说明：

- 保留 smolagents 的 Apache-2.0 版权头；
- 白名单导入、dunder 限制、执行时间限制；
- `final_answer` 中断机制。

---

### 阶段 02：上下文预算与结构化 Trace 基础

```bash
git add zzx-ai-agent-backend/app/config.py \
        zzx-ai-agent-backend/.env.example \
        zzx-ai-agent-backend/app/agent_core/memory.py \
        zzx-ai-agent-backend/app/agent_core/observability.py \
        zzx-ai-agent-backend/app/utils/responses.py

git diff --cached --check
git commit -m "feat(agent-core): 新增上下文预算与结构化 Trace 基础"
```

**PR 标题**

```text
feat(agent-core): 新增上下文预算与结构化 Trace 基础
```

**PR 描述**

```markdown
## 变更内容
- 增加 `MULTISTEP_CONTEXT_*` 配置。
- AgentMemory 支持保留最近步骤、整步丢弃和消息截断。
- 增加 `AgentTrace` JSON 事件。
- `get_request_id()` 在无 Flask 上下文时安全返回占位值。

## 验证
- `python -m py_compile`
- 后续由 `tests/test_agent_core.py` 覆盖上下文压缩和 Trace 脱敏。

## 依赖
- 无。
```

包含：

- `MULTISTEP_CONTEXT_*` 配置；
- AgentMemory 字符预算、整步丢弃和消息截断；
- `AgentTrace` JSON 事件；
- `get_request_id()` 无应用上下文安全返回。

---

### 阶段 03：MultiStepAgent 与两个子引擎

```bash
git add zzx-ai-agent-backend/app/agent_core/agents.py \
        zzx-ai-agent-backend/app/agent_core/registry.py \
        zzx-ai-agent-backend/app/agent_core/__init__.py

git diff --cached --check
git commit -m "feat(agent-core): 实现 MultiStepAgent 与两个子引擎"
```

**PR 标题**

```text
feat(agent-core): 实现 MultiStepAgent 与两个子引擎
```

**PR 描述**

```markdown
## 变更内容
- 实现 `MultiStepAgent` 多步循环。
- 增加 `ToolCallingAgent` 和 `CodeAgent`。
- 增加 engine ↔ chat_type 注册表。
- 接入步骤级 Trace 和上下文预算。

## 验证
- `python -m py_compile`
- 依赖前两个 PR 的配置、Memory 和 Trace 基础。

## 依赖
- 阶段 01、02。
```

包含：

- `MultiStepAgent.run_stream()`；
- `ToolCallingAgent`；
- `CodeAgent`；
- 步骤级 trace；
- engine ↔ chat_type 注册表。

---

### 阶段 04：Telemetry 持久化与 ReAct 指标

```bash
git add zzx-ai-agent-backend/app/telemetry.py \
        zzx-ai-agent-backend/migrations/versions/20261124_0003_agent_telemetry.py \
        zzx-ai-agent-backend/migrations/versions/20261124_0004_agent_telemetry_content.py \
        zzx-ai-agent-backend/app/llm/agent_metrics.py \
        zzx-ai-agent-backend/app/llm/__init__.py \
        zzx-ai-agent-backend/app/llm/agent.py

git diff --cached --check
git commit -m "feat(agent): 新增 Telemetry 持久化与 ReAct 运行指标"
```

**PR 标题**

```text
feat(agent): 新增 Telemetry 持久化与 ReAct 运行指标
```

**PR 描述**

```markdown
## 变更内容
- 新增 `TelemetryRecorder` 和 run/event 表迁移。
- 保存原始问题、最终回答、token、steps、工具调用和上下文预算。
- ReAct 增加 usage / tool callback 指标。
- 修复嵌套 MCP 工具重复计数和天气原始 JSON 输出。

## 验证
- `alembic upgrade head`
- `python -m unittest tests.test_agent_core -v`

## 依赖
- 阶段 02、03。
```

包含：

- run / event 持久化；
- 原始问题 / 最终回答字段；
- ReAct `AgentMetricsCallback`；
- streaming usage；
- ReAct `[META]`；
- 嵌套 MCP 工具不重复计数；
- 天气输出归一化。

---

### 阶段 05：三引擎路由与管理员 Telemetry API

```bash
git add zzx-ai-agent-backend/app/agent_core/runner.py \
        zzx-ai-agent-backend/app/routes/manus.py \
        zzx-ai-agent-backend/app/routes/telemetry_admin.py \
        zzx-ai-agent-backend/app/__init__.py

git diff --cached --check
git commit -m "feat(agent): 接入三引擎路由与管理员 Telemetry API"
```

**PR 标题**

```text
feat(agent): 接入三引擎路由与管理员 Telemetry API
```

**PR 描述**

```markdown
## 变更内容
- `/api/ai/manus/chat` 支持 `engine=react|toolcalling|code`。
- 增加会话引擎校验、统一 `[META]` 和 MultiStep Runner。
- 增加管理员 Telemetry API：会话、运行、事件、汇总。
- 支持原始问题和最终回答查询。

## 验证
- 未登录接口返回 401。
- 管理员 summarized/runs/detail 接口返回正常。
- 后端全量测试通过。

## 依赖
- 阶段 04。
```

包含：

- `stream_multistep_agent()`；
- engine → chat_type 校验；
- 409 会话引擎不匹配；
- `[META]` 输出；
- 会话/运行/事件查询；
- 会话标题聚合；
- 原始问题 / 最终回答详情。

---

### 阶段 06：引擎单元测试

```bash
git add zzx-ai-agent-backend/tests/test_agent_core.py

git diff --cached --check
git commit -m "test(agent-core): 补充引擎、上下文与观测测试"
```

**PR 标题**

```text
test(agent-core): 补充引擎、上下文与观测测试
```

**PR 描述**

```markdown
## 变更内容
- 覆盖 ToolSpec、CodeAgent、ToolCallingAgent。
- 覆盖上下文压缩、Trace sink、嵌套工具计数和路由解析。
- 使用 Fake Model，不调用真实 DeepSeek。

## 验证
- `python -m unittest tests.test_agent_core -v`
- `python -m unittest discover -s tests`

## 依赖
- 阶段 03、04、05。
```

运行：

```bash
cd zzx-ai-agent-backend
python -m unittest tests.test_agent_core -v
```

---

### 阶段 07：三引擎基准脚本

```bash
git add zzx-ai-agent-backend/scripts/benchmark_agents.py

git diff --cached --check
git commit -m "chore(benchmark): 新增三引擎性能基准脚本"
```

**PR 标题**

```text
chore(benchmark): 新增三引擎性能基准脚本
```

**PR 描述**

```markdown
## 变更内容
- 新增 7 类任务 × 3 引擎的可复现基准脚本。
- 自动读取 `[META]`、统计中位数、输出原始 JSON。
- 支持预热、任务/引擎筛选。

## 验证
- `python scripts/benchmark_agents.py --runs 1 --tasks no_tool --out /tmp/agent-benchmark-smoke.json`

## 依赖
- 阶段 05。
```

烟测：

```bash
python scripts/benchmark_agents.py --runs 1 --tasks no_tool --out /tmp/agent-benchmark-smoke.json
```

---

### 阶段 08：前端引擎路由、选择页与管理员观测台

```bash
git add zzx-ai-agent-frontend/src/config/engines.js \
        zzx-ai-agent-frontend/src/router/index.js \
        zzx-ai-agent-frontend/src/views/EngineSelect.vue \
        zzx-ai-agent-frontend/src/components/EngineTabs.vue \
        zzx-ai-agent-frontend/src/views/Home.vue \
        zzx-ai-agent-frontend/src/views/TelemetryAdmin.vue \
        zzx-ai-agent-frontend/src/api/index.js

git diff --cached --check
git commit -m "feat(frontend): 新增引擎路由、选择页与管理员观测台"
```

**PR 标题**

```text
feat(frontend): 新增引擎路由、选择页与管理员观测台
```

**PR 描述**

```markdown
## 变更内容
- 增加 `/super-agent` 引擎选择页和 `/super-agent/:engine` 路由。
- 首页增加管理员「Agent 观测台」入口。
- 观测台按会话 → 运行 → 事件三级展示。
- 增加 Telemetry API 封装。

## 验证
- `npm run build`
- 管理员可访问 `/telemetry-admin`，非管理员被路由守卫拦截。

## 依赖
- 阶段 05。
```

包含：

- `/super-agent` 引擎选择；
- `/super-agent/:engine` 会话路由；
- 首页管理员「Agent 观测台」；
- 观测台会话 → 运行 → 事件三级页面；
- Telemetry API 封装。

---

### 阶段 09：前端会话/对话适配与汉化

```bash
git add zzx-ai-agent-frontend/src/views/SessionList.vue \
        zzx-ai-agent-frontend/src/views/SuperAgent.vue \
        zzx-ai-agent-frontend/src/components/ChatRoom.vue \
        zzx-ai-agent-frontend/src/views/LoveMaster.vue

git diff --cached --check
git commit -m "feat(frontend): 会话与对话页适配三引擎并汉化指标"
```

**PR 标题**

```text
feat(frontend): 会话与对话页适配三引擎并汉化指标
```

**PR 描述**

```markdown
## 变更内容
- 会话列表按引擎隔离。
- 对话页支持引擎切换、`[CODE]`/`[OBSERVE]` 展示。
- 统计和消息标签改为中文。
- 修复空会话骨架屏一直显示的问题。

## 验证
- `npm run build`
- 三个引擎各发起一次对话。

## 依赖
- 阶段 08。
```

包含：

- 会话列表按引擎隔离；
- 对话页引擎切换；
- 中文统计：步数 / 工具调用 / Token / 耗时；
- 中文消息标签：思考 / Python 动作 / 行动 / 观察 / 回答；
- `[CODE]` / `[OBSERVE]` 展示；
- 空会话欢迎语与加载状态修复。

构建：

```bash
cd zzx-ai-agent-frontend
npm run build
```

---

### 阶段 10：架构、Token、上下文与观测文档

```bash
git add "docs/dev/多引擎Agent架构与实现.md" \
        "docs/dev/三引擎Token计算与代码位置详解.md" \
        "docs/dev/Agent上下文管理与可观测性.md" \
        "docs/dev/AgentTelemetry观测台设计.md"

git diff --cached --check
git commit -m "docs: 新增多引擎架构、Token 与可观测性设计"
```

**PR 标题**

```text
docs: 新增多引擎架构、Token 与可观测性设计
```

**PR 描述**

```markdown
## 变更内容
- 新增多引擎架构与实现文档。
- 新增 Token 计算与代码位置详解。
- 新增上下文管理、可观测性和 Telemetry 观测台设计。

## 验证
- 检查 Markdown 链接和 `text` 流程图。
- 预览掘金渲染效果。

## 依赖
- 阶段 01–09。
```

---

### 阶段 11：性能测试报告与总结

```bash
git add "docs/dev/三引擎Agent性能测试报告.md" \
        "docs/dev/三引擎Agent方案设计与性能测试总结.md" \
        "docs/dev/三引擎Agent性能测试报告-v1-smolagents提示词.md"

git diff --cached --check
git commit -m "docs: 新增三引擎性能测试报告与总结"
```

**PR 标题**

```text
docs: 新增三引擎性能测试报告与总结
```

**PR 描述**

```markdown
## 变更内容
- 新增项目适配版 v2 性能报告。
- 新增 v1 历史报告存档。
- 新增适合博客发布的方案设计与性能总结。

## 验证
- 检查报告数字与原始数据一致。
- 检查 Markdown 链接。

## 依赖
- 阶段 07、10。
```

---

### 阶段 12：基准原始数据、文档索引与提交计划

```bash
git add docs/dev/agent-benchmark-v1-smolagents-prompts.json \
        docs/dev/agent-benchmark-v2-adapted.json \
        "docs/文档索引.md" \
        "docs/dev/多引擎Agent提交计划.md"

git diff --cached --check
git commit -m "docs: 新增基准原始数据、文档索引与提交计划"
```

**PR 标题**

```text
docs: 新增基准原始数据、文档索引与提交计划
```

**PR 描述**

```markdown
## 变更内容
- 增加 v1/v2 benchmark 原始 JSON。
- 增加项目文档索引。
- 更新提交计划。

## 验证
- JSON 可被 `json.load` 解析。
- 文档索引链接存在。

## 依赖
- 阶段 11。
```

---

### 阶段 13：README

```bash
git add README.md

git diff --cached --check
git commit -m "docs: 更新 README 的多引擎与可观测性入口"
```

**PR 标题**

```text
docs: 更新 README 的多引擎与可观测性入口
```

**PR 描述**

```markdown
## 变更内容
- README 增加三引擎、观测台、测试报告和文档索引入口。
- 更新项目结构说明。

## 验证
- 检查 README 链接。

## 依赖
- 阶段 10–12。
```

---

## 四、推送与创建 PR

每个阶段 `commit` 后：

```bash
git push origin develop
```

然后到 GitHub 创建 PR：

```text
base: master
head: develop
```

每个阶段上方已经给出对应的 **PR 标题** 和 **PR 描述**，直接复制即可。

> 当前 `origin` 同时配置 GitHub 和 Gitee 的 push 地址，`git push origin develop` 会同时推送两个远端；Gitee 的提交不会影响 GitHub contribution。

### PR 合并方式

建议：

- **Create a merge commit**
- 或 **Rebase and merge**

不建议 **Squash and merge**，避免改变原始提交结构。

### 如果连续提交多个阶段

如果每个 commit 都单独发 PR，建议：

1. 先合并当前 PR；
2. 在本地同步最新 master；
3. 再继续下一个提交和 PR。

否则后一个 PR 会把前一个尚未合并的提交也包含进去。

### 贡献统计前提

合并到默认分支 `master` 后，GitHub contribution 仍然要求提交作者邮箱已经绑定到 GitHub 账号。当前提交邮箱是：

```text
zhuzhuoxuan@sensetime.com
```

而 GitHub 账号 `myth8` 当前只验证了：

```text
hb.zzx@qq.com
```

合并前请先在 `Settings → Emails` 添加并验证公司邮箱，或改用已验证邮箱提交。

---

## 五、提交信息汇总

```text
feat(agent-core): 新增受限 Python 执行器
feat(agent-core): 新增上下文预算与结构化 Trace 基础
feat(agent-core): 实现 MultiStepAgent 与两个子引擎
feat(agent): 新增 Telemetry 持久化与 ReAct 运行指标
feat(agent): 接入三引擎路由与管理员 Telemetry API
test(agent-core): 补充引擎、上下文与观测测试
chore(benchmark): 新增三引擎性能基准脚本
feat(frontend): 新增引擎路由、选择页与管理员观测台
feat(frontend): 会话与对话页适配三引擎并汉化指标
docs: 新增多引擎架构、Token 与可观测性设计
docs: 新增三引擎性能测试报告与总结
docs: 新增基准原始数据、文档索引与提交计划
docs: 更新 README 的多引擎与可观测性入口
```

---

---

## 六、第一次总 PR（master ← develop）

> 注意：`master` 当前落后 `develop` **29 个提交**，不只是最近 4 个 Agent 基础设施提交。  
> 第一次总 PR 应覆盖整个 `develop` 相对 `master` 的差异，共 **29 个提交、319 个文件**。
>
> 本 PR 只包含**已经提交**到 `develop` 的内容。  
> 尚未提交的 13 个阶段（MultiStepAgent 主循环、三引擎路由、Telemetry、管理员观测台、前端引擎页等）不在本 PR 内，后续按阶段提交。

**PR 标题**

```text
feat: 合并 develop 阶段性成果与多引擎 Agent 基础设施
```

**PR 描述**

```markdown
## 概述

本 PR 将 `master` 落后于 `develop` 的 29 个提交合并回默认分支，覆盖安全认证、数据库演进、RAG 知识库、前端改造、MCP 配置、多引擎 Agent 基础设施和阶段性文档。

这是项目从早期 Demo 走向可演进 Agent 平台的一次集中合并。由于历史提交较多，建议按模块或 commit 审阅。

## 主要变更

### 1. 多引擎 Agent 基础设施
- 增加 MultiStepAgent 相关配置项、chat_type 白名单和 Jinja2 依赖。
- 增加共享类型、Memory、代码解析与截断工具。
- 增加 ToolSpec 工具抽象和共享工具目录。
- 增加 OpenAI 兼容模型适配器。
- 增加项目化 ToolCallingAgent / CodeAgent 提示词。

### 2. 安全、认证与限流
- 完善 JWT + Redis 登录会话体系。
- 增加管理员权限、邀请码和账号状态控制。
- 增加输入校验、上传安全、前端渲染安全和请求上下文。
- 增加 Redis 差异化限流与安全回归测试。

### 3. 数据库与运行记录
- 引入 SQLAlchemy 连接池和统一事务入口。
- 引入 Alembic 迁移基线并移除启动期 DDL。
- 增加 chat_runs、消息幂等提交和数据库完整性约束。
- 增加数据库预检、备份脚本和迁移说明。

### 4. RAG 知识库
- 增加 Markdown 文档规范、元数据和切片管理。
- 接入 Chroma 向量检索、BM25 关键词检索和 Cross-Encoder 重排序。
- 增加管理员 RAG 文档管理、切片预览和索引生命周期。
- 增加并发锁、索引一致性和旧索引回滚。

### 5. 前端
- 重构登录、注册、首页、会话列表和聊天页面。
- 增加 RAG 知识库管理页。
- 完善 Markdown 渲染、SSE 交互、错误提示和响应式布局。
- 调整前端开发端口和 API 代理配置。

### 6. MCP、工具与运维
- 调整天气 MCP 服务配置和端口。
- 收拢天气工具异常边界。
- 增加多设备远端配置脚本。
- 增加本地 MySQL、Redis、MCP 服务配置说明。

### 7. 文档与参考源码
- 增加项目阶段博客、开发文档和总结文档。
- 引入 smolagents 参考源码，用于 Agent 引擎设计借鉴。
- 增加掘金文字流程图规范、RAG 文档和示例素材。

## 不包含的内容

以下内容尚未提交，将在后续 PR 中按阶段提交：

- MultiStepAgent 主循环与 ToolCallingAgent / CodeAgent 运行实现。
- `engine=react|toolcalling|code` 路由与会话隔离。
- MySQL Telemetry run/event 表和 `[META]` 持久化。
- 管理员 Agent 观测台页面。
- 前端引擎选择页、会话列表和对话页三引擎适配。
- 后续性能报告、原始数据和最新设计文档。

## 验证

- 后端现有测试：`python -m unittest discover -s tests`
- 前端构建：`npm run build`
- 数据库迁移：`alembic upgrade head`
- Agent 新增基础模块：`py_compile` 和提示词渲染检查
- 新增 Agent 单元测试将在后续 PR 提交

## 配置与迁移

- 其他环境需要执行：`alembic upgrade head`
- 注意后端/前端/MCP 端口已调整：
  - 后端：`18317`
  - 前端：`17317`
  - MCP：`19317`
- 敏感配置继续使用 `.env`，不提交真实密钥。

## 评审建议

- 本 PR 较大，建议按 commit 或模块审阅，不要只看总 diff。
- 重点审阅：认证与 Redis 会话、数据库迁移、RAG 索引一致性、ToolSpec 适配层。
- 前端变更较多，建议单独检查登录、会话和 RAG 管理流程。
- 合并方式建议：**Create a merge commit** 或 **Rebase and merge**，不要 Squash。

## 已知限制

- 多引擎 Agent 目前只完成基础层，完整运行链路在后续 PR。
- 本 PR 不包含最新的管理员观测台和性能报告。
- GitHub contribution 统计仍要求提交邮箱已绑定账号。
```

### 如果仍然想拆成多个 PR

当前 29 个提交已经在同一条 `develop` 上。  
如果一定要拆 PR，只能从 `master` 新建分支并 cherry-pick 对应提交，否则后一个 PR 会包含前一个 PR 的提交。

但既然你计划先做一次总 PR，建议直接使用上面的总 PR 文案，不再拆分这 29 个历史提交。
