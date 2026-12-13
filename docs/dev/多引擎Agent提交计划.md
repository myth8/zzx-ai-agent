# 多引擎 Agent 最新提交计划

> 更新时间：2026-12-13
>
> 当前分支：`develop`
>
> 当前 HEAD：`e0a61ff docs: 新增 RAG 检索优化全记录与简历要点`
>
> 第一阶段（多引擎 Agent 基础链路）的 12 个提交已完成；阶段 15–45 的代码/文档内容已经提交，但部分阶段没有独立 commit，而是合并进了相邻提交。
>
> **重要**：阶段 16/17 等提交时按整文件暂存，部分共享文件（`agents.py`、`config.py`、`runner.py`、`routes/manus.py`、前端）已经把后续 ManagedAgent / 并行 / RAG 改动一起带入。判断“是否完成”要以当前代码和本页审计表为准，不要只看 commit 标题。
>
> 提交信息统一采用 **英文 type 前缀 + 中文说明**；不做本地合并，统一走 PR。
>
> 只 add 明确列出的文件，不使用 `git add -A`。

## 当前提交状态审计（2026-12-13）

> 结论：**代码内容基本完成；阶段 28/36/42 的“更新计划”没有独立提交，本次由本页补记；另有后续新增文档/生产副本/补充实验数据尚未提交。**

| 阶段 | 状态 | 对应提交/说明 |
|---:|---|---|
| 15 | 已完成 | `7a56447` |
| 16 | 已完成 | `f6b9655` |
| 17 | 已完成 | `6aa24ba` |
| 18 | 已完成 | `56403c2` |
| 19 | 已完成 | `c1f9e94` |
| 20 | 已完成 | `0ac2e7c` |
| 21 | 已完成 | `28a8a0a` |
| 22 | 已完成 | `90ae3d3` |
| 23 | 已完成 | `65e3380` |
| 24 | 已合并 | 代码在 `f6b9655`，配置/env 在 `de5f7c2` |
| 25 | 已合并 | 测试在 `6aa24ba` |
| 26 | 已完成 | `416825c` |
| 27 | 已完成 | `449eada` |
| 28 | 本次补记 | 原计划更新未独立提交 |
| 29 | 已完成 | `242fef9` |
| 30 | 已合并 | 代码在 `f6b9655` |
| 31 | 已合并 | 测试在 `6aa24ba` |
| 32 | 已合并 | 前端指标在 `56403c2` / `416825c` |
| 33 | 已合并 | Benchmark 在 `c1f9e94` |
| 34 | 已完成 | `4544643` |
| 35 | 已完成 | `6e3c883` |
| 36 | 本次补记 | 原计划更新未独立提交 |
| 37 | 已完成 | `39a3cb0` |
| 38 | 已完成 | `2352167` |
| 39 | 已完成 | `5c5877e` |
| 40 | 已合并 | 页面在 `931144f`，API 改动并入共享前端提交 |
| 41 | 已完成 | `954e4b2` |
| 42 | 本次补记 | 原计划更新未独立提交 |
| 43 | 已完成 | `7607800` |
| 44 | 已完成 | `6918596` |
| 45 | 已完成 | `e0a61ff` |

---

## 剩余提交清单

以下文件在 `e0a61ff` 后仍未跟踪，按建议拆分提交：

| 顺序 | Commit | 文件 |
|---:|---|---|
| 1 | `docs: 新增 ECS 部署与面试准备资料` | `docs/dev/ECS部署方案.md`、`docs/interview/` |
| 2 | `docs: 新增无 RAG 生产部署副本` | `opencoderef/prod/` |
| 3 | `chore(rag): 保存补充权重实验数据` | `docs/dev/rag-eval-weights-0.2-0.8.*`、`0.3-0.7.*`、`0.5-0.5.*` |
| 4 | `ci: 新增安全测试与密钥扫描工作流` | `.github/` |
| 5 | `chore: 忽略本地缓存与系统文件` | `.gitignore`（`.DS_Store`、`.workbuddy-ai/`） |
| 6 | `docs: 对齐多引擎 Agent 提交计划状态` | `docs/dev/多引擎Agent提交计划.md` |

### 不建议提交

```text
zzx-ai-agent-backend/documents/01-markdown-guide.md
zzx-ai-agent-backend/documents/02-pdf-guide.md
zzx-ai-agent-backend/documents/03-word-guide.md
zzx-ai-agent-backend/documents/04-excel-guide.md
.DS_Store
.workbuddy-ai/
```

前四个是 RAG 测试导入生成的 Markdown，和源码/样例原始文件重复；建议删除或移到 `docs/examples` 后单独管理。后两个是本机缓存/工具目录。

---

## 一、提交前确认

```bash
git branch --show-current
git log --oneline -6
git status --short
```

当前应处于 `develop`，HEAD 为 `e0a61ff`。

当前工作区没有未暂存的源码修改，剩余未跟踪内容见上方「剩余提交清单」。

不要提交：

- `.DS_Store`
- `docs/.DS_Store`
- `.workbuddy-ai/`
- `.env`
- `__pycache__/`
- `chroma_db/`
- `zzx-ai-agent-backend/documents/01-04-*.md`（RAG 测试导入产物）

`.github/` 如果要提交，单独开一个 CI 提交。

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

当前基线：**93 个测试通过，3 个 MySQL 集成测试按配置跳过**。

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


---

# 第二阶段：Planning 功能提交计划

> 起点：`846eb60`
>
> 目标：把可选的 `planning_interval=0/3` 能力、前后端开关、测试、benchmark 和文档拆成可审阅的提交。
>
> 共 8 个阶段（阶段 15–22），继续使用英文 type + 中文说明，不走本地 merge。

## 阶段 15：Planning 基础能力（已完成 ✅）

> 已完成：`7a56447 feat(agent-core): 新增可选 Planning 基础能力`。以下命令仅作历史记录，不要重复执行。

```bash
git add zzx-ai-agent-backend/app/agent_core/planner.py \
        zzx-ai-agent-backend/app/agent_core/prompts/planner.md \
        zzx-ai-agent-backend/app/agent_core/types.py \
        zzx-ai-agent-backend/app/agent_core/memory.py

git diff --cached --check
git commit -m "feat(agent-core): 新增可选 Planning 基础能力"
```

**PR 标题**

```text
feat(agent-core): 新增可选 Planning 基础能力
```

**PR 描述**

```markdown
## 变更内容
- 新增 TaskPlan 与 PlanningStep。
- 新增 TaskPlanner、planner.md 和 JSON/列表降级解析。
- 计划按时间顺序写入 AgentMemory，上下文压缩时保留计划。

## 验证
- `python -m py_compile app/agent_core/planner.py`
- 后续阶段补充单元测试。
```

## 阶段 16：Planning 循环、开关与指标（已完成 ✅）

> 已完成：`f6b9655 feat(agent): 接入 Planning 循环、开关与规划指标`。以下命令仅作历史记录，不要重复执行。
>
> 注意：该提交按整文件暂存，已包含部分后续 ManagedAgent / 并行 / RAG 共享文件改动。

```bash
git add zzx-ai-agent-backend/app/agent_core/agents.py \
        zzx-ai-agent-backend/app/agent_core/observability.py \
        zzx-ai-agent-backend/app/config.py \
        zzx-ai-agent-backend/.env.example \
        zzx-ai-agent-backend/app/agent_core/runner.py \
        zzx-ai-agent-backend/app/routes/manus.py

git diff --cached --check
git commit -m "feat(agent): 接入 Planning 循环、开关与规划指标"
```

**PR 标题**

```text
feat(agent): 接入 Planning 循环、开关与规划指标
```

**PR 描述**

```markdown
## 变更内容
- MultiStepAgent 接入 planning_interval。
- 新增 MULTISTEP_PLANNING_INTERVAL/MAX_STEPS 配置。
- 支持请求级 planning_interval 参数。
- 新增 planning_calls/tokens/duration/plan_steps/planning_errors 指标。
- 新增 plan_start/plan_end/plan_error Trace 事件。

## 验证
- planning_interval=0 不增加模型调用。
- planning_interval=3 在第 1、4、7… 步前规划。
- 规划失败自动降级。
```

## 提交前重新核对共享文件

阶段 16 之后，以下文件可能已经部分提交：

```text
app/agent_core/agents.py
app/config.py
app/agent_core/runner.py
app/routes/manus.py
.env.example
```

继续执行阶段 23、24、29、30、38 前先运行：

```bash
git status --short
git show --stat f6b9655
```

只 add 仍然未提交的剩余改动；不要把已经提交的内容重复加入。
如果同一文件里还有后续功能改动，使用：

```bash
git add -p <file>
```

---

## 阶段 17：Planning 测试

```bash
git add zzx-ai-agent-backend/tests/test_agent_core.py

git diff --cached --check
git commit -m "test(agent-core): 补充 Planning 触发、降级与指标测试"
```

**PR 标题**

```text
test(agent-core): 补充 Planning 触发、降级与指标测试
```

**PR 描述**

```markdown
## 变更内容
- 覆盖 JSON、代码块 JSON、列表降级和空计划。
- 覆盖关闭规划、初始规划、周期重规划。
- 覆盖计划失败降级、Memory 顺序和 META 字段。
- 新增 planning_interval 参数校验测试。

## 验证
- `python -m unittest tests.test_agent_core -v`
- 全量测试 72 个通过，3 个 MySQL 集成测试跳过。
```

## 阶段 18：前端 Planning 开关与观测展示

```bash
git add zzx-ai-agent-frontend/src/api/index.js \
        zzx-ai-agent-frontend/src/views/SuperAgent.vue \
        zzx-ai-agent-frontend/src/views/TelemetryAdmin.vue

git diff --cached --check
git commit -m "feat(frontend): 增加 Planning 开关与观测展示"
```

**PR 标题**

```text
feat(frontend): 增加 Planning 开关与观测展示
```

**PR 描述**

```markdown
## 变更内容
- ToolCalling/CodeAgent 工具栏增加「规划」开关。
- 开启时携带 planning_interval=3。
- 对话统计条展示规划步数和次数。
- 观测台展示规划开销与 plan_start/plan_end/plan_error 事件。

## 验证
- `npm run build`
- ReAct 隐藏规划开关，MultiStep 引擎正常显示。
```

## 阶段 19：Planning Benchmark 支持

```bash
git add zzx-ai-agent-backend/scripts/benchmark_agents.py

git diff --cached --check
git commit -m "chore(benchmark): 增加 Planning 对比任务与开关"
```

**PR 标题**

```text
chore(benchmark): 增加 Planning 对比任务与开关
```

**PR 描述**

```markdown
## 变更内容
- 增加 --planning-interval 参数。
- 增加 5 个长任务及其成功检查。
- 输出 llm_calls、planning_calls、planning_tokens、plan_steps。
- 增加 planning 相关 summary 中位数。

## 验证
- 单任务 planning 烟测通过。
- 144 次对比实验可复现。
```

## 阶段 20：Planning 原始数据

```bash
git add docs/dev/planning-benchmark-off.json \
        docs/dev/planning-benchmark-on.json \
        docs/dev/planning-long-off.json \
        docs/dev/planning-long-on.json

git diff --cached --check
git commit -m "chore(benchmark): 保存 Planning 对比原始数据"
```

**PR 标题**

```text
chore(benchmark): 保存 Planning 对比原始数据
```

**PR 描述**

```markdown
## 变更内容
- 保存短任务 planning off/on 原始结果。
- 保存长任务 planning off/on 原始结果。
- 共 144 次运行，供报告和复现使用。

## 验证
- 四个 JSON 均可被 `json.load` 解析。
- 元数据包含 planning_interval。
```

## 阶段 21：Planning 文档与 README

```bash
git add "docs/dev/Agent规划能力功能总结.md" \
        "docs/dev/Agent规划能力测试计划.md" \
        "docs/dev/Agent规划能力性能对比报告.md" \
        "docs/dev/AgentTelemetry观测台设计.md" \
        "docs/文档索引.md" \
        README.md

git diff --cached --check
git commit -m "docs: 新增 Planning 功能、测试与性能报告"
```

**PR 标题**

```text
docs: 新增 Planning 功能、测试与性能报告
```

**PR 描述**

```markdown
## 变更内容
- 新增 Planning 功能总结、测试计划和 144 次性能对比报告。
- 补充规划事件、指标口径和长任务场景。
- README 和文档索引增加 Planning 入口。
- 明确当前默认关闭、CodeAgent 暂不推荐的结论。

## 验证
- Markdown 链接存在。
- 文档内无 Mermaid，统一使用 text 流程图。
```

## 阶段 22：更新提交计划

```bash
git add "docs/dev/多引擎Agent提交计划.md"

git diff --cached --check
git commit -m "docs: 更新多引擎 Agent 提交计划"
```

**PR 标题**

```text
docs: 更新多引擎 Agent 提交计划
```

**PR 描述**

```markdown
## 变更内容
- 记录第一阶段 12 个提交已完成。
- 新增第二阶段 Planning 的 8 个阶段。
- 补充每阶段 add/commit 命令和 PR 文案。

## 验证
- 只包含提交计划文档。
```

---

## 第二阶段提交信息汇总

```text
feat(agent-core): 新增可选 Planning 基础能力
feat(agent): 接入 Planning 循环、开关与规划指标
test(agent-core): 补充 Planning 触发、降级与指标测试
feat(frontend): 增加 Planning 开关与观测展示
chore(benchmark): 增加 Planning 对比任务与开关
chore(benchmark): 保存 Planning 对比原始数据
docs: 新增 Planning 功能、测试与性能报告
docs: 更新多引擎 Agent 提交计划
```

## 推送与 PR

每个阶段 commit 后：

```bash
git push origin develop
```

创建 PR 时：

```text
base: master
head: develop
```

每个阶段已附带 PR 标题和描述。若每个 commit 单独发 PR，先合并当前 PR 后再继续下一个，避免后一个 PR 包含前一个提交。

> 当前 `develop` 已包含第一阶段和 Planning 改动；PR 的实际 diff 会随合并状态变化，以 GitHub 页面为准。


---

# 第三阶段：ManagedAgent 与工具可观测性

> 起点：`846eb60`
> 前置：阶段 15–22 的 Planning 改动。
> 说明：ManagedAgent 与 Planning 改到了同一批文件（`agents.py`、`config.py`、`runner.py`、`tests`、前端和 README）。如果严格按功能拆分，提交共享文件时需要用 `git add -p` 选择 hunk；下面的命令按“文件边界”给出，直接 add 文件会把同文件里的 Planning 改动一起提交。

## 阶段 23：ManagedAgent 工具目录

```bash
git add zzx-ai-agent-backend/app/agent_core/managed_agents.py \
        zzx-ai-agent-backend/app/agent_core/__init__.py

git diff --cached --check
git commit -m "feat(agent-core): 新增 ManagedAgent 工具目录"
```

**PR 标题**

```text
feat(agent-core): 新增 ManagedAgent 工具目录
```

**PR 描述**

```markdown
## 变更内容
- 新增 ManagedAgentTool 与 ManagedAgentStats。
- 注册 research_agent、code_analyst、love_advisor 三个单层子 Agent。
- 子 Agent 使用独立实例、独立 Memory 和普通工具集，不注册 ManagedAgent。

## 验证
- `python -m py_compile app/agent_core/managed_agents.py`
- 子 Agent 工具集不包含 ManagedAgent，验证无递归。
```

## 阶段 24：ManagedAgent 指标与工具 Trace

```bash
git add zzx-ai-agent-backend/app/agent_core/agents.py \
        zzx-ai-agent-backend/app/agent_core/observability.py \
        zzx-ai-agent-backend/app/agent_core/runner.py \
        zzx-ai-agent-backend/app/config.py \
        zzx-ai-agent-backend/.env.example \
        zzx-ai-agent-backend/app/routes/manus.py

git diff --cached --check
git commit -m "feat(agent): 接入 ManagedAgent 指标与工具 Trace"
```

**PR 标题**

```text
feat(agent): 接入 ManagedAgent 指标与工具 Trace
```

**PR 描述**

```markdown
## 变更内容
- 父 Agent 汇总子 Agent 的 calls/steps/llm_calls/tokens/duration。
- META 增加 managed_agent_* 和 total_* 字段。
- 新增 managed_agent_start/end/error Trace。
- MultiStepAgent 新增 tool_start/tool_end/tool_error，记录真实工具名。

## 验证
- 父 Agent 的 tool_calls 仍只计顶层工具。
- 子 Agent 成本计入 managed_agent_* 和 total_*。
```

## 阶段 25：ManagedAgent 与工具 Trace 测试

```bash
git add zzx-ai-agent-backend/tests/test_agent_core.py

git diff --cached --check
git commit -m "test(agent-core): 补充 ManagedAgent 与工具 Trace 测试"
```

**PR 标题**

```text
test(agent-core): 补充 ManagedAgent 与工具 Trace 测试
```

**PR 描述**

```markdown
## 变更内容
- 覆盖子 Agent 输出、统计、缺失 task 和失败路径。
- 覆盖三个子 Agent 目录与无递归约束。
- 覆盖 CodeAgent/ToolCallingAgent 的真实工具名 Trace。
- 覆盖 META 中 managed_agent_* 与 total_* 字段。

## 验证
- `python -m unittest tests.test_agent_core -v`
- 全量测试 91 个通过，3 个 MySQL 集成测试跳过。
```

## 阶段 26：常驻指标与子 Agent 前端展示

```bash
git add zzx-ai-agent-frontend/src/components/ChatRoom.vue \
        zzx-ai-agent-frontend/src/views/SuperAgent.vue \
        zzx-ai-agent-frontend/src/views/TelemetryAdmin.vue

git diff --cached --check
git commit -m "feat(frontend): 常驻展示运行指标与子 Agent"
```

**PR 标题**

```text
feat(frontend): 常驻展示运行指标与子 Agent
```

**PR 描述**

```markdown
## 变更内容
- 将步数/工具/Token/耗时移到 ChatRoom 顶部工具栏，滚动时常驻。
- 统计条增加规划、子 Agent 信息。
- 观测台显示子 Agent 开销和 tool_start/tool_end/tool_error 事件。

## 验证
- `npm run build`
- 长对话滚动后统计条仍可见。
```

## 阶段 27：ManagedAgent 文档

```bash
git add "docs/dev/ManagedAgent设计与使用.md" \
        "docs/文档索引.md" \
        README.md

git diff --cached --check
git commit -m "docs: 新增 ManagedAgent 设计与使用文档"
```

**PR 标题**

```text
docs: 新增 ManagedAgent 设计与使用文档
```

**PR 描述**

```markdown
## 变更内容
- 新增 ManagedAgent 目标、单层边界、整体流程图和递归隔离图。
- 补充三个子 Agent、配置、指标、测试提示词和已知限制。
- README 与文档索引增加入口。

## 验证
- 流程图使用 text 代码块，不使用 Mermaid。
- Markdown 链接存在。
```

## 阶段 28：更新提交计划

```bash
git add "docs/dev/多引擎Agent提交计划.md"

git diff --cached --check
git commit -m "docs: 更新多引擎 Agent 提交计划"
```

**PR 标题**

```text
docs: 更新多引擎 Agent 提交计划
```

**PR 描述**

```markdown
## 变更内容
- 记录 Planning 阶段之后的 ManagedAgent 工作。
- 增加 ManagedAgent、工具 Trace、常驻指标和文档阶段。

## 验证
- 仅更新提交计划文档。
```

---

## 第三阶段提交信息汇总

```text
feat(agent-core): 新增 ManagedAgent 工具目录
feat(agent): 接入 ManagedAgent 指标与工具 Trace
test(agent-core): 补充 ManagedAgent 与工具 Trace 测试
feat(frontend): 常驻展示运行指标与子 Agent
docs: 新增 ManagedAgent 设计与使用文档
docs: 更新多引擎 Agent 提交计划
```

## 共享文件提示

严格按阶段拆 hunk 时，重点处理：

```text
zzx-ai-agent-backend/app/agent_core/agents.py
zzx-ai-agent-backend/app/agent_core/config.py
zzx-ai-agent-backend/app/agent_core/runner.py
zzx-ai-agent-backend/tests/test_agent_core.py
zzx-ai-agent-frontend/src/views/SuperAgent.vue
zzx-ai-agent-frontend/src/views/TelemetryAdmin.vue
README.md
```

这些文件同时包含 Planning 和 ManagedAgent 改动：

```bash
git add -p <file>
```

如果不想拆 hunk，可以把共享文件合并到阶段 16/17/18/21，只把 `managed_agents.py`、ManagedAgent 文档和工具 Trace 事件单独提交。


---

# 第四阶段：并行安全工具调用

> 起点：`846eb60`
> 前置：阶段 15–22 Planning、阶段 23–28 ManagedAgent。
> 说明：并行功能与 Planning/ManagedAgent 共享 `config.py`、`agents.py`、`runner.py`、`routes/manus.py`、前端和 README。严格按功能拆分时，共享文件需要用 `git add -p` 选择 hunk。

## 阶段 29：并行安全工具能力与配置

```bash
git add zzx-ai-agent-backend/app/agent_core/tools.py \
        zzx-ai-agent-backend/app/config.py \
        zzx-ai-agent-backend/.env.example

git diff --cached --check
git commit -m "feat(agent-core): 新增并行安全工具能力与配置"
```

**PR 标题**

```text
feat(agent-core): 新增并行安全工具能力与配置
```

**PR 描述**

```markdown
## 变更内容
- ToolSpec 增加 parallel_safe，默认 False。
- 标记 get_time、calc、list_skills、read_skill 为安全工具。
- 增加 MULTISTEP_PARALLEL_TOOL_CALLS 和 MULTISTEP_MAX_TOOL_WORKERS。
- RAG、MCP、ManagedAgent、final_answer 保持非并行安全。

## 验证
- `python -m py_compile app/agent_core/tools.py app/config.py`
- 白名单工具与预期一致。
```

## 阶段 30：ToolCallingAgent 并行执行

```bash
git add zzx-ai-agent-backend/app/agent_core/agents.py \
        zzx-ai-agent-backend/app/agent_core/runner.py \
        zzx-ai-agent-backend/app/routes/manus.py

git diff --cached --check
git commit -m "feat(agent): ToolCallingAgent 支持并行安全工具调用"
```

**PR 标题**

```text
feat(agent): ToolCallingAgent 支持并行安全工具调用
```

**PR 描述**

```markdown
## 变更内容
- 多工具 batch 使用 ThreadPoolExecutor 并行执行。
- 只有全部工具 parallel_safe 才并行。
- 结果按原始 tool_call 顺序写回 Memory。
- 新增 parallel_tools 请求参数。
- META 增加 parallel_tool_calls、parallel_batches。
- CodeAgent 强制串行。

## 验证
- parallel_tools=0 时行为不变。
- parallel_tools=1 时安全工具产生并行 batch。
- 不安全 batch 自动串行。
```

## 阶段 31：并行工具测试

```bash
git add zzx-ai-agent-backend/tests/test_agent_core.py

git diff --cached --check
git commit -m "test(agent-core): 补充并行工具调用测试"
```

**PR 标题**

```text
test(agent-core): 补充并行工具调用测试
```

**PR 描述**

```markdown
## 变更内容
- 覆盖 parallel_safe 白名单。
- 覆盖安全工具并发执行、结果顺序和并行指标。
- 覆盖不安全 batch 回退串行。
- 覆盖开关关闭、单工具和 CodeAgent 不并行。
- 覆盖并行参数校验。

## 验证
- `python -m unittest tests.test_agent_core -v`
- 全量测试通过。
```

## 阶段 32：前端并行指标展示

```bash
git add zzx-ai-agent-frontend/src/components/ChatRoom.vue \
        zzx-ai-agent-frontend/src/views/SuperAgent.vue \
        zzx-ai-agent-frontend/src/views/TelemetryAdmin.vue

git diff --cached --check
git commit -m "feat(frontend): 展示并行工具调用指标"
```

**PR 标题**

```text
feat(frontend): 展示并行工具调用指标
```

**PR 描述**

```markdown
## 变更内容
- 聊天窗口顶部常驻显示并行 batch 数。
- 观测台显示 parallel_batches 和 parallel_safe 工具事件。
- tool_start/tool_end 事件显示“并行”标记。

## 验证
- `npm run build`
- 旧 run 没有 parallel 字段时不报错。
```

## 阶段 33：并行对比 Benchmark

```bash
git add zzx-ai-agent-backend/scripts/benchmark_agents.py

git diff --cached --check
git commit -m "chore(benchmark): 增加串行并行对比任务"
```

**PR 标题**

```text
chore(benchmark): 增加串行并行对比任务
```

**PR 描述**

```markdown
## 变更内容
- 增加 parallel_safe_pair 任务（get_time + calc）。
- 增加 --parallel-tools 和 --include-parallel 参数。
- 输出 parallel_tool_calls、parallel_batches。
- 增加并行批次 summary 中位数。

## 验证
- 单次串行/并行烟测通过。
- multi_tool 因天气工具不安全保持串行。
```

## 阶段 34：并行对比原始数据

```bash
git add docs/dev/parallel-benchmark-off.json \
        docs/dev/parallel-benchmark-on.json

git diff --cached --check
git commit -m "chore(benchmark): 保存串行并行对比原始数据"
```

**PR 标题**

```text
chore(benchmark): 保存串行并行对比原始数据
```

**PR 描述**

```markdown
## 变更内容
- 保存 parallel_safe_pair 与 multi_tool 的串行/并行结果。
- 每个任务 3 次重复，共 12 次运行。

## 验证
- 两个 JSON 均可被 json.load 解析。
- 元数据包含 parallel_tools。
```

## 阶段 35：并行工具文档

```bash
git add "docs/dev/Parallel工具调用设计与实现.md" \
        "docs/dev/Parallel工具调用测试计划.md" \
        "docs/dev/Parallel工具调用性能测试报告.md" \
        "docs/文档索引.md" \
        README.md

git diff --cached --check
git commit -m "docs: 新增并行工具调用设计、测试与性能报告"
```

**PR 标题**

```text
docs: 新增并行工具调用设计、测试与性能报告
```

**PR 描述**

```markdown
## 变更内容
- 新增并行工具调用设计、流程图和 smolagents 对比。
- 新增测试计划和串行/并行性能报告。
- README 和文档索引增加入口。
- 明确默认关闭、安全白名单和 CodeAgent/ManagedAgent 串行边界。

## 验证
- Markdown 链接存在。
- 流程图使用 text 代码块，不使用 Mermaid。
```

## 阶段 36：更新提交计划

```bash
git add "docs/dev/多引擎Agent提交计划.md"

git diff --cached --check
git commit -m "docs: 更新多引擎 Agent 提交计划"
```

**PR 标题**

```text
docs: 更新多引擎 Agent 提交计划
```

**PR 描述**

```markdown
## 变更内容
- 记录 Planning、ManagedAgent 之后的并行工具调用工作。
- 增加并行能力、测试、前端、benchmark 和文档阶段。

## 验证
- 仅更新提交计划文档。
```

---

## 第四阶段提交信息汇总

```text
feat(agent-core): 新增并行安全工具能力与配置
feat(agent): ToolCallingAgent 支持并行安全工具调用
test(agent-core): 补充并行工具调用测试
feat(frontend): 展示并行工具调用指标
chore(benchmark): 增加串行并行对比任务
chore(benchmark): 保存串行并行对比原始数据
docs: 新增并行工具调用设计、测试与性能报告
docs: 更新多引擎 Agent 提交计划
```

## 共享文件提示

并行功能与 Planning/ManagedAgent 共享以下文件：

```text
zzx-ai-agent-backend/app/config.py
zzx-ai-agent-backend/app/agent_core/agents.py
zzx-ai-agent-backend/app/agent_core/runner.py
zzx-ai-agent-backend/app/routes/manus.py
zzx-ai-agent-backend/tests/test_agent_core.py
zzx-ai-agent-frontend/src/views/SuperAgent.vue
zzx-ai-agent-frontend/src/views/TelemetryAdmin.vue
README.md
```

严格拆分时：

```bash
git add -p <file>
```

如果不拆 hunk，可以把共享文件合并到 Planning/ManagedAgent 对应阶段，只单独提交 `tools.py` 白名单、benchmark 数据、并行文档和前端展示。


---

# 第五阶段：RAG 多格式导入与异步索引

> 起点：`846eb60`
> 前置：阶段 15–36 的 Planning、ManagedAgent、并行工具与文档。
> 边界：支持 `.md/.pdf/.docx/.xlsx`；不解析图片；不支持 `.doc/.xls`；继续使用 Chroma + BM25；上传后异步重建索引。

## 阶段 37：多格式解析器

```bash
git add zzx-ai-agent-backend/app/rag_import \
        zzx-ai-agent-backend/requirements.txt

git diff --cached --check
git commit -m "feat(rag): 新增多格式文档解析器"
```

**PR 标题**

```text
feat(rag): 新增多格式文档解析器
```

**PR 描述**

```markdown
## 变更内容
- 新增 Markdown/PDF/DOCX/XLSX 解析器。
- 统一输出 Markdown，保留 Front Matter。
- 只提取文本和表格，不解析图片。
- 增加扩展名、MIME、PDF magic、OOXML zip 结构校验。
- 增加 pymupdf、python-docx、openpyxl 依赖。

## 验证
- `python -m unittest tests.test_rag_import -v`
- Markdown/PDF/DOCX/XLSX 样例均可解析。
```

## 阶段 38：源文件元数据与异步索引

```bash
git add zzx-ai-agent-backend/app/rag_documents.py \
        zzx-ai-agent-backend/app/routes/rag_admin.py \
        zzx-ai-agent-backend/app/config.py \
        zzx-ai-agent-backend/.env.example \
        zzx-ai-agent-backend/migrations/versions/20261201_0005_rag_import_sources.py

git diff --cached --check
git commit -m "feat(rag): 增加导入元数据与异步索引任务"
```

**PR 标题**

```text
feat(rag): 增加导入元数据与异步索引任务
```

**PR 描述**

```markdown
## 变更内容
- rag_documents 增加 source_type/source_filename/source_sha256/parser 等字段。
- 上传后返回 202 和 index_job，后台单 worker 串行重建索引。
- 新增 index-jobs 状态查询接口。
- 后台失败时将文档标记 failed，保留 Markdown 供重试。
- 当前仍使用 Chroma，不切换 PostgreSQL + pgvector。

## 验证
- `alembic upgrade head`
- 上传 DOCX 后 job 从 running 到 succeeded。
- 索引状态达到 UP_TO_DATE。
```

## 阶段 39：RAG 导入测试

```bash
git add zzx-ai-agent-backend/tests/test_rag_import.py \
        zzx-ai-agent-backend/tests/test_rag_management.py

git diff --cached --check
git commit -m "test(rag): 补充多格式解析与异步导入测试"
```

**PR 标题**

```text
test(rag): 补充多格式解析与异步导入测试
```

**PR 描述**

```markdown
## 变更内容
- 覆盖 Markdown/PDF/DOCX/XLSX 解析。
- 覆盖损坏文件、Office magic 和异步上传 job。
- 保留原 Markdown 上传同步兼容测试。
- 覆盖异步任务返回 202 和 queued 状态。

## 验证
- `python -m unittest discover -s tests`
- 91 个测试通过，3 个 MySQL 集成测试跳过。
```

## 阶段 40：前端多格式导入与删除弹窗

```bash
git add zzx-ai-agent-frontend/src/api/index.js \
        zzx-ai-agent-frontend/src/views/RagAdmin.vue

git diff --cached --check
git commit -m "feat(frontend): 支持多格式导入与异步索引状态"
```

**PR 标题**

```text
feat(frontend): 支持多格式导入与异步索引状态
```

**PR 描述**

```markdown
## 变更内容
- RAG 管理页支持 .md/.pdf/.docx/.xlsx。
- 上传进度增加解析转换和后台索引阶段。
- 轮询 index-jobs 并在成功后刷新文档和索引状态。
- 显示来源徽标和转换警告。
- 删除确认改为自定义弹窗，包含文档信息、影响说明和删除中状态。

## 验证
- `npm run build`
- Markdown 上传、DOCX 异步导入和删除弹窗手动验证。
```

## 阶段 41：RAG 导入文档与测试样例

```bash
git add "docs/dev/RAG多格式导入设计.md" \
        "docs/examples/rag-import-samples" \
        "docs/文档索引.md" \
        README.md

git diff --cached --check
git commit -m "docs: 新增 RAG 多格式导入设计与测试样例"
```

**PR 标题**

```text
docs: 新增 RAG 多格式导入设计与测试样例
```

**PR 描述**

```markdown
## 变更内容
- 新增 Markdown 规范、切片逻辑和 WeKnora 分层借鉴分析。
- 记录异步索引、无图片、Chroma 边界。
- 增加 Markdown/PDF/DOCX/XLSX 测试样例和说明。
- README 和文档索引增加入口。

## 验证
- 样例均通过 parser 和 split_markdown_text。
- Markdown 链接存在。
```

## 阶段 42：更新提交计划

```bash
git add "docs/dev/多引擎Agent提交计划.md"

git diff --cached --check
git commit -m "docs: 更新多引擎 Agent 提交计划"
```

**PR 标题**

```text
docs: 更新多引擎 Agent 提交计划
```

**PR 描述**

```markdown
## 变更内容
- 记录第四阶段并行工具之后的 RAG 多格式导入工作。
- 增加解析器、异步索引、测试、前端和文档阶段。

## 验证
- 仅更新提交计划文档。
```

---

## 第五阶段提交信息汇总

```text
feat(rag): 新增多格式文档解析器
feat(rag): 增加导入元数据与异步索引任务
test(rag): 补充多格式解析与异步导入测试
feat(frontend): 支持多格式导入与异步索引状态
docs: 新增 RAG 多格式导入设计与测试样例
docs: 更新多引擎 Agent 提交计划
```

## 第六阶段提交信息汇总

```text
feat(rag): 优化中文 BM25 与混合检索
docs: 保存 RAG 检索评测与优化结果
docs: 新增 RAG 检索优化全记录与简历要点
```

## 共享文件提示

`RagAdmin.vue` 同时包含：

- 多格式上传；
- 异步索引轮询；
- 删除确认弹窗。

若要把删除弹窗拆成单独 commit，需要：

```bash
git add -p zzx-ai-agent-frontend/src/views/RagAdmin.vue
```

当前计划按一个前端提交处理，避免 hunk 过于零碎。

`config.py`、`.env.example` 也同时包含 Planning/ManagedAgent/并行/RAG 配置，严格拆分时同样需要 `git add -p`。


---

# 第六阶段：RAG 检索评测与优化

> 起点：RAG 多格式导入完成后
> 目标：用 36 条 query 建立可重复评测，修复 BM25 中文、RRF 截断、元数据硬过滤和 Reranker 候选问题，使混合检索优于纯向量基线。

## 阶段 43：中文 BM25 与混合检索优化

```bash
git add zzx-ai-agent-backend/app/llm/rag.py \
        zzx-ai-agent-backend/app/config.py \
        zzx-ai-agent-backend/.env.example \
        zzx-ai-agent-backend/scripts/evaluate_rag.py \
        zzx-ai-agent-backend/tests/test_rag_management.py \
        "docs/dev/rag-eval-dataset.json"

git diff --cached --check
git commit -m "feat(rag): 优化中文 BM25 与混合检索"
```

**PR 描述**

```markdown
## 变更内容
- BM25 改为中文字符 n-gram tokenizer。
- Fusion Top K 扩大到 10，使用 chunk_id 去重。
- RRF 权重配置化，默认 0.4/0.6。
- 元数据过滤候选不足时回退全库。
- Reranker 候选数配置为 8，并支持预热。
- 新增 RAG 检索评测脚本和 36 条 query 数据集。
- 增加 tokenizer 与元数据回退测试。

## 验证
- 混合检索 Recall@5 0.875，高于纯向量 0.856。
- 后端 93 个测试通过。
```

## 阶段 44：RAG 评测报告与优化文档

```bash
git add "docs/dev/RAG检索测试计划.md" \
        "docs/dev/RAG检索评测报告.md" \
        "docs/dev/RAG检索优化方案.md" \
        "docs/dev/RAG检索优化结果.md" \
        docs/dev/rag-eval-result.json \
        docs/dev/rag-eval-result.md \
        docs/dev/rag-eval-final.json \
        docs/dev/rag-eval-final.md \
        docs/dev/rag-eval-v*.json \
        docs/dev/rag-eval-v*.md \
        "docs/文档索引.md" \
        README.md \
        "docs/dev/多引擎Agent提交计划.md"

git diff --cached --check
git commit -m "docs: 保存 RAG 检索评测与优化结果"
```

**PR 描述**

```markdown
## 变更内容
- 保存基线、各阶段实验和最终混合检索结果。
- 记录 BM25/RRF/元数据/Reranker 的对照结论。
- 更新 README 和文档索引。

## 验证
- 最终结果：Recall@5 0.875，nDCG@5 0.882。
- 所有结果 JSON 可由 evaluate_rag.py 复现。
```

## 阶段 45：RAG 优化全记录与简历要点

```bash
git add "docs/dev/RAG检索优化全记录.md" \
        "docs/dev/RAG项目简历要点.md" \
        "docs/dev/多引擎Agent提交计划.md" \
        "docs/文档索引.md" \
        README.md

git diff --cached --check
git commit -m "docs: 新增 RAG 检索优化全记录与简历要点"
```

**PR 标题**

```text
docs: 新增 RAG 检索优化全记录与简历要点
```

**PR 描述**

```markdown
## 变更内容
- 汇总从基线诊断到 P0–P2 优化的完整过程。
- 记录最终 Recall@5 0.875、nDCG@5 0.882 的实验结果。
- 增加简历 bullet、项目亮点和面试口述版本。
- 更新文档索引和 README。

## 验证
- 文档内容与 rag-eval-final.json 一致。
- 不改代码。
```

---

## 第六阶段验证摘要

```text
基线混合链路 Recall@5：0.6477
最终混合链路 Recall@5：0.8750
纯向量基线 Recall@5：0.8561

最终 nDCG@5：0.8819
同轮纯向量 nDCG@5：0.8311

后端测试：93 passed，3 skipped
```
