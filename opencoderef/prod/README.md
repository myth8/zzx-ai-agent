# ZZX AI Agent Production Copy

这是从开发仓库复制并裁剪出的生产部署代码集合。

## 与开发版的差异

```text
不安装 Chroma / Embedding / Reranker / PyTorch / 文档解析依赖
不注册 RAG 管理路由
Agent 工具目录不包含 rag_search
前端不包含 RAG 管理页面和入口
保留：认证、会话、Chain/ReAct/ToolCalling/Code、MCP 天气、Skills、Telemetry、MySQL、Redis
```

适合 2C2G 低并发演示/小规模部署，但建议 2C4G 或更高。

## 目录

```text
zzx-ai-agent-backend/    Flask + Gunicorn API
zzx-ai-agent-frontend/   Vue 3 + Vite + Nginx 静态站点
zzx_mcp_server/          FastMCP 天气服务
deploy/                  Nginx 与 systemd 模板
```

## 部署前

```bash
cp zzx-ai-agent-backend/.env.example zzx-ai-agent-backend/.env
cp zzx_mcp_server/.env.example zzx_mcp_server/.env
```

填写：

- MySQL；
- Redis；
- JWT_SECRET；
- ADMIN_INVITE_CODE；
- DEEPSEEK_API_KEY；
- CORS_ORIGINS；
- SENIVERSE_API_KEY。

## 前端构建

```bash
cd zzx-ai-agent-frontend
npm ci
VITE_API_BASE_URL=/api npm run build
```

将 `dist/` 放到 `/var/www/zzx-ai-agent/`。

## 后端安装

```bash
cd zzx-ai-agent-backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
gunicorn -c gunicorn.conf.py wsgi:app
```

## 完整部署步骤

- [部署步骤](deploy/部署步骤.md)
- [2C2G 配置参考](deploy/2C2G-配置参考.md)

## 部署模板

- `deploy/nginx.conf`
- `deploy/zzx-backend.service`
- `deploy/zzx-mcp.service`

systemd 模板默认安装路径：

```text
/opt/zzx-ai-agent/backend
/opt/zzx-ai-agent/mcp
```

请按实际路径修改 `WorkingDirectory` 和 `EnvironmentFile`。
