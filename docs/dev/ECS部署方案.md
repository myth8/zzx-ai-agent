# ECS 全服务部署方案

> 目标：在一台阿里云 ECS 上部署前端、后端、MCP Server、MySQL、Redis、Chroma 和 RAG 模型。
> 适用项目：ZZX AI Agent
> 结论：**2 vCPU / 2 GiB 不适合部署全部服务，尤其不适合加载 Reranker。**

---

## 一、配置结论

图中配置：

```text
ecs.e-c1m1.large
2 vCPU
2 GiB
Alibaba Cloud Linux 3.2104 LTS 64位
```

### 可以做什么

- 只部署前端 Nginx；
- 或者只部署轻量后端 API（不加载本地模型）；
- 或者作为学习/演示机，使用外部 MySQL/Redis，并关闭 Reranker。

### 不建议做什么

```text
2C2G 同时运行：
前端 + Flask + MySQL + Redis + Chroma + Embedding + Reranker + MCP
```

原因：内存会非常紧张，Reranker 和 Embedding 模型容易触发 OOM。

### 推荐配置

| 用途 | 推荐配置 |
|---|---|
| 只跑前端/演示 | 2C2G 可用 |
| 完整后端，不启用 Reranker | 2C4G 起步 |
| 全部服务 + Reranker | **4C8G 推荐** |
| 正式生产 | 4C8G 或更高，MySQL 建议独立 RDS |

磁盘建议：

```text
系统盘：至少 40GB
推荐：60GB ESSD
```

模型、PyTorch、依赖、Docker 镜像和数据库会占用较多磁盘。

网络：

```text
3Mbps 可以部署
但首次下载模型会较慢
建议使用国内镜像或预先把模型缓存上传
```

---

## 二、操作系统选择

### 推荐：Ubuntu 22.04 LTS 64位

理由：

- 软件源完整；
- Nginx/MySQL/Redis 安装简单；
- 社区资料多；
- 与当前 Python 3.11、Node 20 工具链兼容性好。

购买页如果可以选择，建议：

```text
Ubuntu 22.04 LTS 64位
```

### 如果只能用 Alibaba Cloud Linux 3.2104 LTS

也可以，但需要把下面命令中的 `apt` 换成 `dnf`，并自行确认 MySQL 8 的软件源。
本文按 Ubuntu 22.04 LTS 编写。

---

## 三、部署架构

```text
公网
  │
  ▼
Nginx :80 / :443
  ├─ /          → 前端 dist 静态文件
  └─ /api/      → 127.0.0.1:18317 Flask/Gunicorn
                         │
                         ├─ MySQL 127.0.0.1:3306
                         ├─ Redis 127.0.0.1:6379
                         ├─ Chroma (本地目录，不是独立端口服务)
                         ├─ BGE Embedding（进程内）
                         └─ BGE Reranker（进程内，懒加载）

MCP Server 127.0.0.1:19317（独立 Python 进程）
```

注意：

- Chroma 当前是嵌入式向量库，数据在 `chroma_db/`，不是单独启动的服务；
- MySQL、Redis、后端和 MCP 都不应该直接暴露公网；
- 安全组只开放 22、80、443。

---

## 四、部署前准备

### 1. 安全组

入方向：

```text
22   SSH，建议限制来源 IP
80   HTTP
443  HTTPS
```

不要开放：

```text
3306 MySQL
6379 Redis
18317 后端
19317 MCP
```

### 2. 登录服务器

```bash
ssh root@<ECS公网IP>
```

创建部署用户：

```bash
adduser zzx
usermod -aG sudo zzx
su - zzx
```

### 3. 基础软件

```bash
sudo apt update
sudo apt install -y \
  git curl wget unzip build-essential \
  nginx mysql-server redis-server \
  python3.11 python3.11-venv python3.11-dev
```

安装 Node 20（仅构建前端时需要）：

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
node -v
npm -v
```

> 2C2G 机器建议在前端本地构建，上传 `dist/`，不要在服务器上跑 Vite 构建。

---

## 五、MySQL 初始化

启动并设置开机自启：

```bash
sudo systemctl enable --now mysql
sudo mysql_secure_installation
```

创建数据库和用户：

```bash
sudo mysql
```

```sql
CREATE DATABASE zzx_agent_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER 'zzx_agent'@'127.0.0.1'
  IDENTIFIED BY '<强密码>';

GRANT ALL PRIVILEGES ON zzx_agent_db.*
  TO 'zzx_agent'@'127.0.0.1';

FLUSH PRIVILEGES;
EXIT;
```

低内存机器可以加一个 MySQL 配置：

```bash
sudo tee /etc/mysql/mysql.conf.d/zzx.cnf >/dev/null <<'EOF'
[mysqld]
bind-address = 127.0.0.1
innodb_buffer_pool_size = 256M
performance_schema = OFF
EOF

sudo systemctl restart mysql
```

---

## 六、Redis

```bash
sudo systemctl enable --now redis-server
redis-cli ping
```

应返回：

```text
PONG
```

确认 Ubuntu 的 Redis 默认只监听本机：

```bash
grep -E '^bind|^protected-mode' /etc/redis/redis.conf
```

建议：

```text
bind 127.0.0.1 ::1
protected-mode yes
```

---

## 七、部署后端

### 1. 拉取代码

```bash
cd /home/zzx
git clone <你的仓库地址> zzx-ai-agent
cd zzx-ai-agent
```

### 2. 创建 Python 环境

```bash
cd zzx-ai-agent-backend
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

先装 CPU 版 PyTorch，避免下载 CUDA 大包：

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
```

### 3. 配置环境变量

```bash
cp .env.example .env
nano .env
```

至少修改：

```dotenv
APP_ENV=production
APP_HOST=127.0.0.1
APP_PORT=18317

MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=zzx_agent
MYSQL_PASSWORD=<强密码>
MYSQL_DB=zzx_agent_db

REDIS_URL=redis://127.0.0.1:6379/0

JWT_SECRET=<至少 32 字节随机字符串>
CORS_ORIGINS=http://<ECS公网IP或域名>

DEEPSEEK_API_KEY=<你的 key>

RAG_DOCUMENTS_DIR=documents
RAG_CHROMA_DIR=chroma_db
RAG_INDEX_ASYNC=1
RAG_BM25_TOKENIZER=char_ngram
RAG_FUSION_TOP_K=10
RAG_RERANK_TOP_K=3
RAG_RERANK_CANDIDATE_K=8
RAG_VECTOR_WEIGHT=0.4
RAG_BM25_WEIGHT=0.6
RAG_METADATA_FILTER_MIN_CHUNKS=5
```

> 如果先用 HTTP 访问，`CORS_ORIGINS` 写 `http://公网IP`。
> 如果配置了 HTTPS，写 `https://域名`。

### 4. 数据库迁移

```bash
source .venv/bin/activate
alembic upgrade head
```

### 5. 目录权限

```bash
mkdir -p documents chroma_db logs
chown -R zzx:zzx documents chroma_db logs
```

### 6. 启动后端

先手动验证：

```bash
source .venv/bin/activate
gunicorn -c gunicorn.conf.py wsgi:app
```

另一个终端：

```bash
curl http://127.0.0.1:18317/api/health
```

成功后 `Ctrl+C`，改为 systemd。

### 7. systemd 服务

```bash
sudo tee /etc/systemd/system/zzx-backend.service >/dev/null <<'EOF'
[Unit]
Description=ZZX AI Agent Backend
After=network.target mysql.service redis-server.service

[Service]
User=zzx
Group=zzx
WorkingDirectory=/home/zzx/zzx-ai-agent/zzx-ai-agent-backend
EnvironmentFile=/home/zzx/zzx-ai-agent/zzx-ai-agent-backend/.env
ExecStart=/home/zzx/zzx-ai-agent/zzx-ai-agent-backend/.venv/bin/gunicorn -c gunicorn.conf.py wsgi:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now zzx-backend
sudo systemctl status zzx-backend
```

查看日志：

```bash
journalctl -u zzx-backend -f
```

> 当前 RAG 索引和模型是进程内状态，`gunicorn.conf.py` 固定 1 worker + 4 threads。
> 不要为了并发直接加 worker，否则不同 worker 可能看到不同索引。

---

## 八、部署 MCP Server

```bash
cd /home/zzx/zzx-ai-agent/zzx_mcp_server
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env
```

配置：

```dotenv
APP_ENV=production
LOG_LEVEL=INFO
SENIVERSE_API_KEY=<你的天气 key>
MCP_HOST=127.0.0.1
MCP_PORT=19317
MCP_PATH=/mcp
```

测试：

```bash
python server.py
```

systemd：

```bash
sudo tee /etc/systemd/system/zzx-mcp.service >/dev/null <<'EOF'
[Unit]
Description=ZZX MCP Server
After=network.target

[Service]
User=zzx
Group=zzx
WorkingDirectory=/home/zzx/zzx-ai-agent/zzx_mcp_server
EnvironmentFile=/home/zzx/zzx-ai-agent/zzx_mcp_server/.env
ExecStart=/home/zzx/zzx-ai-agent/zzx_mcp_server/.venv/bin/python server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now zzx-mcp
sudo systemctl status zzx-mcp
```

默认地址：

```text
http://127.0.0.1:19317/mcp
```

---

## 九、部署前端

### 方案 A：本地构建后上传（推荐 2C2G）

本机：

```bash
cd zzx-ai-agent-frontend
npm ci
VITE_API_BASE_URL=/api npm run build
```

上传：

```bash
scp -r dist zzx@<ECS_IP>:/home/zzx/zzx-ai-agent/zzx-ai-agent-frontend/
```

服务器：

```bash
sudo mkdir -p /var/www/zzx-ai-agent
sudo rsync -av --delete \
  /home/zzx/zzx-ai-agent/zzx-ai-agent-frontend/dist/ \
  /var/www/zzx-ai-agent/
sudo chown -R www-data:www-data /var/www/zzx-ai-agent
```

### 方案 B：服务器构建（4C8G 可用）

```bash
cd /home/zzx/zzx-ai-agent/zzx-ai-agent-frontend
npm ci
VITE_API_BASE_URL=/api npm run build
```

---

## 十、Nginx 配置

当前仓库的 `nginx.conf` 把 `/api/` 代理到了外部 `www.codefather.cn`，部署到自己的 ECS 时必须改成本机后端。

```bash
sudo tee /etc/nginx/sites-available/zzx-ai-agent >/dev/null <<'EOF'
server {
    listen 80;
    server_name _;

    root /var/www/zzx-ai-agent;
    index index.html;

    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;

    location / {
        try_files $uri $uri/ /index.html;
    }

    location ^~ /api/ {
        proxy_pass http://127.0.0.1:18317/api/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # SSE / 流式对话
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 600s;
    }

    location ~* \.(js|css|png|jpg|jpeg|gif|ico|svg|woff|woff2|ttf|eot)$ {
        expires 1y;
        access_log off;
    }
}
EOF

sudo ln -sf /etc/nginx/sites-available/zzx-ai-agent /etc/nginx/sites-enabled/zzx-ai-agent
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx
```

访问：

```text
http://<ECS公网IP>/
```

### HTTPS（可选，推荐）

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d <你的域名>
```

配置 HTTPS 后记得改：

```dotenv
CORS_ORIGINS=https://<你的域名>
```

---

## 十一、模型与内存注意事项

### 1. Embedding

当前使用：

```text
BAAI/bge-small-zh-v1.5
```

模型本身不大，但 PyTorch + SentenceTransformers 运行时会占内存。

### 2. Reranker

当前使用：

```text
BAAI/bge-reranker-base
```

Reranker 很重，首次加载会明显增加内存。

2C2G 建议：

```text
不要启用 Reranker
或把 Reranker 拆到独立服务
```

4C8G 可以运行，但仍建议：

- 应用启动后预热一次；
- 控制并发；
- 观察 `free -h` 和 OOM 日志。

### 3. 2C2G 临时交换空间（不推荐用于生产）

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
free -h
```

Swap 只能降低 OOM 概率，不能把 2C2G 变成 8G 的性能。

---

## 十二、验证清单

```bash
# MySQL
mysqladmin -h127.0.0.1 -uzzx_agent -p ping

# Redis
redis-cli ping

# 后端
curl http://127.0.0.1:18317/api/health

# MCP
curl http://127.0.0.1:19317/mcp

# 前端
curl -I http://<ECS公网IP>/

# 服务状态
systemctl status zzx-backend zzx-mcp nginx mysql redis-server

# 资源
free -h
df -h
top
```

登录前端后重点验证：

1. 注册/登录；
2. 三引擎对话；
3. RAG 文档列表；
4. 上传 Markdown/PDF/DOCX/XLSX；
5. 后台索引任务状态；
6. RAG 检索结果。

---

## 十三、最终建议

如果这台服务器是图中 **2C2G** 配置：

```text
不建议部署全部服务。
```

推荐至少：

```text
4 vCPU / 8 GiB / 60GB ESSD
```

或者采用拆分部署：

```text
2C2G：前端 Nginx + MCP
4C8G：后端 + Chroma + Embedding + Reranker
独立 RDS：MySQL
独立 Redis
```

如果一定要在 2C2G 上体验：

```text
关闭 Reranker
使用外部 MySQL/Redis
只保留 Markdown 和轻量文档
加 4G Swap
```

这只是演示方案，不适合作为正式环境。

---

## 十四、2C2G 不启用 RAG 的部署方案

如果线上只保留 Agent 对话、会话、工具、MCP、Telemetry，不使用 RAG，2C2G 明显更可行，但当前代码不能只靠一个环境变量完成，需要做一层 RAG 开关。

### 1. 保留的功能

```text
前端
后端认证 / 会话 / 对话
Chain / ReAct / ToolCalling / Code
get_time / calc / 天气 MCP
Skills
Telemetry
MySQL
Redis
MCP Server
```

### 2. 不加载的东西

```text
Chroma
BGE Embedding
BGE Reranker
PyTorch / SentenceTransformers
RAG 文档解析和索引任务
rag_search 工具
RAG 管理页面
```

### 3. 内存估算

| 服务 | 内存 |
|---|---:|
| OS | 250–350MB |
| MySQL 8 | 400–600MB |
| Redis | 60–100MB |
| Gunicorn/Flask | 250–400MB |
| MCP Server | 80–150MB |
| Nginx | 20–40MB |
| 合计 | **约 1.1–1.6GB** |

2C2G 可以运行，建议：

```text
1 worker + 4 threads
2–4GB Swap
MySQL buffer pool 256M
Redis maxmemory 128MB
低并发/个人使用
```

### 4. 当前代码需要改的地方

不能只删除 RAG 环境变量，因为下面这些位置仍然引用了 RAG：

```text
app/__init__.py            注册 rag_admin blueprint
app/llm/tool_registry.py   无条件 import rag_search
app/agent_core/managed_agents.py  research/love 使用 rag_search
agent_core/prompts/*.md    提示词要求调用 rag_search
frontend Home.vue          显示 RAG 管理入口
```

建议增加：

```dotenv
RAG_ENABLED=0
```

并按以下方式改造：

1. `RAG_ENABLED=0` 时不注册 RAG blueprint；
2. `tool_registry` 条件导入 `rag_search`；
3. ManagedAgent 的 `research_agent` / `love_advisor` 在 RAG 关闭时去掉 RAG 工具；
4. 系统提示词不再要求调用 `rag_search`；
5. 前端隐藏 RAG 管理入口和路由；
6. 从生产依赖中移除 `chromadb`、`sentence-transformers`、`langchain-huggingface`、`rank-bm25`、解析库；
7. 启动时不再执行 RAG catalogue 同步。

### 5. 结论

```text
2C2G + 不用 RAG + 保留 MySQL/Redis/MCP/Agent
→ 可以部署，但需要先做 RAG 开关和依赖拆分
```

推荐仍至少使用 **2C4G + Swap**；2C2G 仅适合个人演示、低并发。

如果只是“代码里保留 RAG，但线上不主动用”，风险是 Agent 仍可能调用 `rag_search`，从而加载 Embedding/Reranker。必须显式禁用工具和路由，而不能依赖“用户不点”。
