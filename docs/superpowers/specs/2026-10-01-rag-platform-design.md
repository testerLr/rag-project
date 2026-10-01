# RAG 知识库平台 — 设计文档

- **日期**:2026-10-01
- **状态**:待评审
- **定位**:团队内部工具

---

## 1. 背景与目标

给团队内部提供一个知识库问答平台:管理员上传文档(或登记网页),系统自动解析、切片、向量化入库;登录用户选定知识库后提问,系统基于检索到的内容生成回答,并给出引用来源。全流程接入 Langfuse 做可观测性。

**成功的定义**:一个不懂技术的同事,能把 PDF 拖进去,等几分钟,然后用自然语言问出文档里的内容,并看到答案出自哪一页。

---

## 2. 范围

### 2.1 一期做什么

| 能力 | 说明 |
|---|---|
| 认证 | 用户名密码登录,JWT,两级角色(admin / user) |
| 知识库管理 | admin 可创建、改名、删除知识库;所有登录用户可见可提问 |
| 文档摄取 | 上传 PDF / Word / Markdown / txt;登记网页 URL 抓正文 |
| 摄取流水线 | 异步解析 → 切片 → 嵌入 → 写入 pgvector,前端可见进度和失败原因 |
| 问答 | 单轮问答,SSE 流式输出,带引用来源(文档名 + 页码 + 原文片段) |
| 可观测 | 每次问答、每次摄取在 Langfuse 里可追溯,含检索命中、耗时、token 用量 |

### 2.2 一期明确不做

这些不是"以后再说",是**一期代码里不应该出现**的东西。写进来会让一期做不完。

- 混合检索(BM25 / sparse 向量)——一期只做纯向量召回
- 重排序模型(reranker)
- 扫描件 OCR——检测到无文字层直接报错
- Excel / CSV 表格解析
- 多轮对话、会话历史
- 知识库级别的权限隔离(所有知识库对登录用户共享)
- 多租户、调用配额、计费
- 文档在线预览
- URL 内容变更的定时同步
- 问答历史页面(记录全部在 Langfuse UI 查看)

---

## 3. 技术选型

| 层 | 选型 | 理由 |
|---|---|---|
| 后端 | FastAPI + SQLAlchemy 2.0 (async) + Pydantic v2 | async 原生,SSE 支持好,自动 OpenAPI 文档 |
| 前端 | Vue3 + Vite + Element Plus + Pinia | 团队前端栈;Element Plus 的表格/上传/对话框组件齐全 |
| RAG 编排 | LangChain | 团队选型;`langchain-postgres` 直接对接 pgvector |
| 向量库 | pgvector(PostgreSQL 扩展) | 企业生产占比最高;应用数据本就在 PG,权限过滤是 SQL JOIN;少一个要运维的组件 |
| 元数据库 | PostgreSQL 17 + pgvector | 同上,一个实例两个 database:`rag` / `langfuse` |
| 模型 | 国内厂商 OpenAI 兼容 API | 接入快、成本低、中文效果好 |
| 异步任务 | arq(基于 asyncio + Redis) | 与 FastAPI 同栈,比 Celery 轻;解析和嵌入是慢操作必须异步 |
| 可观测 | Langfuse(自部署) | 需求指定 |
| 部署 | Docker Compose | 需求指定 |

**关于编排层选择 LangChain 的已知代价**:抽象层厚,报错常指向框架内部;升级需谨慎。缓解方式是把 LangChain 的使用**限制在三个点**:`RecursiveCharacterTextSplitter`(切片)、`PGVector`(向量存取)、`OpenAIEmbeddings` / `ChatOpenAI`(模型调用)。解析、任务编排、prompt 构造、SSE 输出全部手写。这样框架出问题时,可替换面很小。

---

## 4. 整体架构

### 4.1 部署拓扑

```
浏览器 (Vue3 / Element Plus)
   │  HTTPS
   ▼
nginx  ── 静态资源 ──▶ Vue 构建产物
   │  /api/* 反代
   ▼
FastAPI (backend)
   ├── 同步路径:登录、知识库/文档 CRUD、问答(SSE 流式)
   ├── 投递任务 ──▶ Redis ──▶ worker (arq)
   │                              └── 解析 → 切片 → 嵌入 → 写 pgvector
   ├── psycopg ──▶ PostgreSQL (rag 库:应用数据 + 向量)
   ├── S3 客户端 ──▶ MinIO (原始文档存档)
   └── Langfuse SDK ──▶ langfuse-web ──▶ ClickHouse (trace 存储)
```

### 4.2 docker-compose 服务清单

| # | 服务 | 归属 | 说明 |
|---|---|---|---|
| 1 | `postgres` | 共用 | 镜像 `pgvector/pgvector:pg17`,建两个 database:`rag`、`langfuse` |
| 2 | `redis` | 我们 | arq 任务队列,**独立实例** |
| 3 | `backend` | 我们 | FastAPI,处理 API 和 SSE |
| 4 | `worker` | 我们 | arq worker,跑解析和嵌入 |
| 5 | `frontend` | 我们 | nginx 托管 Vue 产物 + 反代 `/api` |
| 6 | `clickhouse` | Langfuse | trace 存储,Langfuse v3 硬依赖 |
| 7 | `langfuse-redis` | Langfuse | Langfuse 自有缓存/队列 |
| 8 | `minio` | Langfuse + 我们 | S3 兼容存储;除 Langfuse 外,额外建 bucket `rag-documents` 存原始文档 |
| 9 | `langfuse-web` | Langfuse | Langfuse UI 和 ingestion API |
| 10 | `langfuse-worker` | Langfuse | Langfuse 异步处理 |

**Postgres 共用、Redis 不共用。** 两个 database 在同一 PG 实例互不干扰,省一个容器;但 Redis 必须分开——Langfuse 把它当缓存,可能触发淘汰策略,而任务队列被淘汰就是**丢任务**。

**开发期不必起 Langfuse 全套。** 后端通过环境变量指向 Langfuse Cloud(SDK 代码完全一致),日常开发只起 1–5 号服务。需要验收完整链路时再起全套。

### 4.3 原始文档必须存档

上传的原始文件存进 MinIO `rag-documents` bucket,key 为 `{kb_id}/{document_id}/{filename}`。

**这不是可选项。** 换切片策略、换嵌入模型、解析逻辑修 bug 之后,都要能拿原文件重跑。没有存档就只能让用户重新上传一遍。

---

## 5. 数据模型

database `rag`。所有表带 `created_at` / `updated_at`。

### `users`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | |
| username | varchar unique | 登录名 |
| password_hash | varchar | bcrypt |
| role | varchar | `admin` / `user` |
| is_active | bool | 停用后拒绝登录 |

### `knowledge_bases`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | |
| name | varchar unique | |
| description | text | |
| embedding_model | varchar | **建库时**使用的嵌入模型名 |
| embedding_dim | int | 向量维度 |
| created_by | uuid FK users | |

`embedding_model` / `embedding_dim` 必须落库:检索时必须用**建库时同一个模型和维度**,否则向量空间不匹配,检索结果全是噪声。换模型 = 建新库 + 重新嵌入。

### `documents`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | |
| kb_id | uuid FK knowledge_bases (CASCADE) | |
| name | varchar | 展示名 |
| source_type | varchar | `file` / `url` |
| source_uri | text | MinIO key 或原始 URL |
| mime_type | varchar | |
| size_bytes | bigint | |
| content_hash | varchar | sha256,**用于同库内去重** |
| status | varchar | 见 6.6 状态机 |
| error_message | text | 失败原因,前端直接展示 |
| chunk_count | int | |
| token_count | int | |
| uploaded_by | uuid FK users | |

`unique(kb_id, content_hash)`:同一知识库里重复上传同一文件直接拒绝。

### `chunks`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | |
| document_id | uuid FK documents (CASCADE) | |
| kb_id | uuid FK knowledge_bases | 冗余字段,列表查询省一次 JOIN |
| chunk_index | int | 文档内序号 |
| content | text | 切片正文 |
| token_count | int | |
| page_no | int nullable | PDF 页码,用于引用 |
| heading_path | text nullable | 标题路径,如 `3.2 配置说明` |
| metadata | jsonb | 预留 |

`unique(document_id, chunk_index)`。

### `langchain_pg_collection` / `langchain_pg_embedding`

由 `langchain-postgres` 的 `PGVector` 自动创建,不手写迁移。

**一个知识库 = 一个 collection**,命名 `kb_{kb_id}`。理由:删除知识库时直接 drop collection,级联删干净;检索不需额外过滤条件,索引效率更高。一期不支持跨知识库检索。

检索时需要的引用信息(document_id、chunk_id、page_no、heading_path、文档名)**冗余写进向量的 cmetadata**,让一次检索就能拿到全部渲染引用所需的数据,不再回查 `chunks` 表。`chunks` 表是管理操作(列表、删除、统计)的事实源。

### 关于不建 `qa_logs` 表

问答记录不落 PG,全部交给 Langfuse。Langfuse 有完整 UI,能搜索、能看耗时、能看每次检索命中了哪些切片,且天然带 trace 关联。在 PG 里再存一份是重复。

若后续需要"我的提问历史"或使用量统计,再补这张表,历史数据可从 Langfuse API 回填。

---

## 6. 文档摄取流水线

### 6.1 上传

1. `POST /api/kbs/{id}/documents`,multipart
2. 校验:扩展名白名单(`.pdf .docx .doc .md .txt .markdown`);单文件 ≤ 50MB(可配)
3. 计算 sha256;同库内已存在则返回 409
4. 原始文件写入 MinIO
5. 落 `documents` 行,`status=pending`
6. 投递 arq 任务 `ingest_document(document_id)`,立即返回 `document_id`

前端拿到 id 后**轮询** `GET /api/documents/{id}` 看状态。一期用轮询不用 SSE——文档处理要几分钟,轮询每 2 秒一次完全够用,且断线自愈。

URL 抓取走 `POST /api/kbs/{id}/documents/url`,body `{url, name?}`。用 `trafilatura` 提取正文(它对正文/导航/广告的区分比 `BeautifulSoup` 裸解析好得多)。抓取失败(超时、403、正文为空)直接标 failed 并把原因写进 `error_message`。

### 6.2 解析

| 格式 | 方案 |
|---|---|
| PDF | **Docling**。能处理多栏排版和大部分表格,输出带页码的结构化内容 |
| DOCX | `python-docx`,按段落提取,标题样式转成标题层级 |
| Markdown / txt | 直接读;Markdown 先解析标题层级 |

统一输出:**有序的 block 列表**,每个 block 是 `{text, page_no, heading_path}`。这是解析层和切片层之间的契约——只要遵守它,增加新格式不用改下游。

**扫描件检测**:PDF 提取出的文字总量低于阈值(如平均每页 < 20 字符)时,判定为无文字层,任务以失败结束,`error_message` 写"该 PDF 无文字层(疑似扫描件),暂不支持"。不要静默产出空知识库,那比报错更糟。

### 6.3 切片

用 LangChain `RecursiveCharacterTextSplitter`:

- `chunk_size = 800`,`chunk_overlap = 120`(按字符计,中文 1 字 ≈ 1 token,800 字约对应主流模型 800–1000 token)
- `separators = ["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""]`——**中文标点必须显式加进去**,LangChain 默认分隔符不含中文标点,会让中文文本被硬切在句子中间

**标题感知切片**:先在标题边界处切分 section,每个 section 内部再按长度切 chunk,并把当前标题路径写入 chunk 的 `heading_path`。这样引用能显示"来自《部署手册》第 3.2 节",而不是干巴巴一个文件名。

### 6.4 嵌入

- 批量调用厂商 embedding API,**批大小按厂商上限配置**(多数在 10–64 之间),默认 10,可配
- 失败重试:指数退避,最多 3 次
- 并发限流:避免触发厂商 QPS 限制,worker 并发度可配

### 6.5 入向量库

按批写入 `PGVector` 的 collection `kb_{kb_id}`,cmetadata 携带 `document_id / chunk_id / page_no / heading_path / document_name`。

同时写 `chunks` 表和更新 `documents` 的 `chunk_count` / `token_count`。

**幂等性**:重新摄取同一文档时,先按 `document_id` 删除该文档在 collection 里的全部向量,再写入。否则重跑会产生重复切片。

### 6.6 状态机

```
pending ──▶ parsing ──▶ chunking ──▶ embedding ──▶ ready
                │            │            │
                └────────────┴────────────┴──▶ failed
```

每次状态变更写 `updated_at`。`failed` 时 `error_message` 必须是人话,前端原样展示给用户——"解析失败:unsupported codec" 这种对用户毫无意义,要转成"该文件可能是加密 PDF,无法解析"。

---

## 7. 问答链路

### 7.1 检索

```
question → embed(question) → PGVector.similarity_search_with_score(
    kb_{kb_id}, k=8
) → 过滤 score < 阈值
```

**关于 score 的语义(实现时最容易错的地方)**:`PGVector` 用 `DistanceStrategy.COSINE` 时,`similarity_search_with_score` 返回的是**余弦距离** `1 - cos_sim`,不是相似度——**值越小越相关**。所以判断逻辑必须是 `保留 score <= (1 - 0.35)`,即 `保留 score <= 0.65`。代码里统一转成相似度再比较,避免两套语义混在一处:

```python
sim = 1.0 - distance          # 立刻转成相似度
if sim < settings.retrieval_min_score:  # 0.35
    continue
```

- `top_k = 8`(先取 8 个候选)
- `RETRIEVAL_MIN_SCORE = 0.35`(相似度),低于阈值的全部丢弃
- **全部低于阈值时:不调用 LLM**,直接返回固定话术"知识库中没有找到与这个问题相关的内容"。这一步既省钱又杜绝了模型在没有依据时编造答案——这是 RAG 系统最常见的失败模式

按 `kb_id` 确定 collection 名,并用建库时记录的 `embedding_model` 做查询嵌入,**不允许在问答时换模型**。

### 7.2 拼 prompt

```
你是知识库问答助手。请严格依据下面提供的资料回答问题。

规则:
1. 只使用资料中的信息,不要引入资料之外的任何知识
2. 资料不足以回答时,明确说"资料中没有相关信息",不要猜测
3. 引用资料时用 [1] [2] 标注编号
4. 用简洁的中文回答

资料:
[1] (来源:部署手册 / 第3.2节 / 第12页)
{chunk_1_content}

[2] (来源:...)
{chunk_2_content}

问题:{question}
```

上下文总长度设上限(如 6000 token),超出时按相似度从低到高截断后面的切片。

### 7.3 SSE 流式输出

`POST /api/chat`,body `{kb_id, question}`,响应 `text/event-stream`。事件顺序:

| 事件 | 时机 | 内容 |
|---|---|---|
| `sources` | **检索完成后、生成开始前** | 命中的切片列表(id、文档名、页码、标题路径、原文片段、相似度) |
| `token` | 生成过程中 | 文本增量 |
| `done` | 生成结束 | `trace_id`、耗时、token 用量 |
| `error` | 任意阶段出错 | 错误码 + 人话描述 |

**先把 `sources` 推给前端再开始生成**,这样引用卡片能和文字几乎同时出现,用户不用等生成完才看到依据。无命中的情况也走同一套事件:发 `sources`(空数组)+ 一个 `token`(固定话术)+ `done`。

**流式中断处理**:客户端断开时,服务端必须能感知并停止 LLM 调用,否则会一直烧 token。生成中途出错时发 `error` 事件,前端保留已收到的文本并展示错误提示。

### 7.4 引用来源的前端呈现

答案下方列出引用卡片:文档名 · 第 N 页 · 标题路径,可展开看命中的原文片段。卡片上的 `[1]` 编号与 answer 正文里的标注对应,点击滚动到对应卡片。

---

## 8. Langfuse 埋点

环境变量:`LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST`。切换 Cloud 与自部署只改 `LANGFUSE_HOST`。

### 问答 trace

```
trace: "chat"  metadata: {user_id, kb_id, question}
├── span "retrieve"   input: question   output: 命中切片的 id 和相似度     (含耗时)
└── generation "answer"  model, input: prompt, output: answer, token 用量
```

trace 的 `id` 通过 `done` 事件返回给前端。前端在答案旁显示一个"在 Langfuse 查看"链接,直接跳到这条 trace——**这是排查"为什么答错了"最快的路径**,能看到模型实际收到了什么上下文。

### 摄取 trace

每个文档一条 trace,span 依次为 `fetch` / `parse` / `split` / `embed` / `index`,metadata 带 `document_id / kb_id / 文件大小 / chunk 数`。这样能一眼看出慢在哪一步——实践中瓶颈几乎总是 `embed`。

### 两个注意点

- **Langfuse SDK 的上报不能阻塞主流程**。用后台队列异步发送,发送失败只记日志、绝不影响问答响应。
- **prompt 里可能含敏感信息**。一期默认上报完整内容(便于排查);若知识库含敏感数据,通过环境变量关闭 generation 的 input/output 上报,只保留元数据。这个开关要在配置里预留。

---

## 9. API 设计

统一前缀 `/api`,JWT 放 `Authorization: Bearer`。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/auth/login` | 公开 | 返回 access_token |
| GET | `/auth/me` | 登录 | 当前用户 |
| GET | `/users` | admin | 用户列表 |
| POST | `/users` | admin | 建用户 |
| PATCH | `/users/{id}` | admin | 改角色/密码/停用 |
| GET | `/kbs` | 登录 | 知识库列表(带文档数) |
| POST | `/kbs` | admin | 建知识库 |
| PATCH | `/kbs/{id}` | admin | 改名/描述 |
| DELETE | `/kbs/{id}` | admin | 删库(连带文档、切片、collection) |
| GET | `/kbs/{id}/documents` | 登录 | 文档列表及状态 |
| POST | `/kbs/{id}/documents` | admin | 上传文件 |
| POST | `/kbs/{id}/documents/url` | admin | 登记 URL |
| GET | `/documents/{id}` | 登录 | 单文档状态(前端轮询) |
| POST | `/documents/{id}/reingest` | admin | 重新摄取(用已存档的原始文件) |
| DELETE | `/documents/{id}` | admin | 删文档(连带切片和向量) |
| POST | `/chat` | 登录 | SSE 流式问答 |

---

## 10. 前端页面

| 页面 | 权限 | 内容 |
|---|---|---|
| 登录页 | 公开 | 用户名密码 |
| 问答页 | 登录 | **主页面**。左侧知识库选择器,中间问答区(问题、流式答案、引用卡片),顶部一个下拉展示本次检索命中的切片数和耗时 |
| 知识库管理 | admin | 列表 + 新建/改名/删除 |
| 文档管理 | admin | 选中知识库后展示文档列表:名称、大小、状态、切片数、失败原因、重新摄取/删除;顶部拖拽上传区和一个"添加网页链接"按钮 |
| 用户管理 | admin | 列表 + 新建/改角色/停用 |

**文档列表的状态展示是这一期前排的体验重点。** 用户上传后要能立刻看到"解析中 → 切片中 → 嵌入中(45%)→ 完成",失败时看到能看懂的原因和"重试"按钮。一个卡在"处理中"永不变更的文档会让人对整个系统失去信任。

---

## 11. 错误处理与边界情况

| 场景 | 处理 |
|---|---|
| 上传非白名单格式 / 超大文件 | 前端拦一次,后端再校验一次,返回明确错误 |
| 同库重复上传同一文件 | 按 content_hash 判重,返回 409 并指出是哪份文档 |
| 加密 PDF / 损坏文件 | 解析失败 → failed + 人话原因 |
| 扫描件 PDF(无文字层) | 文字量低于阈值 → failed,提示不支持扫描件 |
| URL 抓取失败 / 正文为空 | failed + 原因 |
| 嵌入 API 限流 | 指数退避重试 3 次;仍失败 → failed |
| 嵌入 API key 失效 | 任务失败信息要明确指出是配置问题,不是文档问题 |
| 检索无命中 | 不调 LLM,返回固定话术 |
| 全部切片低于阈值 | 同上 |
| LLM 流式中断 | 发 `error` 事件,前端保留已收到的文本 |
| 客户端断开 SSE | 服务端感知并终止 LLM 调用,避免持续计费 |
| 删除知识库/文档 | 级联删 chunks、drop/清空 collection 对应向量、删 MinIO 原始文件 |
| worker 崩溃导致任务中断 | 文档卡在中间态;提供"重新摄取"按钮兜底;worker 启动时扫描超时的中间态任务重新投递 |
| 建库后换嵌入模型 | 禁止在同库换模型;换模型引导用户建新库重导 |

---

## 12. 测试策略

**单元测试**(不需要任何外部依赖)
- 切片:中文标点不被硬切、标题路径正确传递、overlap 生效
- prompt 构造:命中切片按序编号、上下文超长时正确截断
- 各格式解析适配层:用固定样例文件断言输出的 block 列表
- 扫描件检测阈值

**集成测试**(testcontainers 起 PG + pgvector)
- 完整摄取流水线,嵌入用假向量(不调真实 API)
- 检索阈值过滤逻辑,包括"全部低于阈值"的分支
- 删除级联:删文档 / 删知识库后向量和 chunks 都没了
- 重复摄取幂等性:跑两次结果不翻倍

**接口测试**(FastAPI TestClient)
- 认证与角色鉴权:user 角色不能调 admin 接口
- SSE 事件顺序:`sources` 一定在第一个 `token` 之前
- 重复上传返回 409

**手动验收**(依赖真实 API,不放进 CI)
- 真实 PDF 端到端:上传 → 完成 → 提问 → 答案正确且引用页码准确
- Langfuse 里能看到完整 trace,含检索命中和 token 用量

**刻意的取舍**:CI 里不发任何真实模型请求。用 mock 保证流水线逻辑正确,真实效果靠手动验收——把真实 API 调用放进 CI 会让测试变慢、变贵、变得不稳定。

---

## 13. 需要你准备的中间件与外部依赖

### 必须你来搞的

**1. 国内厂商 API 账号(唯一真正的外部依赖)**

需要拿到四样东西,写进 `.env`:

| 配置项 | 说明 |
|---|---|
| `OPENAI_BASE_URL` | 厂商的 OpenAI 兼容端点 |
| `OPENAI_API_KEY` | API Key |
| `LLM_MODEL` | 对话模型名 |
| `EMBEDDING_MODEL` | 嵌入模型名 |
| `EMBEDDING_DIM` | 嵌入维度,**必须与模型实际输出一致** |

**推荐默认组合**(两者都是 OpenAI 兼容接口,换厂商只改 `.env`):

| 用途 | 推荐 | 备选 |
|---|---|---|
| 嵌入 | 阿里云百炼 `text-embedding-v4`(1024 维) | 硅基流动 `BAAI/bge-m3`(1024 维) |
| 对话 | 阿里云百炼 `qwen-plus` | DeepSeek `deepseek-chat` |

选定后**不要再换嵌入模型**——换了向量库里的数据全部失效,必须重建所有知识库。

**2. 一台机器**

| 项 | 要求 |
|---|---|
| 内存 | **8GB 起步**。分配:ClickHouse ~2GB(大户)、Postgres ~1GB、两个 Langfuse 服务各 ~512MB、MinIO ~512MB、backend/worker 各 ~512MB、两个 Redis 各 ~128MB。只有 4GB 会 OOM |
| CPU | 4 核 |
| 磁盘 | 50GB+(ClickHouse 的 trace 数据会持续增长) |
| 系统 | 任意 Linux;Windows / macOS 用 Docker Desktop 也能起,仅开发用 |

**3. Docker 环境**

Docker Engine 24+ 和 Docker Compose v2。内网服务器拉镜像慢的话,提前配镜像加速或预拉。

**4. Langfuse 的三个随机密钥**

自部署 Langfuse 需要生成后写入 `.env`:

```bash
openssl rand -base64 32   # NEXTAUTH_SECRET
openssl rand -base64 32   # SALT
openssl rand -base64 32   # ENCRYPTION_KEY
```

首次启动后登录 Langfuse UI,建一个 project,拿到它的 `LANGFUSE_PUBLIC_KEY` 和 `LANGFUSE_SECRET_KEY`,后端用这两个值上报。

### 不需要你准备的

以下全部在 docker-compose 里自动起,**不用单独申请或采购**:

- 向量数据库(pgvector 在 Postgres 镜像里)
- 消息队列(Redis 容器)
- 对象存储(MinIO 容器)
- Langfuse 及其依赖(ClickHouse、Redis、MinIO)
- 反向代理(前端 nginx 容器)

### 可选项

- **域名 + TLS 证书**:只在需要非内网访问时才要。纯内网用 IP + 自签证书即可。
- **GPU 服务器**:一期不本地跑模型,不需要。

---

## 14. 关键配置项

```bash
# --- 数据库 ---
POSTGRES_HOST=postgres
POSTGRES_DB=rag
POSTGRES_USER=rag
POSTGRES_PASSWORD=<改掉>

# --- 模型 ---
# 以下按「阿里云百炼」填写,换厂商只改这一段
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
OPENAI_API_KEY=<在控制台申请>
LLM_MODEL=qwen-plus
EMBEDDING_MODEL=text-embedding-v4
EMBEDDING_DIM=1024
EMBEDDING_BATCH_SIZE=10          # 按厂商上限调整

# --- 检索 ---
RETRIEVAL_TOP_K=8
RETRIEVAL_MIN_SCORE=0.35
CONTEXT_MAX_TOKENS=6000

# --- 切片 ---
CHUNK_SIZE=800
CHUNK_OVERLAP=120

# --- 上传 ---
MAX_UPLOAD_MB=50
ALLOWED_EXTENSIONS=.pdf,.docx,.doc,.md,.txt,.markdown

# --- JWT ---
JWT_SECRET=<改掉>
JWT_EXPIRE_MINUTES=1440

# --- Langfuse ---
LANGFUSE_HOST=http://langfuse-web:3000   # 开发期可指向 Cloud
LANGFUSE_PUBLIC_KEY=<key>
LANGFUSE_SECRET_KEY=<key>
LANGFUSE_CAPTURE_CONTENT=true            # 含敏感数据时改 false

# --- MinIO ---
MINIO_ENDPOINT=minio:9000
MINIO_ACCESS_KEY=<改掉>
MINIO_SECRET_KEY=<改掉>
MINIO_DOCUMENT_BUCKET=rag-documents

# --- Worker ---
WORKER_CONCURRENCY=2
TASK_MAX_RETRIES=3
```

---

## 15. 里程碑分期

每个里程碑结束时都应是一个能跑起来、能演示的状态。

| 里程碑 | 内容 | 完成标准 |
|---|---|---|
| **M1 骨架** | compose 起 postgres + redis;后端 FastAPI 骨架、SQLAlchemy 模型、迁移;JWT 认证;知识库和用户 CRUD;前端骨架 + 登录页 | 能登录,能建知识库并看到列表 |
| **M2 摄取** | MinIO 接入;arq worker;Docling / python-docx / markdown / trafilatura 解析;切片;嵌入;写 pgvector;文档状态机与重试 | 上传 PDF,几分钟后状态变 ready,库里能看到切片 |
| **M3 问答** | 检索 + 阈值过滤;prompt 构造;SSE 流式;引用来源;Langfuse 埋点 | 提问能流式得到带引用的答案,Langfuse 里能看到 trace |
| **M4 前端完整** | 文档管理页、问答页完整交互、用户管理页;Langfuse 自部署接入 compose | 非技术人员能独立完成上传到提问的全流程 |
| **M5 收尾** | 集成测试、错误处理打磨、部署说明、`.env.example` | 全量测试通过,新机器按文档能一次部署成功 |

**实施计划按里程碑分开写,不一次性写完五个。** 这份设计覆盖的范围跨越了 5 个可交付阶段,合成一份实施计划会太长、太粗、且后段必然要改。做法是:先为 M1 写详细实施计划并完成它,拿到一个真实可跑的骨架之后再规划 M2——后面每个里程碑的计划都能基于前一个的真实代码来写,而不是基于想象。

---

## 附:已知风险

| 风险 | 影响 | 应对 |
|---|---|---|
| PDF 版面复杂(多栏、表格)解析质量差 | 问答质量下降 | 一期接受;用真实文档测;必要时换解析库 |
| 纯向量召回对专有名词、编号、代号不敏感 | 查不到精确匹配 | 已知取舍;二期加混合检索 |
| Langfuse 全套吃掉大量内存 | 服务器 OOM | 开发期用 Cloud;上线机器 8GB 起步 |
| LangChain 版本升级破坏兼容 | 服务挂掉 | 锁定版本号;使用面限制在三个点 |
| 嵌入模型厂商限流 | 摄取慢或失败 | 批大小和并发可配;重试机制 |
