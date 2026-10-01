# RAG 知识库平台 — 设计文档

- **日期**:2026-10-01
- **状态**:待评审
- **定位**:团队内部工具

---

## 1. 背景与目标

给团队内部提供一个知识库问答平台:管理员上传文档(或登记网页),系统自动解析、切片、向量化入库;登录用户选定知识库后提问,系统基于检索到的内容生成回答,并给出引用来源。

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
| 问答 | 单轮问答,SSE 流式输出,带引用来源(文档名 + 页码 + 原文片段);检索走「向量召回 → 重排」两阶段 |
| 可观测 | 每次问答、每次摄取写结构化日志,含检索命中、耗时、模型与 token 用量 |

### 2.2 一期明确不做

这些不是"以后再说",是**一期代码里不应该出现**的东西。写进来会让一期做不完。

- 混合检索(BM25 / sparse 向量)——一期只做纯向量召回,再加一层重排
- 扫描件 OCR——检测到无文字层直接报错
- Excel / CSV 表格解析
- 多轮对话、会话历史
- 知识库级别的权限隔离(所有知识库对登录用户共享)
- 多租户、调用配额、计费
- 文档在线预览
- URL 内容变更的定时同步
- 问答历史页面(一期不落库任何问答记录,只有日志)

---

## 3. 技术选型

| 层 | 选型 | 理由 |
|---|---|---|
| 后端 | FastAPI + SQLAlchemy 2.0 (async) + Pydantic v2 | async 原生,SSE 支持好,自动 OpenAPI 文档 |
| 前端 | Vue3 + Vite + Element Plus + Pinia | 团队前端栈;Element Plus 的表格/上传/对话框组件齐全 |
| RAG 编排 | LangChain | 团队选型;`langchain-postgres` 直接对接 pgvector |
| 向量库 | pgvector(PostgreSQL 扩展) | 企业生产占比最高;应用数据本就在 PG,权限过滤是 SQL JOIN;少一个要运维的组件 |
| 元数据库 | PostgreSQL 17 + pgvector | 与向量库同实例同库 |
| 对话模型 | MiniMax-M3,OpenAI 兼容 API | 1M 上下文;国内直连,中文效果好 |
| 嵌入 / 重排 | 阿里云百炼 `qwen3.7-text-embedding` + `qwen3.7-text-rerank` | 两家厂商分开配,不共用 base_url(见第 14 节) |
| 异步任务 | arq(基于 asyncio + Redis) | 与 FastAPI 同栈,比 Celery 轻;解析和嵌入是慢操作必须异步 |
| 可观测 | Python 标准库 `logging`(JSON 结构化输出) | 不引入任何额外中间件 |
| 部署 | Docker Compose | 需求指定 |

**关于编排层选择 LangChain 的已知代价**:抽象层厚,报错常指向框架内部;升级需谨慎。缓解方式是把 LangChain 的使用**限制在三个点**:`RecursiveCharacterTextSplitter`(切片)、`PGVector`(向量存取)、`OpenAIEmbeddings` / `ChatOpenAI`(模型调用)。解析、任务编排、prompt 构造、SSE 输出全部手写。**重排客户端也必须手写**——百炼的 rerank 走的不是 OpenAI 兼容接口,为了它引入 DashScope SDK 会把依赖面扩大,不值得。这样框架出问题时,可替换面很小。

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
   └── S3 客户端 ──▶ MinIO (原始文档存档)
```

### 4.2 docker-compose 服务清单

| # | 服务 | 说明 |
|---|---|---|
| 1 | `postgres` | 镜像 `pgvector/pgvector:pg17`,database `rag` |
| 2 | `redis` | arq 任务队列 |
| 3 | `backend` | FastAPI,处理 API 和 SSE |
| 4 | `worker` | arq worker,跑解析和嵌入 |
| 5 | `frontend` | nginx 托管 Vue 产物 + 反代 `/api` |
| 6 | `minio` | S3 兼容存储,建 bucket `rag-documents` 存原始文档 |

六个服务全部是我们自己的,**没有任何第三方服务需要额外交付**。

开发期日常只需 1、2、6 号(postgres + redis + minio);backend 和 worker 直接跑在宿主机,
前端用 Vite dev server。3、4、5 号容器化是上线前才做的事。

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

问答记录**不落库**,只写日志(见第 8 节)。一期没有"问答历史页面"这个消费方,
而日志足以覆盖排查需求,不必再背一张会持续增长、还要另想清理策略的表。

代价要说清楚:日志**不可检索、不可关联、进程重启即丢**(除非自己接日志收集)。
将来若有人问"上个月那个答错的问题,当时到底召回了什么",日志答不上来。
届时可以再补这张表——但**历史数据无法回填**,这一点和"记录在外部系统里、
随时能捞回来"有本质区别。所以第 8 节要求把检索命中明细完整打出来:
日志既然是一次性的,就得在写下的那一刻把该记的都记上。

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
| PDF | **PyMuPDF**(`fitz`)。逐页提取文字,页码天然准确 |
| DOCX | `python-docx`,按段落提取,标题样式转成标题层级 |
| Markdown / txt | 直接读;Markdown 先解析标题层级 |

> **关于 PDF 选型(2026-10-01 修订)**:原定 Docling,改选 PyMuPDF。理由是 Docling
> 会引入 PyTorch(CPU 版也数百 MB),让首次安装和 CI 都显著变慢,而 M2 的验收标准是
> 流水线跑通、不是版面还原度。**这是一次有代价的取舍**:PyMuPDF 对多栏排版和表格
> 会按阅读顺序的直觉打乱,**版面复杂的 PDF 解析质量会明显低于 Docling**。
> 换回的路径已经铺好:两个解析器都只需实现同一个 `Block` 契约(见下),
> 日后若真实文档证明质量不够,加一个 `parsers/pdf_docling.py` 即可,
> 下游一律不动。

统一输出:**有序的 block 列表**,每个 block 是 `{text, page_no, heading_path}`。这是解析层和切片层之间的契约——只要遵守它,增加新格式不用改下游。

**扫描件检测**:PDF 提取出的文字总量低于阈值(如平均每页 < 20 字符)时,判定为无文字层,任务以失败结束,`error_message` 写"该 PDF 无文字层(疑似扫描件),暂不支持"。不要静默产出空知识库,那比报错更糟。

### 6.3 切片

用 LangChain `RecursiveCharacterTextSplitter`:

- `chunk_size = 800`,`chunk_overlap = 120`(按字符计,中文 1 字 ≈ 1 token,800 字约对应主流模型 800–1000 token)
- `separators = ["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""]`——**中文标点必须显式加进去**,LangChain 默认分隔符不含中文标点,会让中文文本被硬切在句子中间

**标题感知切片**:先在标题边界处切分 section,每个 section 内部再按长度切 chunk,并把当前标题路径写入 chunk 的 `heading_path`。这样引用能显示"来自《部署手册》第 3.2 节",而不是干巴巴一个文件名。

### 6.4 嵌入

- 批量调用厂商 embedding API,**批大小按厂商上限配置**。当前选定模型
  (`qwen3.7-text-embedding`)的硬上限实测为 20,配置值就取 20;换模型必须先实测上限,
  超过会直接 400 而不是自动分批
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

### 7.1 检索(两阶段)

```
question
  │
  ├─ 阶段一:召回 ── embed(question) → PGVector.similarity_search_with_score(kb_{kb_id}, k=30)
  │                 → 过滤掉相似度 < 0.35 的 → 得到候选集(可能为空)
  │
  ├─ 候选集为空 → 不调重排、不调 LLM,直接返回固定话术
  │
  └─ 阶段二:重排 ── qwen3.7-text-rerank(query=question, documents=候选切片原文)
                    → 按 relevance_score 降序取前 5 → 送进 prompt
```

**关于 score 的语义(实现时最容易错的地方)**:这条链路上**有两种方向相反的分数**,搞混了检索结果会完全颠倒,而且不会报错、只会静默变差。

| 阶段 | 字段 | 含义 | 方向 |
|---|---|---|---|
| 一 · 向量召回 | `similarity_search_with_score` 的返回值 | **余弦距离** `1 - cos_sim` | **越小越相关** |
| 二 · 重排 | `output.results[].relevance_score` | **重排相关度** | **越大越相关** |

召回阶段统一转成相似度再比较,避免两套语义混在一处:

```python
sim = 1.0 - distance                     # 立刻转成相似度
if sim < settings.retrieval_min_score:   # 0.35
    continue
```

重排阶段返回的 `index` 是**该文档在传入 `documents` 数组里的原始下标**,不是排名。结果数组本身已按 `relevance_score` 降序排好,用 `index` 映射回切片对象:

```python
for item in resp["output"]["results"]:
    chunk = candidates[item["index"]]
    chunk.rerank_score = item["relevance_score"]
```

**阈值与兜底:**

- `RETRIEVAL_TOP_K = 30`(召回候选数,从原来的 8 上调——重排需要更大的候选池才有意义)
- `RETRIEVAL_MIN_SCORE = 0.35`(召回阶段相似度下限)
- `RERANK_TOP_N = 5`(重排后送进 prompt 的切片数)
- `RERANK_MIN_SCORE = 0.05`(重排相关度下限)。实测相关文档 0.997、无关文档 0.001,区分度极干净,所以这个值取得很保守——它只拦真正离谱的结果,不参与精细排序判断
- **候选集为空、或重排后最高分仍低于 `RERANK_MIN_SCORE` 时:不调用 LLM**,直接返回固定话术"知识库中没有找到与这个问题相关的内容"。这一步既省钱又杜绝了模型在没有依据时编造答案——这是 RAG 系统最常见的失败模式

**重排失败必须降级,不能报错。** 重排是外部 HTTP 调用,超时或限流时如果直接让问答失败,用户会以为知识库坏了。正确行为是退回按向量相似度取前 `RERANK_TOP_N` 个,照常生成答案,并在日志里打 `rerank_degraded=true`。答案质量略有下降,远好过整个功能不可用。

按 `kb_id` 确定 collection 名,并用建库时记录的 `embedding_model` 做查询嵌入,**不允许在问答时换模型**。

**重排的成本要心里有数**:30 条候选约 2500 token,是每次提问的固定开销,与被召回内容的多少无关。日志里单独记 `rerank_ms` 和重排消耗的 token,便于发现它在成本里的占比。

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
| `sources` | **检索完成后、生成开始前** | 命中的切片列表(id、文档名、页码、标题路径、原文片段、重排相关度) |
| `token` | 生成过程中 | 文本增量 |
| `done` | 生成结束 | `trace_id`、耗时、token 用量 |
| `error` | 任意阶段出错 | 错误码 + 人话描述 |

**先把 `sources` 推给前端再开始生成**,这样引用卡片能和文字几乎同时出现,用户不用等生成完才看到依据。无命中的情况也走同一套事件:发 `sources`(空数组)+ 一个 `token`(固定话术)+ `done`。

**流式中断处理**:客户端断开时,服务端必须能感知并停止 LLM 调用,否则会一直烧 token。生成中途出错时发 `error` 事件,前端保留已收到的文本并展示错误提示。

#### 必须剥离 `<think>` 标签

MiniMax-M3 的思考过程**内联在 `content` 字段里**,不是独立的 `reasoning_content`:

```
content: '<think>用户问的是简单的算术题…</think>\n\n2'
reasoning_content: None
```

实测 `thinking={"type":"disabled"}` **不能关闭它**——照常输出。所以后端必须在流式转发的过程中把它剥掉,否则用户会在回答框里看到模型的一大段内心独白。

**这里有个实现陷阱:不能等全文拼完再正则。** `token` 事件是增量的,`<think>` 和 `</think>` 会被切在任意两个事件之间(极端情况下 `<thi` 一个事件、`nk>` 下一个)。需要一个**增量状态机**:维护"是否仍在 think 块内"的状态,跨事件保留一个短尾巴缓冲,直到确认当前不在块内才把内容转发出去。

规则:
- 状态机在未见到 `</think>` 之前,一切内容都不转发
- 已退出 think 块后,若后续再出现 `<think>`(多轮思考),重新进入该状态
- 全文始终没有 `<think>` 时——状态机必须在**第一个非空白字符**出现时立即退出并转发。否则会把所有正常回答都吞掉,这是这套逻辑最危险的失败模式,必须有测试守着
- `done` 事件里的 `answer` 是剥离后的文本,与前端所见一致;日志里也记剥离后的版本

上游模型换回不带 think 标签的(如 `qwen-plus`)时,这个状态机应当自然退化为直通,不需要改代码。

### 7.4 引用来源的前端呈现

答案下方列出引用卡片:文档名 · 第 N 页 · 标题路径,可展开看命中的原文片段。卡片上的 `[1]` 编号与 answer 正文里的标注对应,点击滚动到对应卡片。

---

## 8. 日志

用 Python 标准库 `logging`,不引入任何额外中间件。**一行一条 JSON**——开发期输出到
stdout 也还能读,将来要接日志系统时不用改代码。

### 问答链路

每次提问打一条,`event=chat`:

| 字段 | 说明 |
|---|---|
| `request_id` | 后端生成,同时随 SSE 返回前端,用于把用户看到的那次回答和日志对上 |
| `user_id` / `kb_id` / `question` / `answer` | 原文 |
| `hits` | **命中切片的 id、向量相似度、重排相关度、document_id、页码** |
| `hit_count` / `top_score` | 命中数与最高分(取重排后的) |
| `retrieve_ms` / `rerank_ms` / `generate_ms` | 分段耗时 |
| `rerank_degraded` | 重排失败、已降级为向量序时为 `true` |
| `rerank_tokens` | 重排阶段的 token 消耗 |
| `model` / `prompt_tokens` / `completion_tokens` | 模型与用量 |

`hits` 是这一节存在的主要理由。**答案不对时先看它,就能区分"检索没召回"还是
"模型没答好"**——前者表现为 `hits` 为空或 `top_score` 过低,后者表现为检索命中良好
但答案跑偏。只记耗时的日志在排查时没有价值。

两阶段的分数都要记:**召回相似度低而重排相关度高,说明重排正在救场;两个都高但
答案还是错,才是 prompt 或模型的问题。**只记其中一个,就分辨不出是哪一层出的错。

### 摄取链路

每个文档的每一步各打一条,带 `document_id` / `kb_id` / `step` / 耗时 / 产出规模:
`fetch` → `parse` → `split` → `embed` → `index`。
这样能看出卡在哪一步——实践中瓶颈几乎总是 `embed`。

### 两个注意点

- **日志绝不能影响主流程**。写日志失败必须吞掉异常,不能因为日志出问题让问答返回 500。
- **内容里可能含敏感信息**。一期默认打完整内容(便于排查);预留一个环境变量,
  置位后 `question` / `answer` / `hits` 只保留计数与耗时、不打原文。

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
| 重排 API 超时 / 限流 | **不让问答失败**:降级为按向量相似度取前 `RERANK_TOP_N` 个,照常生成答案,日志记 `rerank_degraded=true` |
| 重排返回的 `index` 越界 | 丢弃该条并记错误日志。绝不能让它索引到不存在的切片而抛异常 |
| LLM 输出含 `<think>` 标签 | 流式状态机剥离后再转发,不能让用户看见思考过程 |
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
- **`<think>` 剥离状态机**,四个用例缺一不可:
  - 无标签的普通回答 —— **必须原样直通,一个字都不能吞**(最危险的失败模式)
  - 单个完整 think 块 —— 块内内容丢弃,块后内容保留
  - 标签被切在事件边界上(`<thi` / `nk>` 分属两个事件)
  - 多个 think 块 —— 每个都剥离
- 分数语义转换:余弦距离 → 相似度,方向不能反

**集成测试**(testcontainers 起 PG + pgvector)
- 完整摄取流水线,嵌入用假向量(不调真实 API)
- 召回阈值过滤逻辑,包括"候选集为空"的分支
- **重排降级**:重排调用抛异常时,问答仍然成功返回,且日志里 `rerank_degraded=true`
- **重排 `index` 越界**:返回一个超出候选集长度的下标,该条被丢弃而不抛异常
- 重排后最高分低于 `RERANK_MIN_SCORE` 时,不调用 LLM
- 删除级联:删文档 / 删知识库后向量和 chunks 都没了
- 重复摄取幂等性:跑两次结果不翻倍

**接口测试**(FastAPI TestClient)
- 认证与角色鉴权:user 角色不能调 admin 接口
- SSE 事件顺序:`sources` 一定在第一个 `token` 之前
- **无 think 标签的流式响应,第一个 `token` 就是正文开头**(状态机不吞内容的端到端守卫)
- 重复上传返回 409

**手动验收**(依赖真实 API,不放进 CI)
- 真实 PDF 端到端:上传 → 完成 → 提问 → 答案正确且引用页码准确
- **回答中看不到任何 `<think>` 内容**
- 日志里能看到完整的一次问答记录,含两阶段的分数、分段耗时与 token 用量

**刻意的取舍**:CI 里不发任何真实模型请求。用 mock 保证流水线逻辑正确,真实效果靠手动验收——把真实 API 调用放进 CI 会让测试变慢、变贵、变得不稳定。

---

## 13. 需要你准备的中间件与外部依赖

### 必须你来搞的

**1. 两家的 API 账号(唯一真正的外部依赖)**

对话和嵌入来自**不同厂商**,所以没有单一的 `OPENAI_BASE_URL`——两套 base_url 和
两把 key 必须分开配。需要拿到八样东西,写进 `.env`:

| 配置项 | 说明 |
|---|---|
| `LLM_BASE_URL` | 对话厂商的 OpenAI 兼容端点 |
| `LLM_API_KEY` | 对话厂商 API Key |
| `LLM_MODEL` | 对话模型名 |
| `EMBEDDING_BASE_URL` | 嵌入厂商的 OpenAI 兼容端点 |
| `EMBEDDING_API_KEY` | 嵌入厂商 API Key(**重排复用这一把**) |
| `EMBEDDING_MODEL` | 嵌入模型名 |
| `EMBEDDING_DIM` | 嵌入维度,**必须与模型实际输出一致** |
| `RERANK_MODEL` | 重排模型名 |

**重排为什么不单独配 base_url**:百炼的重排走的是原生接口
(`https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank`),
和嵌入的 `/compatible-mode/v1` **不是同一个根路径**,无法由后者拼出。而它的请求/响应
结构与 OpenAI 完全不同,客户端本来就得手写(见第 3 节)。**换重排厂商意味着改代码,
不是改配置**——所以把端点做成配置项只是虚假的灵活性。端点在代码里写死,只把模型名
留成配置。

**当前选定的组合**(2026-10-01 对真实 Key 实测确认):

| 用途 | 选定 | 实测结果 |
|---|---|---|
| 对话 | MiniMax `MiniMax-M3` | ✅ 可用,1M 上下文 |
| 嵌入 | 阿里云百炼 `qwen3.7-text-embedding`(1024 维) | ✅ 可用,批大小上限 **20** |
| 重排 | 阿里云百炼 `qwen3.7-text-rerank` | ✅ 可用,单次可吃 200 条文档 |

**为什么不用 `text-embedding-v4`**(设计原定):两者同为 1024 维,但实测**批大小上限
差一倍**——`text-embedding-v4` 是 10,`qwen3.7-text-embedding` 是 20(厂商错误原话
"should not be larger than 20")。摄取一份上千切片的手册时,API 往返次数差一倍,
而往返越多越容易撞上 QPS 限流。`text-embedding-v3` 同样可用但代次更旧。
三条都实测过,依据是数字不是文档。

选定后**不要再换嵌入模型**——换了向量库里的数据全部失效,必须重建所有知识库。
截至本设计定稿,库里还没有任何向量,所以现在换是零成本;M2 一旦开始摄取就不是了。

**踩过的坑(2026-10-01)**:该阿里云账号当时处于欠费状态,`qwen-plus` 与
`text-embedding-v4` 全部返回 `Arrearage` 而无法调用。充值后恢复。**新机器部署前先确认
账号状态**,否则 M2 会在第一次嵌入调用时才炸,而那时已经上传了文档。

**2. 一台机器**

| 项 | 要求 |
|---|---|
| 内存 | **4GB 够用**。分配:Postgres ~1GB、MinIO ~512MB、Redis ~128MB、backend/worker 各 ~512MB |
| CPU | 2 核 |
| 磁盘 | 50GB+。原始文档与向量数据都会持续增长,一期不做清理 |
| 系统 | 任意 Linux;Windows / macOS 用 Docker Desktop 也能起,仅开发用 |

**3. Docker 环境**

Docker Engine 24+ 和 Docker Compose v2。内网服务器拉镜像慢的话,提前配镜像加速或预拉。

### 不需要你准备的

以下全部在 docker-compose 里自动起,**不用单独申请或采购**:

- 向量数据库(pgvector 在 Postgres 镜像里)
- 消息队列(Redis 容器)
- 对象存储(MinIO 容器)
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

# --- 对话模型(MiniMax)---
LLM_BASE_URL=https://api.minimax.chat/v1
LLM_API_KEY=<在控制台申请>
LLM_MODEL=MiniMax-M3

# --- 嵌入与重排(阿里云百炼)---
EMBEDDING_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_API_KEY=<在控制台申请>       # 重排复用同一把,同一账号
EMBEDDING_MODEL=qwen3.7-text-embedding
EMBEDDING_DIM=1024
EMBEDDING_BATCH_SIZE=20          # 该模型硬上限为 20,超过直接 400
RERANK_MODEL=qwen3.7-text-rerank
# 重排端点写死在代码里,不配:
# https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank

# --- 检索 ---
RETRIEVAL_TOP_K=30               # 召回候选数,供重排挑选
RETRIEVAL_MIN_SCORE=0.35         # 召回阶段相似度下限(转成相似度后比较)
RERANK_TOP_N=5                   # 重排后送进 prompt 的切片数
RERANK_MIN_SCORE=0.05            # 重排相关度下限,低于则走"没找到相关内容"话术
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

# --- 日志 ---
LOG_LEVEL=INFO
LOG_INCLUDE_CONTENT=true                 # 含敏感数据时改 false,届时只记计数与耗时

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
| **M2 摄取** | MinIO 接入;arq worker;PyMuPDF / python-docx / markdown / trafilatura 解析;标题感知切片;嵌入;写 pgvector;文档状态机与重试;**最小可用的上传与状态页** | 在浏览器里上传 PDF,几分钟后状态变为 ready,库里能看到切片 |
| **M3 问答** | 两阶段检索(向量召回 + 重排)与阈值过滤;`<think>` 剥离状态机;prompt 构造;SSE 流式;引用来源;结构化日志 | 提问能流式得到带引用的答案,回答里看不到思考过程,日志里能看到两阶段的分数 |
| **M4 前端完整** | 文档管理页做到完整交互(拖拽上传、重试按钮、进度百分比、批量操作)、问答页、用户管理页 | 非技术人员能独立完成上传到提问的全流程 |
| **M5 收尾** | 集成测试、错误处理打磨、部署说明、`.env.example` | 全量测试通过,新机器按文档能一次部署成功 |

**实施计划按里程碑分开写,不一次性写完五个。** 这份设计覆盖的范围跨越了 5 个可交付阶段,合成一份实施计划会太长、太粗、且后段必然要改。做法是:先为 M1 写详细实施计划并完成它,拿到一个真实可跑的骨架之后再规划 M2——后面每个里程碑的计划都能基于前一个的真实代码来写,而不是基于想象。

---

## 附:已知风险

| 风险 | 影响 | 应对 |
|---|---|---|
| PDF 版面复杂(多栏、表格)解析质量差 | 问答质量下降 | **已用 PyMuPDF 替换 Docling,这条风险因此升高**。M2 结束后拿真实文档实测;若质量不够,加一个 Docling 解析器即可,下游不动(见 6.2) |
| 纯向量召回对专有名词、编号、代号不敏感 | 查不到精确匹配 | 已知取舍;二期加混合检索 |
| 没有问答记录,只有日志 | 答错时难以事后复盘 | 日志里强制打检索命中明细,见第 8 节;真需要时再补 `qa_logs` 表 |
| LangChain 版本升级破坏兼容 | 服务挂掉 | 锁定版本号;使用面限制在三个点 |
| 嵌入模型厂商限流 | 摄取慢或失败 | 批大小和并发可配;重试机制。批上限已按实测取满(20),继续加大只能提高并发,而并发越高越容易被限流 |
| 重排每次固定消耗约 2500 token | 每次提问都有额外成本 | 日志单独记 `rerank_tokens`;召回候选数 `RETRIEVAL_TOP_K` 可调低 |
| 模型把思考过程混进回答 | 用户看到模型内心独白 | `<think>` 剥离状态机,见 7.3;有专门的"无标签必须直通"测试守着 |
| 对话/嵌入来自两家厂商,任一家不可用 | 功能局部或整体不可用 | 两家 key 分开配;重排可降级;嵌入不可用时摄取明确报配置问题而非文档问题 |
| 厂商账号欠费或额度耗尽 | 所有调用被拒 | 实测踩过一次(见 13 节);新机部署前先确认账号状态 |
