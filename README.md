# RAG 知识库平台

一个团队内部使用的检索增强问答（RAG）平台：上传文档 → 解析 → 切片 → 向量化 → 写入 pgvector → 用自然语言提问并得到带引用的回答。

后端 FastAPI + SQLAlchemy(async) + pgvector，前端 Vue 3 + TypeScript + Element Plus，摄取任务由 arq worker 异步执行。

**当前状态：五个里程碑（M1–M5）已全部完成。**

| 里程碑 | 内容 | 状态 |
| --- | --- | --- |
| M1 | 骨架：登录、用户管理、知识库 CRUD | ✅ |
| M2 | 摄取：上传 → 解析 → 切片 → 嵌入 → pgvector，arq worker，文档状态机 | ✅ |
| M3 | 检索与问答：两阶段检索（向量召回 + 重排）、`<think>` 过滤、SSE 流式输出、引用来源 | ✅ |
| M4 | 前端完整化：拖拽上传与进度、批量操作、问答页、用户管理 | ✅ |
| M5 | 收尾：集成测试、错误中文化、部署文档 | ✅ |

---

## 效果展示

### 知识库列表

![知识库列表](docs/images/kb-list.png)

### 问答（流式回答）

![问答](docs/images/chat-answer.png)

### 引用来源

![引用来源](docs/images/chat-citations.png)

### 文档管理

![文档管理](docs/images/documents.png)

---

## 功能特性

**认证与权限**

- JWT 登录，令牌存在 `localStorage`
- 角色只有 `admin` / `user` 两种
- 知识库与文档对所有登录用户**共享可读**，仅管理员可创建 / 修改 / 删除
- 登录失败时"用户名不存在"与"密码错误"返回同样的提示，且先校验密码再校验账号状态，避免账号枚举

**文档摄取**

- 支持 PDF / DOCX / Markdown / TXT，以及 URL 抓取
  （`.doc` 旧格式在上传白名单里，但解析时会明确报错提示"另存为 .docx 后重新上传"）
- 文档状态机：`pending → parsing → chunking → embedding → ready`，失败则落到 `failed`
- 进度按**阶段**推进（15 解析 / 40 切片 / 45→95 嵌入 / 100 就绪），失败时保留已到达的进度，便于定位卡在哪一步
- 原始文件存本地文件系统（`ObjectStore` 协议抽象，可替换为对象存储）

**检索与问答**

- 两阶段检索：向量召回（top 30）→ 阿里云百炼重排（取 top 5）
- 相似度与重排相关度方向相反，转换只发生在 `app/services/retrieval.py` 一处
- 剥离模型输出中的 `<think>` 思考段
- SSE 流式输出，前端可中断；回答附带引用来源
- 重排返回的 `index` 视为不可信输入，做越界校验后再使用

**前端**

- 5 个页面：问答（默认）、知识库、文档管理、用户管理、登录
- 拖拽上传，实时进度条，批量上传 / 重解析 / 删除（前端循环调用单条接口，逐条收集错误）
- SSE 增量解析（网络分片不等于帧边界，用缓冲解析器而非 `split('\n\n')`）
- 会话在路由跳转后保留，可随时回到问答页继续

---

## 技术栈

**后端**：Python 3.12+ · FastAPI · SQLAlchemy 2.0 (async) · asyncpg · Alembic · arq · pgvector · loguru · PyJWT · pwdlib

**前端**：Vue 3 · TypeScript · Vite · Element Plus · Pinia · vue-router · axios · vitest

**外部服务**

| 用途 | 服务 | 说明 |
| --- | --- | --- |
| 数据库 | PostgreSQL 17 + pgvector | 业务表 + 向量列 |
| 队列 | Redis 7 | arq worker 的任务队列 |
| 对话模型 | MiniMax | `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` |
| 嵌入模型 | 阿里云百炼 | `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` |
| 重排模型 | 阿里云百炼 | DashScope 原生接口（非 OpenAI 兼容），与嵌入共用一把 key |

> 没有对象存储中间件：原始文件落在本地文件系统后面（`app/storage/objects.py`）。MinIO 已于 2026-10-02 移除，因为部署环境拉不到镜像。
>
> 没有 `qa_logs` 表：问答只写结构化日志（设计文档 §5），这是有意为之，不是遗漏。

---

## 目录结构

```
rag-project/
├── backend/
│   ├── app/
│   │   ├── config.py          # 唯一读取环境变量的地方（settings 单例）
│   │   ├── db.py              # async engine / SessionFactory / get_session
│   │   ├── models/            # User / KnowledgeBase / Document / Chunk
│   │   ├── schemas/           # pydantic 请求响应模型
│   │   ├── deps.py            # 鉴权接缝：CurrentUser / AdminUser
│   │   ├── security.py        # pwdlib 哈希、PyJWT 编解码
│   │   ├── seed.py            # 启动时确保管理员账号存在（幂等）
│   │   ├── providers.py       # 外部资源装配（embedder / vector store / chat client / queue）
│   │   ├── errors.py          # 校验错误 → 中文自然语言
│   │   ├── logging_setup.py   # loguru 结构化日志
│   │   ├── parsers/           # pdf / docx / text / url 解析器
│   │   ├── storage/           # ObjectStore 协议与本地实现
│   │   ├── services/          # 摄取链路 + 问答链路（全部可脱离 HTTP/Redis 测试）
│   │   ├── routers/           # auth / users / knowledge_bases / documents / chat
│   │   ├── worker.py          # arq WorkerSettings
│   │   └── main.py            # FastAPI 装配与 lifespan
│   ├── alembic/               # 手写迁移
│   └── tests/
├── frontend/
│   ├── src/
│   │   ├── api/               # axios 封装与各资源客户端
│   │   ├── stores/            # auth / chat（Pinia）
│   │   ├── views/             # 5 个页面 + 组件测试
│   │   ├── utils/             # SSE 解析器、文档状态映射
│   │   └── router/
│   └── vite.config.ts
├── docs/
│   ├── images/               # README 效果展示截图
│   ├── 部署说明.md             # 新机器从零到能用，含 nginx SSE 配置与故障排查表
│   ├── M1-验收与中间件清单.md   # 中间件清单与各项验证状态
│   └── superpowers/           # 设计文档与各里程碑实施计划
├── docker-compose.yml        # 仅 postgres + redis
├── .env.example              # 配置模板（真实 .env 不进版本库）
└── CLAUDE.md                 # 给 Claude Code 的项目指南
```

---

## 快速开始

### 1. 前置要求

- Python 3.12+
- Node.js 20+
- Docker（用于起 Postgres / Redis）

### 2. 起中间件

```bash
docker compose up -d
```

只起两个服务：`postgres`（`pgvector/pgvector:pg17`）和 `redis`（`redis:7-alpine`）。

### 3. 配环境变量

```bash
cp .env.example .env
```

编辑 `.env`，**至少**填上这几个：

```bash
# 对话模型
LLM_BASE_URL=https://api.minimax.chat/v1
LLM_API_KEY=<你的 MiniMax key>
LLM_MODEL=MiniMax-M3

# 嵌入与重排
EMBEDDING_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_API_KEY=<你的百炼 key>
EMBEDDING_MODEL=qwen3.7-text-embedding
EMBEDDING_DIM=1024
EMBEDDING_BATCH_SIZE=20
RERANK_MODEL=qwen3.7-text-rerank
```

其余项（数据库、Redis、JWT、切片参数、检索阈值等）默认值可直接用于本地开发。完整清单见 [.env.example](.env.example)。

> ⚠️ `ADMIN_PASSWORD` 的默认值 `admin123456` 是公开的，上线前必须修改。
> ⚠️ `JWT_SECRET` 同样是默认值，生产环境必须替换。
> ⚠️ `POSTGRES_HOST` / `REDIS_HOST` 默认是 `localhost`，只有在"应用跑在宿主机、中间件在容器里"时正确；若把后端也容器化，要改成 compose 的服务名 `postgres` / `redis`。

### 4. 起后端

```bash
cd backend

# 首次：建虚拟环境并装依赖
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"        # Linux/macOS 用 .venv/bin/pip

# 建表（必须先做，否则 uvicorn 起不来）
.venv/Scripts/alembic upgrade head

# 起 API
.venv/Scripts/uvicorn app.main:app --reload  # http://localhost:8000
```

交互式 API 文档：http://localhost:8000/docs

另开一个终端，起摄取 worker：

```bash
cd backend
.venv/Scripts/arq app.worker.WorkerSettings
```

> 上传接口会先把文档收下、再投给 worker。**worker 不在运行，文档会一直停在 `pending`**。

### 5. 起前端

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

开发服务器把 `/api` 代理到 `http://localhost:8000`，无需额外配置跨域。

### 6. 登录

首次启动时后端会自动创建管理员账号（取 `.env` 的 `ADMIN_USERNAME` / `ADMIN_PASSWORD`）：

```
用户名：admin
密码：admin123456   # 以 .env 为准，上线前请修改
```

---

## 常用命令

### 后端

```bash
cd backend

.venv/Scripts/pytest -v                                   # 全部测试
.venv/Scripts/pytest tests/test_auth_api.py -v             # 单个文件
.venv/Scripts/pytest tests/test_auth_api.py::test_x -v     # 单个用例
.venv/Scripts/alembic upgrade head                         # 应用迁移
.venv/Scripts/alembic history                              # 加迁移前先看这里
```

**没有 Docker 时的快速冒烟检查**（约 11 秒；完整测试需要 Postgres + testcontainers，约 10 分钟）：

```bash
.venv/Scripts/pytest tests/test_security.py tests/test_health.py tests/test_config.py \
  tests/test_logging_setup.py tests/test_chunking.py tests/test_embedding.py \
  tests/test_parsers_docx.py tests/test_parsers_pdf.py tests/test_parsers_text.py \
  tests/test_parsers_url.py tests/test_rerank.py tests/test_retrieval.py \
  tests/test_think_filter.py tests/test_prompt.py tests/test_chat_client.py \
  tests/test_qa.py tests/test_storage_objects.py tests/test_sse_framing.py -q
```

大部分测试需要 Postgres：`tests/conftest.py` 会起一个 `pgvector/pgvector:pg17` 的 testcontainer，除非设置了 `TEST_DATABASE_URL`。指向外部测试库时，**库名必须含 `test`**，否则 conftest 会拒绝运行（每个用例都会 drop_all）。

### 前端

```bash
cd frontend

npm run dev                                     # 开发服务器
npm test                                        # vitest run
npx vitest run src/api/client.test.ts           # 单个文件
npx vitest run -t 'localStorage 里有 token'     # 按用例名跑
npm run build                                   # vue-tsc -b && vite build
```

> `npx vue-tsc --noEmit`（不带 `-p`）会检查 0 个文件并返回 0，是假通过。用 `npm run build` 或 `npx vue-tsc -p tsconfig.app.json --noEmit`。

---

## API 一览

所有路径以 `/api` 开头。

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/auth/login` | 公开 | 登录，返回 token |
| GET | `/api/auth/me` | 登录 | 当前用户信息 |
| GET | `/api/users` | 管理员 | 用户列表 |
| POST | `/api/users` | 管理员 | 新建用户 |
| PATCH | `/api/users/{id}` | 管理员 | 改角色 / 启用停用（不能停用自己、不能移除最后一个管理员） |
| GET | `/api/kbs` | 登录 | 知识库列表 |
| POST | `/api/kbs` | 管理员 | 新建知识库 |
| GET | `/api/kbs/{id}` | 登录 | 知识库详情 |
| PATCH | `/api/kbs/{id}` | 管理员 | 重命名 / 改描述 |
| DELETE | `/api/kbs/{id}` | 管理员 | 删除知识库 |
| GET | `/api/kbs/{id}/documents` | 登录 | 某知识库下的文档 |
| POST | `/api/kbs/{id}/documents` | 管理员 | 上传文档（multipart） |
| POST | `/api/kbs/{id}/documents/url` | 管理员 | 从 URL 抓取入库 |
| GET | `/api/documents/{id}` | 登录 | 文档详情与状态 |
| POST | `/api/documents/{id}/reingest` | 管理员 | 重新摄取 |
| DELETE | `/api/documents/{id}` | 管理员 | 删除文档 |
| POST | `/api/chat` | 登录 | 提问，SSE 流式返回 |
| GET | `/api/health` | 公开 | 健康检查 |

错误统一是 FastAPI 的 `{"detail": "..."}`，且 `detail` **必须是中文自然语言**——前端会把这些字符串原样展示给用户。422 校验错误也经 `app/errors.py` 的 `humanize_validation_errors()` 转成中文字符串，而不是 FastAPI 默认的数组。

---

## 配置说明

`.env` 中几组关键参数：

| 组 | 变量 | 说明 |
| --- | --- | --- |
| 数据库 | `POSTGRES_*` | 连接 Postgres |
| 队列 | `REDIS_*` | 连接 Redis |
| 鉴权 | `JWT_SECRET` / `JWT_EXPIRE_MINUTES` | JWT 签发与过期 |
| 管理员 | `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 启动时幂等创建的种子账号 |
| 模型 | `LLM_*` / `EMBEDDING_*` / `RERANK_MODEL` | 对话与嵌入分属两家厂商，没有统一的 `OPENAI_BASE_URL` |
| 嵌入 | `EMBEDDING_DIM` / `EMBEDDING_BATCH_SIZE` | 向量维度与批量大小；批量大小是厂商硬上限，超了直接 400，不会自动分批 |
| 存储 | `STORAGE_ROOT` | 原文件目录，默认相对路径 `./var/lib/rag/documents`；生产改绝对路径并保证运行用户可写 |
| 上传 | `MAX_UPLOAD_MB` / `ALLOWED_EXTENSIONS` | 上传大小与后缀白名单 |
| 切片 | `CHUNK_SIZE` / `CHUNK_OVERLAP` | 切片长度与重叠 |
| Worker | `WORKER_CONCURRENCY` / `TASK_MAX_RETRIES` / `STALE_TASK_MINUTES` | 摄取失败一律落库标记、不重投，所以重试次数是 1 |
| 检索 | `RETRIEVAL_TOP_K` / `RETRIEVAL_MIN_SCORE` / `RERANK_TOP_N` / `RERANK_MIN_SCORE` / `CONTEXT_MAX_TOKENS` | 两阶段检索的阈值 |
| 日志 | `LOG_LEVEL` / `LOG_INCLUDE_CONTENT` | 结构化日志级别；是否把问答正文写进日志 |

改向量维度必须同步改库里的向量列——那要写一条迁移，且迁移里做的事必须同步到 `tests/conftest.py` 的 `engine` fixture（测试不走迁移，只走 `create_all`）。

---

## 部署

完整步骤见 **[docs/部署说明.md](docs/部署说明.md)**：机器要求、PostgreSQL + pgvector 与 Redis 的准备、nginx 的 SSE 配置（`proxy_buffering off` 等）、部署后自检清单、以及一张常见故障排查表。

要点：

- 后端 API 与 arq worker 是**两个独立进程**，都要起
- 前端 `npm run build` 产出 `dist/`，交给 nginx 或任意静态服务器
- nginx 反代必须关闭响应缓冲，否则 SSE 会被攒着一次性吐出来

---

## 开发约定

写代码前先读 [CLAUDE.md](CLAUDE.md)，里面记了几条容易踩的约定：

- **分层的单向依赖**：`config` → `db` → `models` → `schemas` → `deps` → `routers`
- `app/config.py` 是**唯一**读环境变量的地方，别处一律用 `settings` 单例
- 数据库访问全异步，不要引入同步 `Session`
- `app/providers.py` 里的工厂**不能加缓存**——测试靠 `dependency_overrides` 按依赖对象标识替换，加了缓存会让测试悄悄打到真实实现
- 角色字面量一律用 `UserRole.X.value`，不写裸字符串
- `passlib` / `python-jose` 已禁用，用 `pwdlib` / `PyJWT`
- 迁移全部**手写**；加之前先跑 `alembic history` 确认 revision 编号没重复
- 改了模型要跑 `tests/test_migrations.py`，它用 `compare_metadata` 检查漂移

---

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/部署说明.md](docs/部署说明.md) | 新机器从零到能用，含 nginx SSE 配置与故障排查 |
| [docs/M1-验收与中间件清单.md](docs/M1-验收与中间件清单.md) | 需要哪些中间件、怎么跑、以及各项验收状态 |
| [docs/superpowers/specs/2026-10-01-rag-platform-design.md](docs/superpowers/specs/2026-10-01-rag-platform-design.md) | 设计文档（技术选型、数据模型、权限、五个里程碑） |
| [docs/superpowers/plans/](docs/superpowers/plans/) | M1–M5 的实施计划 |
| [CLAUDE.md](CLAUDE.md) | 给 Claude Code 的项目指南 |
| `.superpowers/sdd/progress.md` | 工作台账：任务历史、已推迟的验证、遗留问题（不进版本库） |

---

## License

内部项目，未指定许可证。
