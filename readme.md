# Demo2 - AI 内容运营工作台

Demo2 是一个本地运行的 AI 内容运营工作台，用于生成技术文章、人工审稿、生成配图文案和保存图片资产。项目采用 FastAPI + LangGraph + PostgreSQL 作为后端工作流引擎，React + Vite + TypeScript + Tailwind 作为前端工作台。

## 功能特性

- 内容工作流：输入内容方向，生成候选选题，选择选题后生成文章草稿。
- Human-in-the-loop：支持选题阶段人工选择，审稿阶段人工保存、通过或驳回重写。
- LLM 接入：文字生成支持火山引擎 Ark OpenAI-compatible API，也支持 mock 回退。
- 图片生成：支持火山引擎多模态生图，并将远程图片下载到本地保存。
- 本地资产：文章 Markdown、配图文案 JSON、图片和 manifest 保存在 `backend/storage`。
- PostgreSQL 持久化：使用 LangGraph PostgreSQL checkpointer 保存 graph 状态。
- 历史记录：可查看历史 thread，切换 thread 并继续运行。
- 账号体系：支持注册、登录、退出、修改密码。
- 安全控制：HttpOnly Cookie 登录态、3 次登录失败冷却 60 秒、用户级 thread 和 storage 隔离。

## 技术栈

后端：

- Python 3.10+
- FastAPI
- LangGraph 1.x
- PostgreSQL
- SQLAlchemy Async
- Pydantic Settings
- LangChain / LangChain OpenAI-compatible client

前端：

- React 18
- Vite
- TypeScript
- Tailwind CSS
- lucide-react
- react-markdown

## 项目结构

```text
.
├── backend/
│   ├── app/
│   │   ├── api/v1/
│   │   │   ├── auth.py
│   │   │   └── workflow.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── db.py
│   │   │   ├── models.py
│   │   │   ├── ownership.py
│   │   │   └── security.py
│   │   ├── graph/
│   │   │   ├── nodes/content.py
│   │   │   ├── state.py
│   │   │   ├── utils.py
│   │   │   └── workflow.py
│   │   ├── services/
│   │   └── main.py
│   ├── scripts/
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   ├── package.json
│   └── vite.config.ts
└── readme.md
```

## 环境准备

### 1. PostgreSQL

本项目默认连接本地 PostgreSQL：

```text
postgresql+asyncpg://postgres:password@localhost:5432/aicontent
```

请先创建数据库：

```sql
CREATE DATABASE aicontent;
```

后端启动时会自动创建业务表和 LangGraph checkpoint 表，不需要手动执行迁移。

### 2. 后端配置

复制配置模板：

```powershell
Copy-Item backend\.env.example backend\.env
```

按需修改 `backend/.env`：

```env
VOLCENGINE_API_KEY=你的火山引擎 API Key
DATABASE_URL=postgresql+asyncpg://postgres:password@localhost:5432/aicontent
AUTH_SECRET_KEY=请替换为随机长密钥
```

如果没有配置火山 API Key，可以将服务切换到 mock：

```env
TEXT_LLM_PROVIDER=mock
IMAGE_PROVIDER=mock
```

注意：真实 `.env` 已被 `.gitignore` 忽略，不应提交到仓库。

## 启动项目

### Docker Compose 部署

推荐在 Mac 上使用 Docker Desktop 部署。先安装 Docker Desktop，然后在 Mac 终端执行：

```bash
git clone https://github.com/123fzh13/Demo2.git
cd Demo2
cp .env.docker.example .env
```

编辑根目录 `.env`，至少建议修改：

```env
POSTGRES_PASSWORD=换成你的数据库密码
AUTH_SECRET_KEY=换成随机长密钥
VOLCENGINE_API_KEY=你的火山引擎 API Key
```

如果只想先跑通流程，不调用真实火山接口，可以改成：

```env
TEXT_LLM_PROVIDER=mock
IMAGE_PROVIDER=mock
MOCK_MODE=false
```

启动：

```bash
docker compose up -d --build
```

访问：

```text
http://localhost:5173
```

后端健康检查：

```text
http://localhost:5173/health
```

查看日志：

```bash
docker compose logs -f backend
docker compose logs -f frontend
docker compose logs -f db
```

停止服务：

```bash
docker compose down
```

停止并删除数据库和本地生成资产卷：

```bash
docker compose down -v
```

Docker Compose 会创建两个持久化卷：

- `postgres_data`：PostgreSQL 数据
- `backend_storage`：生成的文章、配图文案和图片

### 后端

使用你的 Python/Conda 环境安装依赖：

```powershell
cd backend
pip install -r requirements.txt
python app/main.py
```

默认后端地址：

```text
http://127.0.0.1:8001
```

接口文档：

```text
http://127.0.0.1:8001/docs
```

### 前端

```powershell
cd frontend
npm install
npm run dev
```

默认前端地址：

```text
http://127.0.0.1:5173
```

Vite 已配置代理：

- `/api` -> `http://127.0.0.1:8001`
- `/health` -> `http://127.0.0.1:8001`
- `/storage` -> `http://127.0.0.1:8001`

## 使用流程

1. 打开前端页面。
2. 注册或登录账号。
3. 输入内容方向并生成候选选题。
4. 选择一个选题，等待文章草稿生成。
5. 在编辑区修改文章并保存。
6. 通过审稿或填写反馈后驳回重写。
7. 审稿通过后自动生成配图文案和图片。
8. 在历史记录中切换 thread，查看或继续之前的流程。

## 主要 API

认证接口：

- `POST /api/v1/auth/register`
- `POST /api/v1/auth/login`
- `POST /api/v1/auth/logout`
- `GET /api/v1/auth/me`
- `POST /api/v1/auth/change-password`

工作流接口：

- `POST /api/v1/workflow/start`
- `GET /api/v1/workflow/threads`
- `GET /api/v1/workflow/state/{thread_id}`
- `POST /api/v1/workflow/resume/{thread_id}`
- `POST /api/v1/workflow/persist/{thread_id}`

本地资产接口：

- `GET /storage/threads/{thread_id}/...`

`/storage` 路由需要登录，并且只允许 thread 所属用户访问。

## 数据与安全

- `backend/.env` 存放本地密钥和数据库连接，不会提交。
- `backend/storage` 存放生成文章和图片，不会提交。
- `backend/.local_pgdata` 是本地 PostgreSQL 数据目录，不会提交。
- Cookie 使用 HttpOnly，前端无法通过 JavaScript 读取登录 token。
- 修改密码后当前 Cookie 会失效，需要重新登录。
- 连续 3 次登录失败后账号冷却 60 秒。

## 构建检查

后端：

```powershell
python -m compileall -q backend/app
```

前端：

```powershell
cd frontend
npm run build
```

## 常见问题

### 访问 `/api/v1/workflow/*` 返回 401

需要先在前端登录，或者先调用 `/api/v1/auth/login` 获取 Cookie。

### 图片无法显示

确认当前登录用户拥有对应的 `thread_id`，并检查 `backend/storage/threads/{thread_id}` 下是否已经保存图片。

### 火山 API 不可用

检查 `VOLCENGINE_API_KEY`、模型名和网络连接。也可以临时切换到 mock provider 先跑通流程。

## 仓库

GitHub:

```text
https://github.com/123fzh13/Demo2
```
