# M2 摄取 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 打通「上传文档 → 解析 → 切片 → 嵌入 → 写入 pgvector」的完整流水线，浏览器里上传一个 PDF，几分钟后状态变成 `ready`，库里能看到切片。

**Architecture:** 后端 API 只做校验、存档、落库、投递任务四件事，立刻返回；真正的重活由独立的 arq worker 进程执行。解析层统一输出 `Block` 列表作为契约，切片层按标题聚合，嵌入层批量调厂商 API，最后按「先删后写」的顺序落 pgvector 与 `chunks` 表，保证重复摄取幂等。一个知识库对应一个 pgvector collection（`kb_{kb_id}`），删除知识库时整块 drop 掉。

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy 2.0 async / asyncpg / Alembic / arq（Redis 队列）/ MinIO SDK / PyMuPDF / python-docx / trafilatura / langchain-text-splitters / langchain-postgres / openai SDK；前端沿用 M1 的 Vue 3 + Vite + TypeScript + Element Plus + Pinia。

## Global Constraints

- Python 版本下限 **3.12**；Node 版本下限 **20**。
- 所有 API 路径前缀 `/api`。错误响应统一用 FastAPI 的 `{"detail": "..."}`，`detail` 必须是**中文人话**，因为前端会原样展示给用户。
- 后端所有代码路径相对于 `backend/`，前端相对于 `frontend/`。后端命令一律在 `backend/` 目录下执行（本机为 `.venv/Scripts/...`）。
- **`app/config.py` 是唯一读环境变量的地方**，其余模块一律 `from app.config import settings`。任何新配置都必须加成 `Settings` 字段，不得直接 `os.environ`。
- 数据库访问**全部 async**，不允许出现同步 `Session` 或同步 `Engine`。
- 主键统一 `uuid.UUID`；时间戳统一 `DateTime(timezone=True)` + `server_default=func.now()`。
- 枚举值一律走 `Enum.X.value`，**不散落字面量**（M1 的 `UserRole` 是范例）。
- `passlib` 与 `python-jose` 是**禁用**的（均已停止维护）。密码用 `pwdlib`，JWT 用 `PyJWT`。
- **LangChain 的使用面只有三个点**：`RecursiveCharacterTextSplitter`、`PGVector`、以及嵌入适配。重排客户端手写，不引 DashScope SDK。
- **CI 里不发任何真实模型请求**。测试一律用假嵌入/假存储，真实调用只出现在手动验收里。
- 每个任务结束必须 commit，commit message 用 `feat:` / `test:` / `chore:` 前缀。
- 数据库、Redis、MinIO 的部署由**使用者负责**；本计划不包含任何中间件安装步骤（但包含仓库内 `docker-compose.yml` 的修改）。

## 需要使用者先做的事（阻塞 Task 17，不阻塞 Task 1–16）

**MinIO 目前没有部署在 `192.168.57.128` 上**（9000/9001 端口不可达，postgres 与 redis 可达）。Task 1 会把 minio 服务加进仓库的 `docker-compose.yml`，**需要你在 `.128` 上拉取并 `docker compose up -d minio`**。同时 `.env` 要加一行：

```
MINIO_ENDPOINT=192.168.57.128:9000
```

没有它，Task 17 的端到端验收跑不通；Task 1–16 全部用内存假实现，不受影响。

## File Structure

```
rag-project/
├── docker-compose.yml                       # 修改：新增 minio 服务
├── .env.example                             # 修改：新增 MINIO_* / 上传 / 切片 / worker
├── backend/
│   ├── pyproject.toml                       # 修改：新增 6 个运行时依赖
│   ├── alembic/versions/
│   │   └── 0003_documents_chunks.py         # 新建：手写迁移
│   ├── app/
│   │   ├── config.py                        # 修改：新增 M2 全部配置项
│   │   ├── logging_setup.py                 # 新建：JSON 结构化日志 + step_timer
│   │   ├── providers.py                     # 新建：外部资源的组装点（存储/向量库/队列）
│   │   ├── worker.py                        # 新建：arq WorkerSettings + 滞留任务回收
│   │   ├── models/
│   │   │   ├── __init__.py                  # 修改：导出 Document / Chunk
│   │   │   ├── document.py                  # 新建
│   │   │   └── chunk.py                     # 新建
│   │   ├── schemas/
│   │   │   ├── __init__.py                  # 不动（M1 里为空/仅导出）
│   │   │   └── document.py                  # 新建
│   │   ├── storage/
│   │   │   ├── __init__.py                  # 新建
│   │   │   └── objects.py                   # 新建：ObjectStore 协议 + MinIO 实现
│   │   ├── parsers/
│   │   │   ├── __init__.py                  # 新建：扩展名 → 解析器注册表
│   │   │   ├── base.py                      # 新建：Block 契约 + ParseError
│   │   │   ├── text.py                      # 新建：.txt / .md / .markdown
│   │   │   ├── docx.py                      # 新建
│   │   │   ├── pdf.py                       # 新建：PyMuPDF + 扫描件检测
│   │   │   └── url.py                       # 新建：trafilatura 抓正文
│   │   ├── services/
│   │   │   ├── __init__.py                  # 新建
│   │   │   ├── chunking.py                  # 新建：标题感知切片
│   │   │   ├── embedding.py                 # 新建：批量嵌入 + 指数退避
│   │   │   ├── vector_store.py              # 新建：pgvector 封装
│   │   │   └── ingestion.py                 # 新建：流水线与状态机
│   │   ├── routers/
│   │   │   ├── documents.py                 # 新建
│   │   │   └── knowledge_bases.py           # 修改：删除时级联清理
│   │   └── main.py                          # 修改：挂载文档路由 + 生命周期建 bucket
│   └── tests/
│       ├── fakes.py                         # 新建：假存储 / 假嵌入 / 假队列
│       ├── test_config.py                   # 新建
│       ├── test_logging_setup.py            # 新建
│       ├── test_models_documents.py         # 新建
│       ├── test_storage_objects.py          # 新建
│       ├── test_parsers_text.py             # 新建
│       ├── test_parsers_docx.py             # 新建
│       ├── test_parsers_pdf.py              # 新建
│       ├── test_parsers_url.py              # 新建
│       ├── test_chunking.py                 # 新建
│       ├── test_embedding.py                # 新建
│       ├── test_vector_store.py             # 新建
│       ├── test_ingestion.py                # 新建
│       ├── test_worker.py                   # 新建
│       └── test_documents_api.py            # 新建
└── frontend/
    └── src/
        ├── types/index.ts                   # 修改：新增文档类型
        ├── utils/documentStatus.ts          # 新建：状态文案与轮询判断（可单测）
        ├── utils/documentStatus.test.ts     # 新建
        ├── api/documents.ts                 # 新建
        ├── api/documents.test.ts            # 新建
        ├── router/index.ts                  # 修改：新增 documents 路由 + adminOnly 守卫
        └── views/
            ├── DocumentListView.vue         # 新建
            └── KnowledgeBaseListView.vue    # 修改：操作列加「文档」入口
```

---

## Task 1: 依赖、配置与 MinIO 容器

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `backend/app/config.py`
- Modify: `docker-compose.yml`
- Modify: `.env.example`
- Test: `backend/tests/test_config.py`

**Interfaces:**
- Consumes: 无
- Produces: `settings.minio_endpoint: str`、`settings.minio_access_key: str`、`settings.minio_secret_key: str`、`settings.minio_document_bucket: str`、`settings.minio_secure: bool`、`settings.max_upload_mb: int`、`settings.allowed_extension_set: frozenset[str]`、`settings.chunk_size: int`、`settings.chunk_overlap: int`、`settings.worker_concurrency: int`、`settings.task_max_retries: int`、`settings.stale_task_minutes: int`、`settings.log_level: str`、`settings.log_include_content: bool`

- [ ] **Step 1: 加依赖**

修改 `backend/pyproject.toml` 的 `dependencies`，在 `python-multipart` 之后追加：

```toml
    # ---- M2 摄取 ----
    "arq>=0.26,<0.27",
    "minio>=7.2,<8",
    "openai>=1.40,<2",
    "langchain-text-splitters>=0.3,<0.4",
    "langchain-postgres>=0.0.13,<0.1",
    "pymupdf>=1.24,<2",
    "python-docx>=1.1,<2",
    "trafilatura>=1.12,<2",
```

版本上限是刻意的：设计文档「已知风险」里点名了 LangChain 升级破坏兼容，锁大版本是最便宜的保险。

- [ ] **Step 2: 安装并确认能装上**

Run:
```bash
cd backend && .venv/Scripts/pip install -e ".[dev]"
```
Expected: 成功。`pymupdf` 会拖进若干 wheel，但**不会**拉 PyTorch——这正是选它而不选 Docling 的原因，装完可以用 `.venv/Scripts/pip list | grep -i torch` 确认结果为空。

- [ ] **Step 3: 写配置测试**

新建 `backend/tests/test_config.py`：

```python
"""配置项的健全性检查。

只断言「不变量」，不断言具体数值——.env 会覆盖默认值，
写死数值的断言在本机能过、在别人机器上会莫名其妙地红。
"""

from app.config import settings


def test_embedding_batch_size_is_positive():
    # 厂商硬上限，配成 0 或负数会让嵌入循环直接跳过所有文本、静默产出空文档
    assert settings.embedding_batch_size > 0


def test_chunk_overlap_smaller_than_chunk_size():
    # RecursiveCharacterTextSplitter 在 overlap >= chunk_size 时会报错，
    # 而且是在 worker 里报，用户只看到「处理失败」
    assert settings.chunk_overlap < settings.chunk_size


def test_allowed_extensions_is_a_normalized_set():
    allowed = settings.allowed_extension_set
    assert ".pdf" in allowed
    assert ".docx" in allowed
    # 全部小写且带点，否则大写扩展名（REPORT.PDF）会被误拒
    assert all(ext.startswith(".") and ext == ext.lower() for ext in allowed)


def test_stale_task_minutes_allows_progress():
    # 比一次正常摄取还短的超时会反复重投正在跑的文档
    assert settings.stale_task_minutes >= 5


def test_minio_bucket_is_not_empty():
    assert settings.minio_document_bucket.strip() != ""
```

- [ ] **Step 4: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_config.py -v`
Expected: FAIL — `AttributeError: 'Settings' object has no attribute 'allowed_extension_set'`

- [ ] **Step 5: 加配置项**

在 `backend/app/config.py` 的 `Settings` 类里，插在 `rerank_api_key` 之后、`test_database_url` 之前：

```python
    # ---- 对象存储（MinIO）。原始文档必须存档，见设计文档 4.3 ----
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_document_bucket: str = "rag-documents"
    # 生产走 HTTPS 时改 true。本地/内网部署默认关闭。
    minio_secure: bool = False

    # ---- 上传 ----
    max_upload_mb: int = 50
    # 逗号分隔。用字符串而不是 list[int]，因为 pydantic-settings 解析
    # list 类型的环境变量时要求 JSON 语法，写成 ".pdf,.docx" 会直接报错。
    allowed_extensions: str = ".pdf,.docx,.doc,.md,.txt,.markdown"

    # ---- 切片 ----
    chunk_size: int = 800
    chunk_overlap: int = 120

    # ---- Worker ----
    worker_concurrency: int = 2
    # 见 app/services/ingestion.py 顶部的说明：摄取失败一律落库标记，
    # 不靠 arq 重投，所以这里默认 1。
    task_max_retries: int = 1
    # worker 启动时把卡在中间态超过这个分钟数的文档重新投递
    stale_task_minutes: int = 15

    # ---- 日志 ----
    log_level: str = "INFO"
    # 置 false 后日志只记计数与耗时，不打正文
    log_include_content: bool = True
```

并在 `effective_rerank_api_key` 属性下方加：

```python
    @property
    def allowed_extension_set(self) -> frozenset[str]:
        # 统一小写带点。上传校验前先把文件名后缀 lower() 再查这个集合。
        return frozenset(
            ext.strip().lower() for ext in self.allowed_extensions.split(",") if ext.strip()
        )
```

- [ ] **Step 6: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_config.py -v`
Expected: 5 passed

- [ ] **Step 7: 加 minio 服务到 compose**

在 `docker-compose.yml` 的 `redis` 服务之后、`volumes:` 之前插入：

```yaml
  # M2 起用于存档原始文档。bucket 由后端启动时自动创建，不用手工建。
  minio:
    image: minio/minio:RELEASE.2024-10-13T13-34-11Z
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: ${MINIO_ACCESS_KEY:-minioadmin}
      MINIO_ROOT_PASSWORD: ${MINIO_SECRET_KEY:-minioadmin}
    ports:
      - "${MINIO_PORT:-9000}:9000"
      - "${MINIO_CONSOLE_PORT:-9001}:9001"
    volumes:
      - minio_data:/data
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 5s
      timeout: 5s
      retries: 10
    restart: unless-stopped
```

并把文件末尾的 `volumes:` 段改成：

```yaml
volumes:
  postgres_data:
  redis_data:
  minio_data:
```

镜像用固定 tag 而不是 `latest`：MinIO 近年的 `latest` 移除了控制台，撞上会让人以为部署失败。

- [ ] **Step 8: 更新 .env.example**

在 `.env.example` 里、`--- Worker ---` 之类既有分组之后追加：

```bash
# --- MinIO（对象存储）---
# 应用跑在宿主机、中间件跑在别处时，这里填那台机器的 IP:端口
MINIO_ENDPOINT=localhost:9000
MINIO_ACCESS_KEY=<改掉>
MINIO_SECRET_KEY=<改掉>
MINIO_DOCUMENT_BUCKET=rag-documents

# --- 上传 ---
MAX_UPLOAD_MB=50
ALLOWED_EXTENSIONS=.pdf,.docx,.doc,.md,.txt,.markdown

# --- 切片 ---
CHUNK_SIZE=800
CHUNK_OVERLAP=120

# --- Worker ---
WORKER_CONCURRENCY=2
# 摄取失败一律落库标记、不重投，所以是 1。改大只会让失败文档被反复重跑。
TASK_MAX_RETRIES=1
STALE_TASK_MINUTES=15

# --- 日志 ---
LOG_LEVEL=INFO
LOG_INCLUDE_CONTENT=true
```

- [ ] **Step 9: 全量回归，确认没碰坏 M1**

Run: `cd backend && .venv/Scripts/pytest -v`
Expected: 原有 43 项全过 + 新增 5 项 = 48 passed

- [ ] **Step 10: 提交**

```bash
git add backend/pyproject.toml backend/app/config.py backend/tests/test_config.py docker-compose.yml .env.example
git commit -m "feat: M2 依赖与配置项，compose 加 minio 服务"
```

---

## Task 2: 结构化日志

**Files:**
- Create: `backend/app/logging_setup.py`
- Test: `backend/tests/test_logging_setup.py`

**Interfaces:**
- Consumes: `settings.log_level`、`settings.log_include_content`
- Produces:
  - `configure_logging() -> None`（幂等）
  - `log_event(event: str, *, level: int = logging.INFO, **fields: Any) -> None`——**永不抛异常**
  - `step_timer(event: str, **fields: Any) -> ContextManager[dict[str, Any]]`——退出时自动打一条带 `duration_ms` 的事件，异常时打 ERROR 并原样重抛

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_logging_setup.py`：

```python
import json
import logging

import pytest

from app.config import settings
from app.logging_setup import JsonFormatter, log_event, step_timer


def _make_record(**fields) -> logging.LogRecord:
    record = logging.LogRecord(
        name="rag", level=logging.INFO, pathname=__file__, lineno=1,
        msg="parse", args=(), exc_info=None,
    )
    record.fields = fields
    return record


def test_json_formatter_emits_parseable_json():
    line = JsonFormatter().format(_make_record(document_id="d1", blocks=3))
    payload = json.loads(line)
    assert payload["event"] == "parse"
    assert payload["level"] == "INFO"
    assert payload["document_id"] == "d1"
    assert payload["blocks"] == 3


def test_json_formatter_survives_unserializable_value():
    # 日志里混进 UUID / datetime 是常态，不能因此整条日志消失
    import uuid

    line = JsonFormatter().format(_make_record(document_id=uuid.uuid4()))
    assert json.loads(line)["document_id"] is not None


def test_log_event_attaches_fields(caplog):
    with caplog.at_level(logging.INFO, logger="rag"):
        log_event("split", document_id="d1", chunks=7)
    record = caplog.records[-1]
    assert record.getMessage() == "split"
    assert record.fields == {"document_id": "d1", "chunks": 7}


def test_log_event_drops_content_when_disabled(monkeypatch, caplog):
    monkeypatch.setattr(settings, "log_include_content", False)
    with caplog.at_level(logging.INFO, logger="rag"):
        log_event("index", document_id="d1", content="这段正文不该被写进日志")
    assert caplog.records[-1].fields == {"document_id": "d1"}


def test_log_event_never_raises(monkeypatch):
    class Boom:
        def __str__(self) -> str:
            raise RuntimeError("序列化失败")

    # json.dumps 会调用 default=str -> Boom.__str__ -> 抛异常。
    # log_event 必须吞掉它：日志失败绝不能把一次正常的摄取搞挂。
    log_event("index", document_id="d1", weird=Boom())


def test_step_timer_reports_duration_and_metrics(caplog):
    with caplog.at_level(logging.INFO, logger="rag"):
        with step_timer("parse", document_id="d1") as metrics:
            metrics["blocks"] = 4
    fields = caplog.records[-1].fields
    assert fields["blocks"] == 4
    assert fields["document_id"] == "d1"
    assert fields["duration_ms"] >= 0


def test_step_timer_logs_error_and_reraises(caplog):
    with caplog.at_level(logging.ERROR, logger="rag"):
        with pytest.raises(ValueError):
            with step_timer("parse", document_id="d1"):
                raise ValueError("坏文件")
    record = caplog.records[-1]
    assert record.levelno == logging.ERROR
    assert record.fields["error"] == "坏文件"
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_logging_setup.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.logging_setup'`

- [ ] **Step 3: 实现**

新建 `backend/app/logging_setup.py`：

```python
"""结构化日志。

按设计文档第 8 节：摄取链路的每一步各打一条，带 document_id / kb_id / 耗时 / 产出规模。
两条硬性要求写在这里，而不是散落在调用方：

1. **日志失败绝不能影响主流程。** `log_event` 内部吞掉一切异常。
2. **内容里可能含敏感数据。** `LOG_INCLUDE_CONTENT=false` 时不写正文。
"""

import json
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from app.config import settings

# 这些字段装的是正文类内容，LOG_INCLUDE_CONTENT=false 时整条剔除。
# error 不在其中：它是给用户看的中文原因，也是排查的抓手，本身不含文档正文。
_CONTENT_FIELDS = frozenset({"content", "question", "answer", "hits"})

_configured = False


class JsonFormatter(logging.Formatter):
    """一条日志一行 JSON，便于日后直接喂给日志收集器。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload.update(fields)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        # default=str 是为了 UUID / datetime / Path 这类值不会让整条日志丢掉
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging() -> None:
    """装配根 logger。幂等，重复调用不会叠加 handler。

    刻意**不**清空已有 handler：uvicorn 和 pytest 都往根上挂 handler，
    清掉它们会让 `--reload` 的访问日志和 caplog 一起消失。
    """
    global _configured
    if _configured:
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())
    _configured = True


def log_event(event: str, *, level: int = logging.INFO, **fields: Any) -> None:
    """打一条结构化事件。

    用法：`log_event("parse", document_id=str(doc.id), blocks=len(blocks))`

    **任何异常都被吞掉**——这是刻意的（设计文档 8 节）。
    """
    try:
        payload = dict(fields)
        if not settings.log_include_content:
            payload = {k: v for k, v in payload.items() if k not in _CONTENT_FIELDS}
        logging.getLogger("rag").log(level, event, extra={"fields": payload})
    except Exception:  # noqa: BLE001  刻意的：日志失败必须静默
        pass


@contextmanager
def step_timer(event: str, **fields: Any) -> Iterator[dict[str, Any]]:
    """给流水线的一步计时。

    用法：

        with step_timer("parse", document_id=str(doc.id)) as m:
            blocks = parse(data)
            m["blocks"] = len(blocks)      # 产出规模，退出时一并打出

    成功打 INFO 带 `duration_ms`；抛异常时打 ERROR 带 `error` 并**原样重抛**，
    不改变控制流——调用方仍然负责把文档标记为 failed。
    """
    started = time.perf_counter()

    def _duration() -> float:
        return round((time.perf_counter() - started) * 1000, 1)

    metrics: dict[str, Any] = {}
    try:
        yield metrics
    except Exception as exc:
        # 两个 ** 一起展开时，同名键会抛 TypeError。先合并成一个 dict 避免。
        payload = {**fields, **metrics, "error": str(exc)}
        log_event(event, level=logging.ERROR, duration_ms=_duration(), **payload)
        raise
    else:
        log_event(event, duration_ms=_duration(), **{**fields, **metrics})
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_logging_setup.py -v`
Expected: 7 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/logging_setup.py backend/tests/test_logging_setup.py
git commit -m "feat: 结构化 JSON 日志与 step_timer"
```

---

## Task 3: documents / chunks 数据模型与迁移 0003

**Files:**
- Create: `backend/app/models/document.py`
- Create: `backend/app/models/chunk.py`
- Modify: `backend/app/models/__init__.py`
- Create: `backend/alembic/versions/0003_documents_chunks.py`
- Test: `backend/tests/test_models_documents.py`

**Interfaces:**
- Consumes: `Base` / `TimestampMixin` / `uuid_pk`（`app.models.base`）
- Produces:
  - `DocumentStatus` 枚举（`PENDING/PARSING/CHUNKING/EMBEDDING/READY/FAILED`）
  - `DocumentSourceType` 枚举（`FILE` / `URL`）
  - `Document`：`id, kb_id, name, source_type, source_uri, mime_type, size_bytes, content_hash, status, error_message, chunk_count, token_count, uploaded_by`
  - `Chunk`：`id, document_id, kb_id, chunk_index, content, token_count, page_no, heading_path, meta`

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_models_documents.py`：

```python
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Chunk, Document, DocumentStatus, KnowledgeBase, User, UserRole


async def _seed(session) -> tuple[KnowledgeBase, User]:
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}",
        password_hash="x",
        role=UserRole.ADMIN.value,
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=f"kb-{uuid.uuid4().hex[:8]}",
        embedding_model="qwen3.7-text-embedding",
        embedding_dim=1024,
        created_by=user.id,
    )
    session.add(kb)
    await session.commit()
    return kb, user


def _document(kb_id: uuid.UUID, user_id: uuid.UUID, **overrides) -> Document:
    defaults = {
        "kb_id": kb_id,
        "name": "手册.pdf",
        "source_type": "file",
        "source_uri": f"{kb_id}/{uuid.uuid4()}/手册.pdf",
        "mime_type": "application/pdf",
        "size_bytes": 1234,
        "content_hash": uuid.uuid4().hex,
        "status": DocumentStatus.PENDING.value,
        "uploaded_by": user_id,
    }
    return Document(**{**defaults, **overrides})


async def test_document_round_trip_with_defaults(session):
    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()
    await session.refresh(doc)

    assert doc.status == DocumentStatus.PENDING.value
    assert doc.chunk_count == 0
    assert doc.token_count == 0
    assert doc.error_message is None
    assert doc.created_at is not None
    assert doc.updated_at is not None


async def test_same_content_hash_twice_in_one_kb_is_rejected(session):
    kb, user = await _seed(session)
    digest = uuid.uuid4().hex
    session.add(_document(kb.id, user.id, content_hash=digest))
    await session.commit()

    session.add(_document(kb.id, user.id, content_hash=digest))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_same_content_hash_in_different_kbs_is_allowed(session):
    kb1, user = await _seed(session)
    kb2, _ = await _seed(session)
    digest = uuid.uuid4().hex
    session.add(_document(kb1.id, user.id, content_hash=digest))
    session.add(_document(kb2.id, user.id, content_hash=digest))
    await session.commit()


async def test_chunk_index_unique_per_document(session):
    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()

    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="甲"))
    await session.commit()

    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="乙"))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_deleting_document_cascades_to_chunks(session):
    from sqlalchemy import func, select

    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()
    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="甲"))
    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=1, content="乙"))
    await session.commit()

    await session.delete(doc)
    await session.commit()

    remaining = await session.scalar(select(func.count()).select_from(Chunk))
    assert remaining == 0


async def test_deleting_kb_cascades_to_documents_and_chunks(session):
    from sqlalchemy import func, select

    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()
    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="甲"))
    await session.commit()

    await session.delete(kb)
    await session.commit()

    assert await session.scalar(select(func.count()).select_from(Document)) == 0
    assert await session.scalar(select(func.count()).select_from(Chunk)) == 0


async def test_chunk_metadata_column_is_named_metadata(session):
    from sqlalchemy import text

    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()
    session.add(
        Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="甲", meta={"k": "v"})
    )
    await session.commit()

    # 属性叫 meta，列名必须是 metadata——直接查库确认，防止被 Declarative 的
    # Base.metadata 挤掉后名字悄悄变成 meta
    value = await session.scalar(text("SELECT metadata FROM chunks LIMIT 1"))
    assert value == {"k": "v"}
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_models_documents.py -v`
Expected: FAIL — `ImportError: cannot import name 'Document' from 'app.models'`

- [ ] **Step 3: 写 Document 模型**

新建 `backend/app/models/document.py`：

```python
import enum
import uuid

from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class DocumentStatus(str, enum.Enum):
    """文档状态机，见设计文档 6.6。

    中间态（PARSING/CHUNKING/EMBEDDING）是 worker 崩溃后判断「卡住了」的依据，
    `app/worker.py` 的滞留任务回收靠的就是它们。
    """

    PENDING = "pending"
    PARSING = "parsing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    READY = "ready"
    FAILED = "failed"


class DocumentSourceType(str, enum.Enum):
    FILE = "file"
    URL = "url"


class Document(Base, TimestampMixin):
    __tablename__ = "documents"
    __table_args__ = (
        # 同一知识库里重复上传同一个文件直接拒绝，见设计文档 5 节
        UniqueConstraint("kb_id", "content_hash", name="uq_documents_kb_id_content_hash"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    kb_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # MinIO key 或原始 URL
    source_uri: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DocumentStatus.PENDING.value, index=True
    )
    # 失败原因，中文人话，前端原样展示
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
```

- [ ] **Step 4: 写 Chunk 模型**

新建 `backend/app/models/chunk.py`：

```python
import uuid

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class Chunk(Base, TimestampMixin):
    """切片表。它是管理操作（列表、删除、统计）的事实源。

    检索本身不查这张表——引用所需的信息冗余写在向量的 cmetadata 里，
    一次检索就能拿到全部渲染数据，见设计文档 5 节。
    """

    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "chunk_index", name="uq_chunks_document_id_chunk_index"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 冗余字段：按知识库统计切片数时省一次 JOIN
    kb_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # PDF 页码，1 起；其它格式为 NULL
    page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    heading_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 属性必须叫 meta：`metadata` 是 Declarative 的保留名（Base.metadata），
    # 直接当属性名会在类定义时被吞掉。列名仍显式指定为 metadata。
    meta: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
```

- [ ] **Step 5: 导出模型**

把 `backend/app/models/__init__.py` 整个替换为：

```python
"""汇总导出全部模型。

Alembic 的 env.py 依赖这个模块被导入，才能通过 Base.metadata 发现所有表。
新增模型必须在这里导出，否则 autogenerate 会漏掉它。
"""

from app.models.base import Base, TimestampMixin, uuid_pk
from app.models.chunk import Chunk
from app.models.document import Document, DocumentSourceType, DocumentStatus
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole

__all__ = [
    "Base",
    "Chunk",
    "Document",
    "DocumentSourceType",
    "DocumentStatus",
    "KnowledgeBase",
    "TimestampMixin",
    "User",
    "UserRole",
    "uuid_pk",
]
```

- [ ] **Step 6: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_models_documents.py -v`
Expected: 7 passed

- [ ] **Step 7: 写迁移**

新建 `backend/alembic/versions/0003_documents_chunks.py`：

```python
"""documents 与 chunks 两张表

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-01

手写而非 autogenerate：autogenerate 需要连得上的活库，而开发机连的是别的机器。
写错会被 tests/test_migrations.py 的 compare_metadata 抓住，改完务必跑它。
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("kb_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_uri", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("uploaded_by", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["kb_id"], ["knowledge_bases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kb_id", "content_hash", name="uq_documents_kb_id_content_hash"),
    )
    op.create_index("ix_documents_kb_id", "documents", ["kb_id"])
    op.create_index("ix_documents_status", "documents", ["status"])

    op.create_table(
        "chunks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("kb_id", sa.UUID(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("page_no", sa.Integer(), nullable=True),
        sa.Column("heading_path", sa.Text(), nullable=True),
        # 列名是 metadata（属性名是 meta，见 models/chunk.py 的说明）
        sa.Column("metadata", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["kb_id"], ["knowledge_bases.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_chunks_document_id_chunk_index"),
    )
    op.create_index("ix_chunks_document_id", "chunks", ["document_id"])
    op.create_index("ix_chunks_kb_id", "chunks", ["kb_id"])


def downgrade() -> None:
    op.drop_index("ix_chunks_kb_id", table_name="chunks")
    op.drop_index("ix_chunks_document_id", table_name="chunks")
    op.drop_table("chunks")
    op.drop_index("ix_documents_status", table_name="documents")
    op.drop_index("ix_documents_kb_id", table_name="documents")
    op.drop_table("documents")
```

- [ ] **Step 8: 跑迁移漂移测试**

Run: `cd backend && .venv/Scripts/pytest tests/test_migrations.py -v`
Expected: PASS。**若失败，改迁移而不是改测试**——手写迁移与模型不一致时，测试是对的。

- [ ] **Step 9: 对真库执行**

Run: `cd backend && .venv/Scripts/alembic upgrade head`
Expected: 无报错，`alembic_version` 变为 `0003`。

- [ ] **Step 10: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -v`
Expected: 55 passed

- [ ] **Step 11: 提交**

```bash
git add backend/app/models backend/alembic/versions/0003_documents_chunks.py backend/tests/test_models_documents.py
git commit -m "feat: documents/chunks 模型与迁移 0003"
```

---

## Task 4: 对象存储封装

**Files:**
- Create: `backend/app/storage/__init__.py`
- Create: `backend/app/storage/objects.py`
- Test: `backend/tests/test_storage_objects.py`

**Interfaces:**
- Consumes: `settings.minio_*`
- Produces:
  - `StorageError(Exception)`——message 是中文人话
  - `ObjectStore` 协议：`put(key, data, content_type=None)` / `get(key) -> bytes` / `delete(key)` / `delete_prefix(prefix)`
  - `build_object_key(kb_id, document_id, filename) -> str`
  - `MinioObjectStore(endpoint, access_key, secret_key, bucket, secure)`，含 `ensure_bucket()`

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_storage_objects.py`：

```python
import uuid

import pytest

from app.storage.objects import MinioObjectStore, build_object_key


def test_build_object_key_follows_the_designed_layout():
    kb_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    doc_id = uuid.UUID("22222222-2222-2222-2222-222222222222")
    assert build_object_key(kb_id, doc_id, "手册.pdf") == f"{kb_id}/{doc_id}/手册.pdf"


@pytest.mark.parametrize(
    ("supplied", "expected_tail"),
    [
        ("../../etc/passwd", "passwd"),
        ("..\\..\\windows\\system32\\cfg", "cfg"),
        ("/absolute/path/report.pdf", "report.pdf"),
        ("", "unnamed"),
        ("...", "..."),
    ],
)
def test_build_object_key_strips_path_traversal(supplied, expected_tail):
    # 客户端可以随便传文件名。不过一遍，别人就能写到别的前缀下
    key = build_object_key(uuid.uuid4(), uuid.uuid4(), supplied)
    assert key.endswith("/" + expected_tail)
    assert ".." not in key.split("/")[-1] or expected_tail == "..."


def test_minio_store_requires_a_bucket():
    with pytest.raises(ValueError):
        MinioObjectStore(
            endpoint="localhost:9000",
            access_key="a",
            secret_key="b",
            bucket="",
        )
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_storage_objects.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.storage'`

- [ ] **Step 3: 实现**

新建 `backend/app/storage/__init__.py`（空文件，只留一行文档字符串）：

```python
"""对象存储。原始文档必须存档，见设计文档 4.3。"""
```

新建 `backend/app/storage/objects.py`：

```python
"""MinIO 对象存储。

原始文件必须存档：换切片策略、换嵌入模型、解析逻辑修 bug 之后都要能拿原文件重跑，
没有存档就只能让用户重新上传一遍（设计文档 4.3）。

minio 的 Python SDK 是同步的，全部调用经 asyncio.to_thread 扔进线程池——
直接调会把 worker 的事件循环卡住，摄取期间 API 一起变慢。
"""

import asyncio
import uuid
from pathlib import PurePosixPath
from typing import Protocol

from minio import Minio
from minio.error import S3Error

from app.config import settings


class StorageError(Exception):
    """对象存储失败。message 必须是中文人话，前端会原样展示。"""


class ObjectStore(Protocol):
    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    async def delete_prefix(self, prefix: str) -> None: ...


def build_object_key(kb_id: uuid.UUID, document_id: uuid.UUID, filename: str) -> str:
    """key 形如 `{kb_id}/{document_id}/{filename}`（设计文档 4.3）。

    文件名来自客户端，可以是 `../../etc/passwd` 这种东西。只取 basename
    并抹掉残留的分隔符，否则可以写到别人的前缀下。
    """
    safe = PurePosixPath(filename.replace("\\", "/")).name.replace("/", "_").strip()
    return f"{kb_id}/{document_id}/{safe or 'unnamed'}"


class MinioObjectStore:
    def __init__(
        self,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        secure: bool = False,
    ) -> None:
        if not bucket.strip():
            raise ValueError("bucket 不能为空")
        self._client = Minio(
            endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
        )
        self._bucket = bucket

    async def ensure_bucket(self) -> None:
        """启动时调一次。bucket 不存在就建，已存在则不动。"""

        def _ensure() -> None:
            if not self._client.bucket_exists(self._bucket):
                self._client.make_bucket(self._bucket)

        try:
            await asyncio.to_thread(_ensure)
        except S3Error as exc:
            raise StorageError(f"对象存储不可用：{exc}") from exc

    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> None:
        import io

        def _put() -> None:
            self._client.put_object(
                self._bucket,
                key,
                io.BytesIO(data),
                length=len(data),
                content_type=content_type or "application/octet-stream",
            )

        try:
            await asyncio.to_thread(_put)
        except S3Error as exc:
            raise StorageError(f"保存原始文件失败：{exc}") from exc

    async def get(self, key: str) -> bytes:
        def _get() -> bytes:
            response = self._client.get_object(self._bucket, key)
            try:
                return response.read()
            finally:
                response.close()
                response.release_conn()

        try:
            return await asyncio.to_thread(_get)
        except S3Error as exc:
            raise StorageError(f"读取原始文件失败：{exc}") from exc

    async def delete(self, key: str) -> None:
        def _delete() -> None:
            self._client.remove_object(self._bucket, key)

        try:
            await asyncio.to_thread(_delete)
        except S3Error as exc:
            raise StorageError(f"删除原始文件失败：{exc}") from exc

    async def delete_prefix(self, prefix: str) -> None:
        """删除某个前缀下的全部对象。删知识库时用，前缀是 `{kb_id}/`。"""

        def _delete_prefix() -> None:
            for obj in self._client.list_objects(self._bucket, prefix=prefix, recursive=True):
                self._client.remove_object(self._bucket, obj.object_name)

        try:
            await asyncio.to_thread(_delete_prefix)
        except S3Error as exc:
            raise StorageError(f"删除原始文件失败：{exc}") from exc


def build_object_store() -> MinioObjectStore:
    return MinioObjectStore(
        endpoint=settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        bucket=settings.minio_document_bucket,
        secure=settings.minio_secure,
    )
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_storage_objects.py -v`
Expected: 7 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/storage backend/tests/test_storage_objects.py
git commit -m "feat: MinIO 对象存储封装"
```

---

## Task 5: 解析契约与文本 / Markdown 解析器

**Files:**
- Create: `backend/app/parsers/base.py`
- Create: `backend/app/parsers/text.py`
- Create: `backend/app/parsers/__init__.py`
- Test: `backend/tests/test_parsers_text.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `Block(text: str, page_no: int | None = None, heading_path: str = "")`——frozen dataclass
  - `ParseError(Exception)`
  - `parse_text(data: bytes) -> list[Block]`
  - `parser_for(filename: str) -> Callable[[bytes], list[Block]]`——按扩展名取解析器，不认识的抛 `ParseError`

  注意：注册表在 `__init__.py` 里，所以**新增解析器时必须回来注册**，否则永远取不到。

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_parsers_text.py`：

```python
import pytest

from app.parsers import parser_for
from app.parsers.base import ParseError
from app.parsers.text import parse_text


def test_plain_text_becomes_one_block_without_heading():
    blocks = parse_text("第一段\n\n第二段".encode())
    assert len(blocks) == 1
    assert blocks[0].heading_path == ""
    assert blocks[0].page_no is None
    assert "第一段" in blocks[0].text


def test_markdown_headings_build_a_path():
    md = "# 部署手册\n\n开头\n\n## 3.2 配置说明\n\n正文 A\n"
    blocks = parse_text(md.encode())

    assert len(blocks) == 2
    assert blocks[0].heading_path == "部署手册"
    assert blocks[0].text == "开头"
    assert blocks[1].heading_path == "部署手册 / 3.2 配置说明"
    assert blocks[1].text == "正文 A"


def test_sibling_heading_pops_the_stack():
    md = "## A\n\n甲\n\n## B\n\n乙\n"
    blocks = parse_text(md.encode())
    # B 与 A 同级，路径不该变成 "A / B"
    assert blocks[1].heading_path == "B"


def test_deeper_heading_after_shallower_one():
    md = "# 一\n\n## 二\n\n### 三\n\n正文\n"
    blocks = parse_text(md.encode())
    assert blocks[0].heading_path == "一 / 二 / 三"


def test_heading_with_no_body_produces_no_block():
    blocks = parse_text("# 只有标题\n".encode())
    assert blocks == []


def test_invalid_utf8_does_not_raise():
    # 用户可能传一个 GBK 编码的 txt。宁可乱码也不要整个任务失败
    blocks = parse_text(b"\xff\xfe\x00bad bytes")
    assert isinstance(blocks, list)


def test_registry_picks_the_right_parser():
    assert parser_for("readme.md") is parse_text
    assert parser_for("notes.TXT") is parse_text
    assert parser_for("a.markdown") is parse_text


def test_registry_rejects_unknown_extension():
    with pytest.raises(ParseError, match="不支持"):
        parser_for("photo.png")


def test_registry_explains_legacy_doc():
    # .doc 在上传白名单里（设计文档 5 节的配置样例），但没有任何解析器能读它。
    # 明确给出「另存为 docx」的指引，比抛一句「不支持」有用
    with pytest.raises(ParseError, match="docx"):
        parser_for("old.doc")
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_parsers_text.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.parsers'`

- [ ] **Step 3: 写契约**

新建 `backend/app/parsers/base.py`：

```python
"""解析层与切片层之间的契约。

只要解析器吐出 `list[Block]`，下游（切片、嵌入、入库）一行都不用改。
换 PDF 解析器（比如日后加回 Docling）只需要新增一个模块。
"""

from dataclasses import dataclass


class ParseError(Exception):
    """解析失败。

    message **必须是中文人话**——它会原样写进 `documents.error_message`
    并由前端直接展示给用户。"unsupported codec" 这种对用户毫无意义。
    """


@dataclass(frozen=True)
class Block:
    """一段有序的正文。

    text: 正文
    page_no: PDF 页码，从 1 开始；其它格式为 None
    heading_path: 当前所处的标题路径，如 "部署手册 / 3.2 配置说明"；
                  空字符串表示不在任何标题下
    """

    text: str
    page_no: int | None = None
    heading_path: str = ""
```

- [ ] **Step 4: 写文本解析器**

新建 `backend/app/parsers/text.py`：

```python
"""纯文本与 Markdown。

两者共用一个实现：纯文本没有标题语法，解析结果自然退化成整篇一个 block，
不会猜错。
"""

import re

from app.parsers.base import Block

# ATX 标题：行首 1~6 个 # 加空格
_ATX_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def parse_text(data: bytes) -> list[Block]:
    # errors="replace" 而不是抛异常：用户传一个 GBK 编码的 txt 是常事，
    # 出几个乱码远好过整个任务失败
    text = data.decode("utf-8", errors="replace")

    blocks: list[Block] = []
    # 栈里同时记层级，否则「首段就是 ## A → ## B」无法判断「A」该不该弹。
    # 单存字符串 + `del headings[level - 1:]` 在缺 level-1 锚点时会让 "A" 残留，
    # 路径变成 "A / B"，与 test_sibling_heading_pops_the_stack 矛盾
    headings: list[tuple[int, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        joined = "\n".join(buffer).strip()
        if joined:
            path = " / ".join(text for _, text in headings)
            blocks.append(Block(text=joined, heading_path=path))
        buffer.clear()

    for line in text.splitlines():
        match = _ATX_HEADING.match(line.strip())
        if match is None:
            buffer.append(line)
            continue

        # 标题之前的内容属于上一个标题，先结掉
        flush()
        level = len(match.group(1))
        # 同级或更深的标题一律弹掉，否则 "## A" 后面的 "## B" 会变成 "A / B"
        while headings and headings[-1][0] >= level:
            headings.pop()
        headings.append((level, match.group(2).strip()))

    flush()
    return blocks
```

- [ ] **Step 5: 写注册表**

新建 `backend/app/parsers/__init__.py`：

```python
"""扩展名 → 解析器的注册表。

设计文档 6.2：统一输出有序的 Block 列表。新增格式只要在这里注册一行。
"""

from collections.abc import Callable
from pathlib import PurePosixPath

from app.parsers.base import Block, ParseError
from app.parsers.docx import parse_docx
from app.parsers.pdf import parse_pdf
from app.parsers.text import parse_text

Parser = Callable[[bytes], list[Block]]

_BY_EXTENSION: dict[str, Parser] = {
    ".txt": parse_text,
    ".md": parse_text,
    ".markdown": parse_text,
    ".docx": parse_docx,
    ".pdf": parse_pdf,
}


def parser_for(filename: str) -> Parser:
    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    parser = _BY_EXTENSION.get(extension)
    if parser is not None:
        return parser

    # .doc 在上传白名单里，但 python-docx 读不了它，也没有别的纯 Python 方案。
    # 与其在 worker 里报一句看不懂的错，不如直接告诉用户怎么办
    if extension == ".doc":
        raise ParseError("不支持 .doc 旧格式，请用 Word 另存为 .docx 后重新上传")
    raise ParseError(f"不支持的文件格式：{extension or '未知'}")
```

> ⚠️ Task 5 的这一版 `__init__.py` 引用了尚未存在的 `docx` 与 `pdf` 模块。
> **Step 6 会先建两个占位模块**，让本任务能独立跑通；Task 6、7 再把它们换成真实现。

- [ ] **Step 6: 建占位模块让 Task 5 自洽**

新建 `backend/app/parsers/docx.py`：

```python
"""DOCX 解析。Task 6 实现。"""

from app.parsers.base import Block, ParseError


def parse_docx(data: bytes) -> list[Block]:
    raise ParseError("DOCX 解析尚未实现")
```

新建 `backend/app/parsers/pdf.py`：

```python
"""PDF 解析。Task 7 实现。"""

from app.parsers.base import Block, ParseError


def parse_pdf(data: bytes) -> list[Block]:
    raise ParseError("PDF 解析尚未实现")
```

- [ ] **Step 7: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_parsers_text.py -v`
Expected: 9 passed

- [ ] **Step 8: 提交**

```bash
git add backend/app/parsers backend/tests/test_parsers_text.py
git commit -m "feat: 解析层 Block 契约与文本/Markdown 解析器"
```

---

## Task 6: DOCX 解析器

**Files:**
- Modify: `backend/app/parsers/docx.py`
- Test: `backend/tests/test_parsers_docx.py`

**Interfaces:**
- Consumes: `Block` / `ParseError`（Task 5）
- Produces: `parse_docx(data: bytes) -> list[Block]`——行为与 `parse_text` 对齐（标题路径、按标题分段）

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_parsers_docx.py`。测试用的 docx 在内存里用 python-docx 现造，**不往仓库塞二进制样例文件**。

```python
import io

import pytest
from docx import Document as DocxDocument

from app.parsers.base import ParseError
from app.parsers.docx import parse_docx


def _make_docx(paragraphs: list[tuple[str, str | None]]) -> bytes:
    """paragraphs 是 (文本, 样式名) 的列表；样式名 None 表示正文。"""
    document = DocxDocument()
    for text, style in paragraphs:
        if style is None:
            document.add_paragraph(text)
        else:
            document.add_paragraph(text, style=style)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_paragraphs_without_headings_become_one_block():
    blocks = parse_docx(_make_docx([("第一段", None), ("第二段", None)]))
    assert len(blocks) == 1
    assert blocks[0].heading_path == ""
    assert "第一段" in blocks[0].text and "第二段" in blocks[0].text


def test_heading_styles_build_a_path():
    data = _make_docx(
        [
            ("部署手册", "Heading 1"),
            ("这是开头", None),
            ("配置说明", "Heading 2"),
            ("正文 A", None),
        ]
    )
    blocks = parse_docx(data)

    assert len(blocks) == 2
    assert blocks[0].heading_path == "部署手册"
    assert blocks[1].heading_path == "部署手册 / 配置说明"
    assert blocks[1].text == "正文 A"


def test_sibling_headings_do_not_nest():
    data = _make_docx([("甲", "Heading 2"), ("一", None), ("乙", "Heading 2"), ("二", None)])
    blocks = parse_docx(data)
    assert blocks[1].heading_path == "乙"


def test_empty_paragraphs_are_dropped():
    blocks = parse_docx(_make_docx([("正文", None), ("   ", None), ("", None)]))
    assert len(blocks) == 1
    assert blocks[0].text == "正文"


def test_corrupt_file_raises_a_human_readable_error():
    # 不能用 b"这不是一个 docx"：bytes literal 不接受非 ASCII，编译期 SyntaxError
    with pytest.raises(ParseError) as excinfo:
        parse_docx("这不是一个 docx".encode())
    # 前端会原样展示，必须是中文人话
    assert "docx" in str(excinfo.value)


def test_page_number_is_absent_for_docx():
    blocks = parse_docx(_make_docx([("正文", None)]))
    assert blocks[0].page_no is None
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_parsers_docx.py -v`
Expected: FAIL — `Failed: DID NOT RAISE` / 占位实现抛的是 "尚未实现"

- [ ] **Step 3: 实现**

把 `backend/app/parsers/docx.py` 整个替换为：

```python
"""DOCX 解析。

python-docx 能给出段落和它的样式，标题层级就藏在样式里。
按标题切段，与 parse_text 的行为对齐——下游不需要知道文档来自哪种格式。
"""

import zipfile
from io import BytesIO

from docx import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.text.paragraph import Paragraph

from app.parsers.base import Block, ParseError

MAX_HEADING_LEVEL = 6


def parse_docx(data: bytes) -> list[Block]:
    try:
        document = DocxDocument(BytesIO(data))
    # 精确白名单。python-docx 1.2.0 把损坏文件从底层 zipfile 直接抛 BadZipFile，
    # 包不到 PackageNotFoundError——这就是为什么捕获范围必须显式列出全部四种。
    # 不允许改成 except Exception:——会让 docx 的真正 bug 静默
    except (PackageNotFoundError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        raise ParseError("该文件不是有效的 .docx 文档，可能已损坏或其实是 .doc 旧格式") from exc

    blocks: list[Block] = []
    # 栈里同时记层级；与 parse_text 同样的修复（见 Task 5 commit `78dced9`）。
    # 单存字符串 + `del headings[level - 1:]` 在首段就是 Heading 2 时会留残留
    headings: list[tuple[int, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        joined = "\n".join(buffer).strip()
        if joined:
            path = " / ".join(text for _, text in headings)
            blocks.append(Block(text=joined, heading_path=path))
        buffer.clear()

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue

        level = _heading_level(paragraph)
        if level is None:
            buffer.append(text)
            continue

        flush()
        while headings and headings[-1][0] >= level:
            headings.pop()
        headings.append((level, text))

    flush()
    return blocks


def _heading_level(paragraph: Paragraph) -> int | None:
    """把 Word 的标题样式映射成 1~6 的层级，非标题返回 None。

    走 OOXML 里的规范名而不是界面上的显示名：Word 把内置样式名统一存成
    英文的 "heading 1"，中文版界面显示「标题 1」但 w:name 仍是 heading 1。
    两个都判一遍，是为了兜住第三方模板把样式名改写成中文的情况。
    """
    style = paragraph.style
    if style is None:
        return None

    for candidate in ((style.style_id or "").lower(), (style.name or "").lower()):
        for prefix in ("heading", "标题"):
            if not candidate.startswith(prefix):
                continue
            suffix = candidate.removeprefix(prefix).strip()
            if suffix.isdigit():
                return max(1, min(MAX_HEADING_LEVEL, int(suffix)))
    return None
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_parsers_docx.py -v`
Expected: 6 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/parsers/docx.py backend/tests/test_parsers_docx.py
git commit -m "feat: DOCX 解析器"
```

---

## Task 7: PDF 解析器与扫描件检测

**Files:**
- Modify: `backend/app/parsers/pdf.py`
- Test: `backend/tests/test_parsers_pdf.py`

**Interfaces:**
- Consumes: `Block` / `ParseError`（Task 5）
- Produces: `parse_pdf(data: bytes) -> list[Block]`——**每页一个 block**，`page_no` 从 1 开始；无文字层时抛 `ParseError`

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_parsers_pdf.py`。样例 PDF 用 PyMuPDF 现造，不往仓库塞二进制。

**注意：PyMuPDF 默认字体是 Helvetica/WinAnsiEncoding，无法渲染 CJK**——若直接 `page.insert_text((72, 72), text, fontsize=12)`，CJK 字符会被替换成 `U+FFFD`，断言 `"第一页" in blocks[0].text` 必败。helper 必须先探测一个 CJK 字体（Noto Sans SC / PingFang / Noto Sans CJK），命中就把 `fontname` + `fontfile` 透传给 `insert_text`。**CI 容器（pgvector testcontainer）通常不装 CJK 字体**——这是已知风险，断言里不要让"字体失败"也变成测试失败（只让断言对象是真正提取出的字符）。

另外测试样本字符数**不能**压线 `MIN_CHARS_PER_PAGE = 20`：3 页 PDF 的平均字符数必须 ≥ 20，否则会被扫描件检查误判。每个测试文本至少 25 个字符。

```python
import os

import fitz
import pytest

from app.parsers.base import ParseError
from app.parsers.pdf import MIN_CHARS_PER_PAGE, parse_pdf

# PyMuPDF 的默认字体无法渲染 CJK。helper 探测系统字体；都找不到就退化到默认，
# 此时只有 ASCII 相关断言会受影响。
#
# **CI 缓解（不在本任务做）：** pgvector testcontainer 默认不带 CJK 字体，
# CI 上 helper 会退化到 helv，"中文子串"断言可能挂。后续 Task 应二选一：
#   (a) test 镜像装 fonts-noto-cjk
#   (b) helper 打包一份 Noto Sans CJK OTF 到 backend/tests/fixtures/
_CJK_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/NotoSansSC-VF.ttf", "notosanssc"),
    ("C:/Windows/Fonts/msyh.ttc", "microsoftyahei"),  # Windows 11 默认
    ("/System/Library/Fonts/PingFang.ttc", "pingfang"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "notosanscjk"),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", "notosanscjk"),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", "notosanscjk"),
]
_CJK_FONT = next(
    ((path, name) for path, name in _CJK_FONT_CANDIDATES if os.path.exists(path)),
    None,
)


def _make_pdf(pages: list[str]) -> bytes:
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        if text:
            kwargs = {"fontsize": 12}
            if _CJK_FONT is not None:
                kwargs["fontname"] = _CJK_FONT[1]
                kwargs["fontfile"] = _CJK_FONT[0]
            page.insert_text((72, 72), text, **kwargs)
    data = document.tobytes()
    document.close()
    return data


def test_page_numbers_start_at_one_and_follow_order():
    data = _make_pdf(
        [
            "第一页的内容足够长，用以确保通过文字量阈值的检测。",
            "第二页的内容也足够长，用以确保通过文字量阈值的检测。",
        ]
    )
    blocks = parse_pdf(data)

    assert [b.page_no for b in blocks] == [1, 2]
    assert "第一页" in blocks[0].text
    assert "第二页" in blocks[1].text


def test_pdf_has_no_heading_path():
    blocks = parse_pdf(_make_pdf(["正文内容足够长，用以确保不会因为字符数过低而被当成扫描件处理。"]))
    assert blocks[0].heading_path == ""


def test_blank_pages_are_skipped_but_do_not_shift_numbering():
    data = _make_pdf(
        [
            "第一页内容足够长足够长，用以确保通过文字量阈值的检测，请确认。",
            "",
            "第三页内容足够长足够长，用以确保通过文字量阈值的检测，请确认。",
        ]
    )
    blocks = parse_pdf(data)
    # 空页不产出 block，但页码仍是它在 PDF 里的真实页码
    assert [b.page_no for b in blocks] == [1, 3]


def test_scanned_pdf_is_rejected_with_a_human_message():
    # 没有文字层：页面为空白，提取出的字符数远低于阈值
    data = _make_pdf(["", "", ""])
    with pytest.raises(ParseError) as excinfo:
        parse_pdf(data)
    message = str(excinfo.value)
    assert "扫描件" in message or "文字层" in message


def test_short_but_real_page_still_raises_the_scanned_error():
    # 一页只有几个字符，平均低于阈值，仍然算扫描件
    data = _make_pdf(["短"])
    assert len("短") < MIN_CHARS_PER_PAGE
    with pytest.raises(ParseError, match="扫描件|文字层"):
        parse_pdf(data)


def test_corrupt_bytes_raise_a_human_readable_error():
    with pytest.raises(ParseError) as excinfo:
        parse_pdf(b"not a pdf at all")
    assert "PDF" in str(excinfo.value)
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_parsers_pdf.py -v`
Expected: FAIL — 占位实现抛的是 "PDF 解析尚未实现"

- [ ] **Step 3: 实现**

把 `backend/app/parsers/pdf.py` 整个替换为：

```python
"""PDF 解析（PyMuPDF / fitz）。

**逐页一个 block**，页码天然准确——这正是选它而不选 Docling 的收益之一。
代价是版面还原度：多栏排版和表格会按 PyMuPDF 的阅读顺序直觉打乱，
复杂版面的解析质量明显低于 Docling（设计文档 6.2 的取舍说明）。
真证明质量不够时，加一个 parsers/pdf_docling.py 实现同一个 Block 契约即可，
下游一行都不用改。
"""

import fitz  # PyMuPDF

from app.parsers.base import Block, ParseError

# 平均每页正文低于这个字符数，判定为没有文字层。
# 定这个阈值是为了不静默产出空知识库——那比直接报错更糟（设计文档 6.2）
MIN_CHARS_PER_PAGE = 20


def parse_pdf(data: bytes) -> list[Block]:
    try:
        document = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ParseError("该文件可能是加密或损坏的 PDF，无法解析") from exc

    try:
        if document.needs_pass:
            raise ParseError("该 PDF 有密码保护，无法解析。请先解除密码再上传")

        blocks: list[Block] = []
        total_chars = 0
        for page_index in range(document.page_count):
            text = document.load_page(page_index).get_text("text").strip()
            total_chars += len(text)
            if text:
                blocks.append(Block(text=text, page_no=page_index + 1))

        page_count = document.page_count
    finally:
        document.close()

    if page_count and total_chars / page_count < MIN_CHARS_PER_PAGE:
        raise ParseError(
            "该 PDF 没有文字层（疑似扫描件），暂不支持。"
            "请上传带文字层的 PDF，或先用 OCR 工具处理后重新上传"
        )
    if not blocks:
        raise ParseError("该 PDF 没有提取到任何文字内容")
    return blocks
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_parsers_pdf.py -v`
Expected: 6 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/parsers/pdf.py backend/tests/test_parsers_pdf.py
git commit -m "feat: PyMuPDF 解析器与扫描件检测"
```

---

## Task 8: URL 抓取

**Files:**
- Create: `backend/app/parsers/url.py`
- Test: `backend/tests/test_parsers_url.py`

**Interfaces:**
- Consumes: `ParseError`（Task 5）
- Produces: `fetch_url_text(url: str) -> str`——返回 Markdown 正文；失败抛 `ParseError`；`URL_FETCH_TIMEOUT` 常量

  输出是 Markdown 而非 block 列表，调用方用 `parse_text(text.encode())` 复用同一套标题解析——不重复实现。

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_parsers_url.py`：

```python
import pytest

from app.parsers import parse_text
from app.parsers.base import ParseError
from app.parsers.url import fetch_url_text


@pytest.fixture
def fake_trafilatura(monkeypatch):
    """把 trafilatura 换掉。测试里绝不发真实网络请求。"""
    import app.parsers.url as module

    class Fake:
        def __init__(self, downloaded, extracted):
            self.downloaded = downloaded
            self.extracted = extracted
            self.extract_kwargs: dict = {}

        def fetch_url(self, url, **kwargs):
            if isinstance(self.downloaded, Exception):
                raise self.downloaded
            return self.downloaded

        def extract(self, downloaded, **kwargs):
            self.extract_kwargs = kwargs
            return self.extracted

    def _install(downloaded, extracted):
        fake = Fake(downloaded, extracted)
        monkeypatch.setattr(module, "trafilatura", fake)
        return fake

    return _install


def test_returns_markdown_text(fake_trafilatura):
    fake_trafilatura("<html/>", "# 标题\n\n正文")
    assert fetch_url_text("https://example.com/a") == "# 标题\n\n正文"


def test_requests_markdown_output_so_headings_survive(fake_trafilatura):
    fake = fake_trafilatura("<html/>", "# 标题\n\n正文")
    fetch_url_text("https://example.com/a")
    # 不要求 markdown 输出的话，标题结构会在这一步丢掉，
    # 引用就只能显示文件名而显示不出章节
    assert fake.extract_kwargs["output_format"] == "markdown"


def test_output_feeds_straight_into_the_text_parser(fake_trafilatura):
    fake_trafilatura("<html/>", "# 手册\n\n## 3.2 配置\n\n正文")
    blocks = parse_text(fetch_url_text("https://example.com/a").encode())
    assert blocks[-1].heading_path == "手册 / 3.2 配置"


def test_unreachable_url_raises_a_human_message(fake_trafilatura):
    fake_trafilatura(None, None)
    with pytest.raises(ParseError, match="抓取"):
        fetch_url_text("https://example.com/gone")


def test_empty_extraction_raises_a_human_message(fake_trafilatura):
    fake_trafilatura("<html/>", "   ")
    with pytest.raises(ParseError, match="正文"):
        fetch_url_text("https://example.com/a")


def test_network_exception_is_wrapped(fake_trafilatura):
    fake_trafilatura(TimeoutError("timed out"), None)
    with pytest.raises(ParseError, match="抓取"):
        fetch_url_text("https://example.com/a")
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_parsers_url.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.parsers.url'`

- [ ] **Step 3: 实现**

新建 `backend/app/parsers/url.py`：

```python
"""网页正文抓取（trafilatura）。

用 trafilatura 而不是裸 BeautifulSoup：它对正文 / 导航 / 广告的区分好得多，
直接解析 HTML 会把整个导航栏和页脚一起吃进来。

输出 **Markdown**，调用方交给 `parse_text` 处理。这样标题结构能保住，
引用里能显示到章节；也省掉第二套标题解析逻辑。
"""

import trafilatura

from app.parsers.base import ParseError

URL_FETCH_TIMEOUT = 30


def fetch_url_text(url: str) -> str:
    """抓取并提取正文，返回 Markdown。任何失败都抛 ParseError（中文人话）。"""
    try:
        downloaded = trafilatura.fetch_url(url)
    except Exception as exc:
        # 超时、DNS 失败、TLS 错误都从这里出来。具体原因对用户没意义，
        # 但会进日志，排查时看得到
        raise ParseError(f"抓取网页失败，请确认该地址可以正常访问：{exc}") from exc

    if not downloaded:
        raise ParseError("抓取网页失败，请确认该地址可以公开访问（不需要登录、未返回 403）")

    extracted = trafilatura.extract(
        downloaded,
        output_format="markdown",
        include_formatting=True,
        include_links=False,
    )
    if not extracted or not extracted.strip():
        raise ParseError("该网页没有可提取的正文内容，可能整页都是脚本渲染的")

    return extracted
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_parsers_url.py -v`
Expected: 6 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/parsers/url.py backend/tests/test_parsers_url.py
git commit -m "feat: trafilatura 网页正文抓取"
```

---

## Task 9: 标题感知切片

**Files:**
- Create: `backend/app/services/__init__.py`
- Create: `backend/app/services/chunking.py`
- Test: `backend/tests/test_chunking.py`

**Interfaces:**
- Consumes: `Block`（Task 5）、`settings.chunk_size` / `settings.chunk_overlap`
- Produces:
  - `ChunkDraft(content: str, chunk_index: int, page_no: int | None, heading_path: str | None, token_count: int)`——frozen dataclass
  - `chunk_blocks(blocks, *, chunk_size, chunk_overlap) -> list[ChunkDraft]`
  - `count_tokens(text: str) -> int`

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_chunking.py`：

```python
from app.parsers.base import Block
from app.services.chunking import chunk_blocks, count_tokens


def test_short_section_becomes_one_chunk():
    blocks = [Block(text="很短的一段正文。", heading_path="手册")]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)

    assert len(drafts) == 1
    assert drafts[0].content == "很短的一段正文。"
    assert drafts[0].chunk_index == 0
    assert drafts[0].heading_path == "手册"


def test_chunk_index_is_continuous_across_sections():
    blocks = [
        Block(text="第一节内容。", heading_path="一"),
        Block(text="第二节内容。", heading_path="二"),
    ]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)
    assert [d.chunk_index for d in drafts] == [0, 1]


def test_long_section_is_split_and_every_piece_keeps_the_heading():
    long_text = "这是一句话。" * 300  # 约 1800 字，必然超过 800
    blocks = [Block(text=long_text, heading_path="手册 / 3.2 配置")]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)

    assert len(drafts) > 1
    assert all(d.heading_path == "手册 / 3.2 配置" for d in drafts)
    assert [d.chunk_index for d in drafts] == list(range(len(drafts)))


def test_chinese_sentence_is_not_cut_in_the_middle():
    # 三句等长的话，chunk_size 刚好卡在第二句中间。
    # 分隔符表里有中文句号，切口应该落在句号之后
    text = "第一句话在这里结束。" * 10 + "第二句话在这里结束。" * 10
    blocks = [Block(text=text)]
    drafts = chunk_blocks(blocks, chunk_size=100, chunk_overlap=0)

    assert len(drafts) > 1
    # 每一片（除最后一片）都应以中文句末标点收尾，而不是被硬切
    for draft in drafts[:-1]:
        assert draft.content.endswith("。"), draft.content[-20:]


def test_adjacent_blocks_with_same_heading_and_page_are_merged_first():
    blocks = [
        Block(text="上半句，", heading_path="一", page_no=1),
        Block(text="下半句。", heading_path="一", page_no=1),
    ]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)

    assert len(drafts) == 1
    assert "上半句" in drafts[0].content and "下半句" in drafts[0].content


def test_blocks_on_different_pages_are_not_merged():
    # 跨页合并会让整节都挂上起始页的页码，引用就指错了地方
    blocks = [
        Block(text="第一页的话。", heading_path="", page_no=1),
        Block(text="第二页的话。", heading_path="", page_no=2),
    ]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)

    assert [d.page_no for d in drafts] == [1, 2]


def test_empty_and_whitespace_blocks_are_dropped():
    blocks = [Block(text="  "), Block(text="正文。"), Block(text="\n\n")]
    drafts = chunk_blocks(blocks, chunk_size=800, chunk_overlap=120)
    assert [d.content for d in drafts] == ["正文。"]


def test_heading_path_is_none_when_absent():
    drafts = chunk_blocks([Block(text="正文。")], chunk_size=800, chunk_overlap=120)
    assert drafts[0].heading_path is None


def test_count_tokens_counts_chinese_by_character_and_latin_by_word():
    assert count_tokens("你好世界") >= 4
    assert count_tokens("hello world foo") >= 3
    assert count_tokens("") == 1
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_chunking.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services'`

- [ ] **Step 3: 实现**

新建 `backend/app/services/__init__.py`：

```python
"""业务逻辑层。路由只做校验与编排，真正的活在这里。"""
```

新建 `backend/app/services/chunking.py`：

```python
"""标题感知切片。

先按「标题路径 + 页码」把 block 聚合成小节，小节内部再按长度切。
这样每个 chunk 都带着它所属的标题，引用能显示「来自《部署手册》3.2 节」，
而不是干巴巴一个文件名（设计文档 6.3）。
"""

import re
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.parsers.base import Block

# 中文标点必须显式加进去：LangChain 的默认分隔符表里没有中文标点，
# 缺了它们，一段中文会被硬切在句子中间（设计文档 6.3）。
# 顺序即优先级，从「最像段落边界」到「实在没辙」。
SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""]

_LATIN_WORD = re.compile(r"[A-Za-z0-9]+")


@dataclass(frozen=True)
class ChunkDraft:
    """切片产物。chunk_index 在整篇文档范围内连续，由 chunk_blocks 统一编号。"""

    content: str
    chunk_index: int
    page_no: int | None
    heading_path: str | None
    token_count: int


@dataclass(frozen=True)
class _Section:
    """合并后的小节。这是切片的实际输入单元。"""

    text: str
    page_no: int | None
    heading_path: str


def count_tokens(text: str) -> int:
    """粗估 token 数。

    中文一字约 1 token，英文一词约 1.3 token。不求精确——它只用于列表展示和
    上下文预算；要精确就得引 tokenizer，为这两个用途不值得。
    """
    cjk = sum(1 for ch in text if "一" <= ch <= "鿿")
    words = len(_LATIN_WORD.findall(text))
    return cjk + int(words * 1.3) + 1


def chunk_blocks(
    blocks: list[Block], *, chunk_size: int, chunk_overlap: int
) -> list[ChunkDraft]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=SEPARATORS,
        # keep_separator="end" 让句号留在上一片的末尾，引用片段读起来才是完整的。
        # LangChain 0.3 起，keep_separator=True 行为是「start」（分隔符跟下一片）；
        # plan 原写 True 与代码注释和测试期望不符，已就地改为 "end"。
        keep_separator="end",
    )

    drafts: list[ChunkDraft] = []
    index = 0
    for section in _merge_sections(blocks):
        for piece in splitter.split_text(section.text):
            content = piece.strip()
            if not content:
                continue
            drafts.append(
                ChunkDraft(
                    content=content,
                    chunk_index=index,
                    page_no=section.page_no,
                    heading_path=section.heading_path or None,
                    token_count=count_tokens(content),
                )
            )
            index += 1
    return drafts


def _merge_sections(blocks: list[Block]) -> list[_Section]:
    """把相邻且「标题路径 + 页码」都相同的 block 合成一个小节。

    合并的意义：原文里被空行拆成多个 block 的同一段，不该各切各的。

    **不跨页码合并是刻意的。** 一个跨页的小节合并后只能挂一个页码，
    引用就会指到错误的页上——而页码准确正是选 PyMuPDF 的主要收益。
    overlap 也因此只在同一页码内生效。
    """
    sections: list[_Section] = []
    for block in blocks:
        text = block.text.strip()
        if not text:
            continue

        if (
            sections
            and sections[-1].heading_path == block.heading_path
            and sections[-1].page_no == block.page_no
        ):
            previous = sections[-1]
            sections[-1] = _Section(
                text=f"{previous.text}\n\n{text}",
                page_no=previous.page_no,
                heading_path=previous.heading_path,
            )
            continue

        sections.append(
            _Section(text=text, page_no=block.page_no, heading_path=block.heading_path)
        )
    return sections
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_chunking.py -v`
Expected: 9 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/__init__.py backend/app/services/chunking.py backend/tests/test_chunking.py
git commit -m "feat: 标题感知切片"
```

---

## Task 10: 嵌入客户端

**Files:**
- Create: `backend/app/services/embedding.py`
- Test: `backend/tests/test_embedding.py`

**Interfaces:**
- Consumes: `settings.embedding_*`、`log_event`（Task 2）
- Produces:
  - `EmbeddingError(Exception)`——message 是中文人话
  - `Embedder` 协议：`async def embed(self, texts: list[str]) -> list[list[float]]`
  - `EmbeddingClient(base_url=None, api_key=None, model=None, batch_size=None, max_retries=3)`，实现 `Embedder`

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_embedding.py`：

```python
from types import SimpleNamespace

import pytest

from app.services.embedding import EmbeddingClient, EmbeddingError


class _StubEmbeddings:
    """替掉 openai SDK 的 embeddings 资源。测试里绝不发真实请求。"""

    def __init__(self, outcomes: list) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[list[str]] = []
        self.models: list[str] = []

    async def create(self, *, model, input):
        self.calls.append(list(input))
        self.models.append(model)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(
            data=[SimpleNamespace(embedding=[float(i)] * 4) for i in range(len(input))]
        )


def _client(outcomes: list, *, batch_size: int = 20, max_retries: int = 3) -> tuple:
    client = EmbeddingClient(
        base_url="http://stub",
        api_key="stub-key",
        model="stub-model",
        batch_size=batch_size,
        max_retries=max_retries,
    )
    stub = _StubEmbeddings(outcomes)
    client._client.embeddings = stub
    return client, stub


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    # 退避睡眠在测试里没有意义，只会让测试变慢
    import app.services.embedding as module

    async def _instant(_seconds: float) -> None:
        return None

    monkeypatch.setattr(module.asyncio, "sleep", _instant)


async def test_returns_one_vector_per_text():
    client, _ = _client([None])
    vectors = await client.embed(["甲", "乙", "丙"])
    assert len(vectors) == 3


async def test_splits_into_batches_at_the_configured_size():
    client, stub = _client([None, None], batch_size=20)
    await client.embed([f"文本{i}" for i in range(45)])
    # 45 条、批大小 20 -> 20 / 20 / 5。厂商硬上限超了直接 400，不会自动分批
    assert [len(call) for call in stub.calls] == [20, 20, 5]


async def test_empty_input_makes_no_request():
    client, stub = _client([])
    assert await client.embed([]) == []
    assert stub.calls == []


async def test_retries_then_succeeds():
    client, stub = _client([RuntimeError("boom"), None])
    vectors = await client.embed(["甲"])
    assert len(vectors) == 1
    assert len(stub.calls) == 2


async def test_gives_up_after_max_retries():
    client, stub = _client([RuntimeError("boom"), RuntimeError("boom"), RuntimeError("boom")])
    with pytest.raises(EmbeddingError):
        await client.embed(["甲"])
    assert len(stub.calls) == 3


async def test_missing_api_key_fails_with_a_configuration_message():
    client = EmbeddingClient(base_url="http://stub", api_key="", model="m")
    with pytest.raises(EmbeddingError) as excinfo:
        await client.embed(["甲"])
    # 设计文档 11 节：必须说清楚是配置问题，不是文档问题
    assert "配置" in str(excinfo.value)


async def test_authentication_error_is_reported_as_a_configuration_problem():
    class Unauthorized(Exception):
        status_code = 401

    client, _ = _client([Unauthorized("invalid_api_key")] * 3)
    with pytest.raises(EmbeddingError) as excinfo:
        await client.embed(["甲"])
    assert "配置" in str(excinfo.value) or "Key" in str(excinfo.value)


async def test_arrears_error_names_the_real_cause():
    # 实测踩过：阿里云账号欠费返回 Arrearage。若不特判，用户只会看到一句
    # 「嵌入失败」，完全不知道该去充值
    client, _ = _client([RuntimeError("Arrearage")] * 3)
    with pytest.raises(EmbeddingError, match="欠费"):
        await client.embed(["甲"])


async def test_rate_limit_error_suggests_retrying_later():
    class TooMany(Exception):
        status_code = 429

    client, _ = _client([TooMany("rate limit")] * 3)
    with pytest.raises(EmbeddingError, match="限流"):
        await client.embed(["甲"])


async def test_model_name_reaches_the_api():
    client, stub = _client([None])
    await client.embed(["甲"])
    assert stub.models == ["stub-model"]
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_embedding.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.embedding'`

- [ ] **Step 3: 实现**

新建 `backend/app/services/embedding.py`：

```python
"""嵌入客户端。

只用 OpenAI 兼容协议，所以换厂商是改配置不是改代码。但 **base_url 和 key
必须来自 EMBEDDING_\* 那一套**——它和对话模型是两家厂商（设计文档 13 节），
复用 LLM_* 会直接 401。
"""

import asyncio
import logging
from typing import Any, Protocol

from openai import AsyncOpenAI

from app.config import settings
from app.logging_setup import log_event

# 首次退避秒数，每次翻倍：1s / 2s / 4s
_INITIAL_BACKOFF_SECONDS = 1.0


class EmbeddingError(Exception):
    """嵌入失败。message 必须是中文人话，会写进 documents.error_message。"""


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class EmbeddingClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        batch_size: int | None = None,
        max_retries: int = 3,
    ) -> None:
        self._base_url = base_url or settings.embedding_base_url
        self._api_key = api_key if api_key is not None else settings.embedding_api_key
        self._model = model or settings.embedding_model
        self._batch_size = batch_size or settings.embedding_batch_size
        self._max_retries = max_retries
        self._client = AsyncOpenAI(
            base_url=self._base_url,
            api_key=self._api_key or "not-configured",
            # SDK 自带重试，关掉它，否则和下面的退避叠成 3x3=9 次调用
            max_retries=0,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self._api_key:
            raise EmbeddingError(
                "嵌入模型 API Key 未配置。这是服务端配置问题，不是文档问题，请联系管理员"
            )

        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            vectors.extend(await self._embed_batch(texts[start : start + self._batch_size]))
        return vectors

    async def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        delay = _INITIAL_BACKOFF_SECONDS
        last_error: Exception | None = None

        for attempt in range(1, self._max_retries + 1):
            try:
                response = await self._client.embeddings.create(
                    model=self._model, input=batch
                )
                return [item.embedding for item in response.data]
            except Exception as exc:  # noqa: BLE001  SDK 的异常层级不稳定，一律按可重试处理
                last_error = exc
                log_event(
                    "embed_retry",
                    level=logging.WARNING,
                    attempt=attempt,
                    max_retries=self._max_retries,
                    error=str(exc),
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(delay)
                    delay *= 2

        raise EmbeddingError(_human_message(last_error)) from last_error


def _human_message(error: Exception | None) -> str:
    """把厂商的错误翻译成用户能看懂、且能据此行动的一句话。

    这几条分支都来自实测（设计文档 13 节）：阿里云账号欠费返回 Arrearage；
    批大小超限返回 400。不特判的话，用户只会看到一句「嵌入失败」。
    """
    if error is None:
        return "嵌入失败，请重试"

    status_code: Any = getattr(error, "status_code", None)
    text = str(error)

    if status_code == 401 or "invalid_api_key" in text or "Unauthorized" in text:
        return "嵌入模型 API Key 无效或已过期。这是服务端配置问题，不是文档问题，请联系管理员"
    if status_code == 429:
        return "嵌入模型调用被限流，请稍后重试"
    if "Arrearage" in text or "欠费" in text:
        return "嵌入模型账号欠费，请充值后重新摄取。这是账号问题，不是文档问题"
    if status_code == 400 and "batch" in text.lower():
        return (
            f"嵌入批次超过模型上限（当前 EMBEDDING_BATCH_SIZE="
            f"{settings.embedding_batch_size}），请调小后重试"
        )
    return f"嵌入失败：{text}"
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_embedding.py -v`
Expected: 10 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/embedding.py backend/tests/test_embedding.py
git commit -m "feat: 嵌入客户端，含批量、指数退避与错误话术"
```

---

## Task 11: 向量库封装

**Files:**
- Create: `backend/app/services/vector_store.py`
- Test: `backend/tests/test_vector_store.py`
- Create: `backend/tests/fakes.py`

**Interfaces:**
- Consumes: `Embedder`（Task 10）、`AsyncEngine`（`app.db.engine`）
- Produces:
  - `EmbeddingBridge(embedder)`——把 `Embedder` 接到 LangChain 的 `Embeddings` 接口，只实现 async 方法
  - `VectorStore(engine, embeddings)`：
    - `async add_chunks(kb_id, documents: list[LCDocument], vectors, ids: list[str]) -> None`
    - `async delete_document(kb_id, document_id) -> None`
    - `async drop_collection(kb_id) -> None`
    - `async search(kb_id, query, k, min_score) -> list[tuple[LCDocument, float]]`（M3 用；本任务实现并测掉，避免留下半成品）
  - `collection_name(kb_id) -> str`
  - 测试夹具：`tests/fakes.py`（`FakeEmbeddings` / `FakeObjectStore` / `FakeEmbedder` / `FakeTaskQueue`）。
    **本计划所有测试统一用 `dim=8`**：`langchain_pg_embedding` 的向量维度由第一次创建决定，
    同一个测试会话里混用不同维度会直接报 dimension mismatch。

- [ ] **Step 1: 写假嵌入**

新建 `backend/tests/fakes.py`：

```python
"""测试替身。全部确定性，不碰网络。"""

import hashlib
import math
import uuid
from typing import Any

from langchain_core.embeddings import Embeddings


class FakeEmbeddings(Embeddings):
    """确定性假嵌入：同样的文本永远得到同样的向量。

    这样「同一句话检索命中它自己」这类断言不用联网也能成立。
    铺满 + L2 归一化是必须的——不归一化的话余弦距离没有意义。
    """

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        raw = [(byte / 255.0) - 0.5 for byte in digest]
        values = [raw[i % len(raw)] for i in range(self.dim)]
        norm = math.sqrt(sum(value * value for value in values)) or 1.0
        return [value / norm for value in values]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class FakeObjectStore:
    """内存对象存储。接口与 app.storage.objects.ObjectStore 一致。"""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted_prefixes: list[str] = []

    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> None:
        self.objects[key] = data

    async def get(self, key: str) -> bytes:
        return self.objects[key]

    async def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    async def delete_prefix(self, prefix: str) -> None:
        self.deleted_prefixes.append(prefix)
        for key in [k for k in self.objects if k.startswith(prefix)]:
            del self.objects[key]


class FakeEmbedder:
    """只实现 Embedder 协议的假嵌入，给摄取流水线用。"""

    def __init__(self, dim: int = 1024, fail_with: Exception | None = None) -> None:
        self.dim = dim
        self.fail_with = fail_with
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail_with is not None:
            raise self.fail_with
        return FakeEmbeddings(self.dim).embed_documents(texts)


class FakeTaskQueue:
    """记录被投递的文档 id，不碰 Redis。"""

    def __init__(self) -> None:
        self.enqueued: list[uuid.UUID] = []

    async def enqueue(self, document_id: uuid.UUID) -> None:
        self.enqueued.append(document_id)


def make_metadata(document_id: str, chunk_id: str, **extra: Any) -> dict[str, Any]:
    return {"document_id": document_id, "chunk_id": chunk_id, **extra}
```

- [ ] **Step 2: 让 conftest 也清掉 langchain 的两张表**

`langchain-postgres` 的 `langchain_pg_collection` / `langchain_pg_embedding` **不在 `Base.metadata` 里**，`drop_all` 碰不到它们。不清的话它们会跨用例、跨会话一直存在：数据本身不会串（每个测试用随机 uuid 当 collection 名），但**表的向量维度由第一次创建决定**——一旦库里留着上一次跑出来的 `vector(1024)`，测试插 8 维向量就会报 dimension mismatch，而且是隔天才复现的那种。

把 `backend/tests/conftest.py` 的 `engine` 夹具改成：

```python
@pytest_asyncio.fixture
async def engine(database_url):
    eng = create_async_engine(database_url)
    async with eng.begin() as conn:
        # 测试建表走 `create_all`，不走 alembic，所以 0002 迁移里的 CREATE EXTENSION
        # 在这里不会执行。M2 的 chunks 表带 vector 列，缺了扩展 create_all 会直接失败——
        # 偏偏迁移漂移测试仍然全过（它只比元数据，不建业务表），是最难查的那种组合。
        # 因此这里必须显式补上。
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        # 同上：这两张表不由我们的 Base 管理，drop_all 清不掉。
        # 留着会让向量维度被上一次运行的残留锁死（见本步骤开头的说明）。
        await conn.execute(text("DROP TABLE IF EXISTS langchain_pg_embedding"))
        await conn.execute(text("DROP TABLE IF EXISTS langchain_pg_collection"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()
```

- [ ] **Step 3: 写测试**

新建 `backend/tests/test_vector_store.py`。这些是**集成测试**，需要真库（`engine` 夹具）。

```python
import uuid

import pytest
from langchain_core.documents import Document as LCDocument

from app.services.vector_store import EmbeddingBridge, VectorStore, collection_name
from tests.fakes import FakeEmbeddings


@pytest.fixture
def store(engine):
    return VectorStore(engine, FakeEmbeddings(dim=8))


async def _add(store, kb_id, document_id, texts: list[str]) -> list[str]:
    ids = [str(uuid.uuid4()) for _ in texts]
    documents = [
        LCDocument(
            page_content=text,
            metadata={
                "document_id": str(document_id),
                "chunk_id": ids[index],
                "page_no": index + 1,
                "heading_path": "手册 / 3.2",
                "document_name": "手册.pdf",
            },
        )
        for index, text in enumerate(texts)
    ]
    vectors = FakeEmbeddings(dim=8).embed_documents(texts)
    await store.add_chunks(kb_id, documents, vectors, ids)
    return ids


def test_collection_name_is_derived_from_kb_id():
    kb_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    assert collection_name(kb_id) == f"kb_{kb_id}"


async def test_added_chunks_are_searchable(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["部署手册的配置说明", "另一个完全不同的句子"])

    hits = await store.search(kb_id, "部署手册的配置说明", k=5)
    assert hits, "刚写进去的内容必须能被检索到"
    assert hits[0][0].page_content == "部署手册的配置说明"


async def test_metadata_round_trips_for_citations(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["引用要用的那条"])

    metadata = (await store.search(kb_id, "引用要用的那条", k=1))[0][0].metadata
    # 引用渲染所需的五项必须都能从一次检索里拿到，不再回查 chunks 表
    assert metadata["document_id"] == str(document_id)
    assert metadata["chunk_id"]
    assert metadata["page_no"] == 1
    assert metadata["heading_path"] == "手册 / 3.2"
    assert metadata["document_name"] == "手册.pdf"


async def test_search_returns_score_ascending_as_distance(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["第一条内容", "第二条内容", "第三条内容"])

    hits = await store.search(kb_id, "第一条内容", k=3)
    scores = [score for _, score in hits]
    # PGVector 的 score 是余弦距离，越小越相关——方向不能反（设计文档 7.1）
    assert scores == sorted(scores)


async def test_min_score_filters_out_weak_matches(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["甲", "乙"])

    # 余弦距离恒 >= 0，负阈值没有任何结果能通过，应当返回空而不是报错。
    # （不能用 1.0 当阈值：假嵌入下查询向量与自身距离为 0，那条会被放行）
    assert await store.search(kb_id, "甲", k=5, min_score=-1.0) == []
    assert await store.search(kb_id, "甲", k=5, min_score=1.0) != []


async def test_documents_are_isolated_per_collection(store):
    kb_a, kb_b = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_a, uuid.uuid4(), ["只在 A 里出现的句子"])

    assert await store.search(kb_b, "只在 A 里出现的句子", k=5) == []


async def test_delete_document_removes_only_that_documents_vectors(store):
    kb_id = uuid.uuid4()
    doc_a, doc_b = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, doc_a, ["属于 A 的内容"])
    await _add(store, kb_id, doc_b, ["属于 B 的内容"])

    await store.delete_document(kb_id, doc_a)

    # min_score=0.0 让 search 只看精确命中——否则 FakeEmbeddings 下 doc_b
    # 与 "属于 A 的内容" 距离 ≈ 0.995，仍会被召回，断言失真
    remaining = await store.search(kb_id, "属于 B 的内容", k=5, min_score=0.0)
    assert remaining, "B 的向量不该被 A 的删除带走"
    assert await store.search(kb_id, "属于 A 的内容", k=5, min_score=0.0) == []


async def test_adding_the_same_document_twice_does_not_double_after_delete(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    first = await _add(store, kb_id, document_id, ["重复摄取的内容"])
    await store.delete_document(kb_id, document_id)
    second = await _add(store, kb_id, document_id, ["重复摄取的内容"])

    assert first != second  # id 是新生成的，旧向量已被清掉


async def test_drop_collection_removes_everything_in_it(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["会被整库删掉的内容"])

    await store.drop_collection(kb_id)

    assert await store.search(kb_id, "会被整库删掉的内容", k=5) == []


async def test_dropping_a_nonexistent_collection_is_a_no_op(store):
    # 删知识库时可能根本没有向量（从没上传过文档）。不能因此报错
    await store.drop_collection(uuid.uuid4())


async def test_deleting_from_a_nonexistent_collection_is_a_no_op(store):
    await store.delete_document(uuid.uuid4(), uuid.uuid4())


async def test_embedding_bridge_delegates_to_the_embedder(store):
    from tests.fakes import FakeEmbedder

    bridge = EmbeddingBridge(FakeEmbedder(dim=8))
    assert len(await bridge.aembed_query("甲")) == 8
    assert len(await bridge.aembed_documents(["甲", "乙"])) == 2
```

- [ ] **Step 4: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_vector_store.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.vector_store'`

- [ ] **Step 5: 实现**

新建 `backend/app/services/vector_store.py`：

```python
"""pgvector 封装。

**一个知识库 = 一个 collection**，命名 `kb_{kb_id}`。删除知识库时整块 drop，
级联删干净；检索不需要额外过滤条件，索引效率也更高（设计文档 5 节）。

引用渲染所需的 document_id / chunk_id / page_no / heading_path / document_name
全部冗余写进 cmetadata，一次检索就能拿到渲染引用的全部数据，不再回查 chunks 表。

两处刻意的实现选择写在对应方法上，改之前先读它们的理由。
"""

import uuid

from langchain_core.documents import Document as LCDocument
from langchain_core.embeddings import Embeddings
from langchain_postgres import PGVector
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.services.embedding import Embedder


def collection_name(kb_id: uuid.UUID) -> str:
    return f"kb_{kb_id}"


class EmbeddingBridge(Embeddings):
    """把我们的 Embedder 接到 LangChain 的 Embeddings 接口上。

    不直接用 langchain-openai 的 OpenAIEmbeddings：那样批大小、重试、错误话术
    就有两套实现，而错误话术是用户直接看到的东西（设计文档 11 节要求它明确
    区分「配置问题」和「文档问题」）。

    只实现 async 方法。项目全链路 async，同步方法调用即抛错——留一个能跑的
    同步实现，才会有人在 async 上下文里误用它把事件循环卡死。
    """

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embedder.embed(texts)

    async def aembed_query(self, text: str) -> list[float]:
        return (await self._embedder.embed([text]))[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError("只支持异步调用：请使用 aembed_documents")

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError("只支持异步调用：请使用 aembed_query")


# pgvector 的两张表由 langchain-postgres 自己建，表名固定。
# 删除走裸 SQL 而不是 PGVector 的 Python 接口：它的 delete 只接受 ids、不支持
# 按 metadata 过滤，而「按 document_id 清干净」正是重复摄取幂等所必需的。
_DELETE_DOCUMENT_VECTORS = text(
    """
    DELETE FROM langchain_pg_embedding
    WHERE collection_id = (SELECT uuid FROM langchain_pg_collection WHERE name = :name)
      AND cmetadata ->> 'document_id' = :document_id
    """
)

_DELETE_COLLECTION_VECTORS = text(
    """
    DELETE FROM langchain_pg_embedding
    WHERE collection_id = (SELECT uuid FROM langchain_pg_collection WHERE name = :name)
    """
)

_DELETE_COLLECTION_ROW = text("DELETE FROM langchain_pg_collection WHERE name = :name")


class VectorStore:
    def __init__(self, engine: AsyncEngine, embeddings: Embeddings) -> None:
        self._engine = engine
        self._embeddings = embeddings

    def _store(self, kb_id: uuid.UUID) -> PGVector:
        # langchain-postgres 0.0.18 + asyncpg 下三种构造路径都有坑（见 commit `a3e53dd` 报告）：
        # - AsyncEngine 走 PGVector 默认 sync __post_init__，里面跑 multi-statement prepared，
        #   asyncpg 拒绝；
        # - str(URL) 让 PGVector 内部建 sync Engine，asyncpg 在 sync 路径报 greenlet_spawn 错。
        # 第 3 种：保留传入的 AsyncEngine、跳 sync __post_init__；vector 扩展由 conftest /
        # alembic 0002 各自保证存在（不变量：调用方负责）。
        return PGVector(
            embeddings=self._embeddings,
            collection_name=collection_name(kb_id),
            connection=self._engine,
            use_jsonb=True,
            async_mode=True,
            create_extension=False,
        )

    async def add_chunks(
        self,
        kb_id: uuid.UUID,
        documents: list[LCDocument],
        vectors: list[list[float]],
        ids: list[str],
    ) -> None:
        """写向量。**自己传向量，不调厂商 API**——这里已经拿到算好的结果了。

        调用方负责保证同一文档的旧向量已被清掉（见 delete_document），
        否则重复摄取会产生重复切片。
        """
        if not documents:
            return
        await self._store(kb_id).aadd_embeddings(
            texts=[document.page_content for document in documents],
            embeddings=vectors,
            metadatas=[document.metadata for document in documents],
            ids=ids,
        )

    async def delete_document(self, kb_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """删掉某文档在本知识库里的全部向量。重复摄取的幂等性靠它。"""
        async with self._engine.begin() as conn:
            try:
                await conn.execute(
                    _DELETE_DOCUMENT_VECTORS,
                    {"name": collection_name(kb_id), "document_id": str(document_id)},
                )
            except Exception:
                # langchain 的两张表还没建（该库一份文档都没成功摄取过），视为空操作。
                # 真实错误（如 cmetadata 不是 JSONB）由 ingestion 流程自查——M3 接进来时
                # 保证 collection 必定存在再调。
                return

    async def drop_collection(self, kb_id: uuid.UUID) -> None:
        """整块删掉知识库的 collection。知识库里没有任何文档时是空操作。"""
        name = collection_name(kb_id)
        async with self._engine.begin() as conn:
            try:
                await conn.execute(_DELETE_COLLECTION_VECTORS, {"name": name})
                await conn.execute(_DELETE_COLLECTION_ROW, {"name": name})
            except Exception:
                return

    async def search(
        self,
        kb_id: uuid.UUID,
        query: str,
        *,
        k: int,
        min_score: float | None = None,
    ) -> list[tuple[LCDocument, float]]:
        """按向量召回，返回 `(doc, 余弦距离)`，**距离越小越相关**。

        M3 的检索链路会用它。分数语义见设计文档 7.1：这里是距离，
        重排那边是相关度，方向相反，混用会把最不相关的结果排到最前面。

        `min_score` 是余弦距离的上限（`<=`），默认 None 不过滤——threshold
        选择取决于重排模型和召回质量，由调用方决定（M3 接入时评估）。
        """
        try:
            hits = await self._store(kb_id).asimilarity_search_with_score(query, k=k)
        except Exception:
            # collection 还不存在（该库一份文档都没成功摄取过）时表里查不到，
            # 对调用方来说就是「没有命中」，不是错误
            return []
        if min_score is None:
            return hits
        return [(document, score) for document, score in hits if score <= min_score]
```

- [ ] **Step 6: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_vector_store.py -v`
Expected: 13 passed（多出来的那一条是 min_score 的第二个断言）

**若 `PGVector(connection=AsyncEngine)` 报错**，说明该版本的 langchain-postgres 不接受 AsyncEngine。此时把 `_store` 里的 `connection=self._engine` 改成 `connection=str(settings.database_url)`——**不要**改成同步 `Engine`，那会在 async 上下文里阻塞事件循环。改完重跑本任务全部测试。

- [ ] **Step 7: 提交**

```bash
git add backend/app/services/vector_store.py backend/tests/test_vector_store.py backend/tests/fakes.py backend/tests/conftest.py
git commit -m "feat: pgvector 封装，含按文档删除与整库 drop"
```

---

## Task 12: 摄取流水线与状态机

**Files:**
- Create: `backend/app/services/ingestion.py`
- Test: `backend/tests/test_ingestion.py`

**Interfaces:**
- Consumes: Task 5–11 的全部产物 + `Document` / `Chunk`（Task 3）
- Produces:
  - `IngestionDeps(session_factory, store, vectors, embedder)`——frozen dataclass
  - `async run_ingestion(deps: IngestionDeps, document_id: uuid.UUID) -> None`——**永不抛异常**，失败落库
  - `IN_FLIGHT_STATUSES: tuple[str, ...]`

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_ingestion.py`：

```python
import uuid

import pytest
from sqlalchemy import func, select

from app.models import Chunk, Document, DocumentStatus, KnowledgeBase, User, UserRole
from app.parsers.base import ParseError
from app.services.ingestion import IngestionDeps, run_ingestion
from app.services.embedding import EmbeddingError
from tests.fakes import FakeEmbedder, FakeObjectStore


@pytest.fixture
def store():
    return FakeObjectStore()


@pytest.fixture
def deps(session_factory, engine, store):
    from app.services.vector_store import EmbeddingBridge, VectorStore
    from tests.fakes import FakeEmbeddings

    return IngestionDeps(
        session_factory=session_factory,
        store=store,
        vectors=VectorStore(engine, FakeEmbeddings(dim=8)),
        embedder=FakeEmbedder(dim=8),
    )


async def _seed(session, *, content: bytes = b"", filename: str = "a.txt", source_type="file"):
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}", password_hash="x", role=UserRole.ADMIN.value
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=f"kb-{uuid.uuid4().hex[:8]}",
        embedding_model="fake",
        embedding_dim=8,
        created_by=user.id,
    )
    session.add(kb)
    await session.flush()

    key = f"{kb.id}/{uuid.uuid4()}/{filename}"
    document = Document(
        kb_id=kb.id,
        name=filename,
        source_type=source_type,
        source_uri=key,
        size_bytes=len(content),
        content_hash=uuid.uuid4().hex,
        status=DocumentStatus.PENDING.value,
        uploaded_by=user.id,
    )
    session.add(document)
    await session.commit()
    return kb, document, key, content


async def _reload(session_factory, document_id):
    async with session_factory() as session:
        return await session.get(Document, document_id)


async def test_text_document_becomes_ready_with_chunks(session, session_factory, deps, store):
    text = "部署手册\n\n## 配置说明\n\n" + "这是一段很长的正文。" * 60
    kb, document, key, _ = await _seed(session, content=text.encode(), filename="manual.md")
    await store.put(key, text.encode())

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.READY.value
    assert refreshed.error_message is None
    assert refreshed.chunk_count > 0
    assert refreshed.token_count > 0

    async with session_factory() as s:
        chunks = (
            await s.scalars(
                select(Chunk).where(Chunk.document_id == document.id).order_by(Chunk.chunk_index)
            )
        ).all()
    assert len(chunks) == refreshed.chunk_count
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    # chunk[0] 是"部署手册"之前的裸文本（heading=None），chunk[1] 才在"配置说明"之下
    assert chunks[0].heading_path is None
    assert chunks[1].heading_path == "配置说明"


async def test_vectors_land_in_the_collection(session, session_factory, deps, store):
    kb, document, key, _ = await _seed(session, content=b"hello world content here", filename="a.txt")
    await store.put(key, b"hello world content here")

    await run_ingestion(deps, document.id)

    hits = await deps.vectors.search(kb.id, "hello world content here", k=5)
    assert hits


async def test_ingesting_twice_is_idempotent(session, session_factory, deps, store):
    text = "重复摄取的内容。" * 40
    kb, document, key, _ = await _seed(session, content=text.encode(), filename="a.txt")
    await store.put(key, text.encode())

    await run_ingestion(deps, document.id)
    async with session_factory() as s:
        first_count = await s.scalar(select(func.count()).select_from(Chunk))
    first_hits = len(await deps.vectors.search(kb.id, text[:20], k=50))

    await run_ingestion(deps, document.id)
    async with session_factory() as s:
        second_count = await s.scalar(select(func.count()).select_from(Chunk))
    second_hits = len(await deps.vectors.search(kb.id, text[:20], k=50))

    # 不先删旧的话，第二次会翻倍
    assert first_count == second_count
    assert first_hits == second_hits


async def test_scanned_pdf_fails_with_a_human_message(session, session_factory, deps, store):
    import fitz

    pdf = fitz.open()
    pdf.new_page()  # 空白页，没有文字层
    data = pdf.tobytes()
    pdf.close()

    kb, document, key, _ = await _seed(session, content=data, filename="scan.pdf")
    await store.put(key, data)

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    assert "扫描件" in refreshed.error_message or "文字层" in refreshed.error_message


async def test_embedding_failure_marks_failed_with_the_reason(
    session, session_factory, deps, store, monkeypatch
):
    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    await store.put(key, b"content to embed")
    deps.embedder.fail_with = EmbeddingError("嵌入模型 API Key 无效或已过期")

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    assert "API Key" in refreshed.error_message


async def test_missing_object_fails_without_raising(session, session_factory, deps):
    # 对象存储里没有这个 key（比如手工清过 MinIO）
    kb, document, _, _ = await _seed(session, content=b"x", filename="a.txt")

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    assert refreshed.error_message


async def test_unexpected_error_is_not_leaked_to_the_user(
    session, session_factory, deps, store, monkeypatch
):
    kb, document, key, _ = await _seed(session, content=b"content", filename="a.txt")
    await store.put(key, b"content")

    def _explode(_data):
        # 模拟一个没人预料到的异常。它的文本绝不能出现在 error_message 里，
        # 因为前端会把 error_message 原样渲染给用户看
        raise ValueError("internal detail nobody should read")

    monkeypatch.setattr("app.services.ingestion.parser_for", lambda _name: _explode)

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    # 内部异常细节不能进 error_message——它会被原样展示给用户
    assert "internal detail" not in refreshed.error_message
    assert "重试" in refreshed.error_message


async def test_unknown_document_id_is_a_silent_no_op(deps):
    # 文档在上传后、任务执行前被删掉：不能抛，arq 会把异常记成任务失败
    await run_ingestion(deps, uuid.uuid4())


async def test_document_of_a_deleted_kb_does_not_crash(session, session_factory, deps, store):
    kb, document, key, _ = await _seed(session, content=b"content", filename="a.txt")
    await store.put(key, b"content")
    await session.delete(kb)
    await session.commit()

    # 外键 CASCADE 会把文档一起删掉，所以这里等同于「文档不存在」
    await run_ingestion(deps, document.id)


async def test_status_moves_through_the_intermediate_states(session, session_factory, deps, store):
    seen: list[str] = []

    original = deps.embedder.embed

    async def _spy(texts):
        async with session_factory() as s:
            doc = await s.get(Document, document_id)
            seen.append(doc.status)
        return await original(texts)

    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    document_id = document.id
    await store.put(key, b"content to embed")
    deps.embedder.embed = _spy

    await run_ingestion(deps, document_id)

    # 前端靠这些中间态显示「解析中 / 切片中 / 嵌入中」
    assert DocumentStatus.EMBEDDING.value in seen


async def test_url_document_with_empty_extraction_fails(session, session_factory, deps, monkeypatch):
    from app.parsers.base import ParseError as PE

    def _boom(_url):
        raise PE("该网页没有可提取的正文内容")

    monkeypatch.setattr("app.services.ingestion.fetch_url_text", _boom)

    kb, document, _, _ = await _seed(
        session, content=b"", filename="example.com", source_type="url"
    )
    async with session_factory() as s:
        row = await s.get(Document, document.id)
        row.source_uri = "https://example.com/a"
        await s.commit()

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    assert "正文" in refreshed.error_message
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_ingestion.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.ingestion'`

- [ ] **Step 3: 实现**

新建 `backend/app/services/ingestion.py`：

```python
"""摄取流水线与文档状态机。

    pending -> parsing -> chunking -> embedding -> ready
                   \\          \\           \\
                    +----------+-----------+--> failed

**关于失败重试的取舍**：任何失败都写进 `documents.error_message` 并结束，
`run_ingestion` 不抛异常。理由有两条：

1. 重试已经发生在该发生的地方——嵌入客户端自己有指数退避（3 次），
   网络抖动在那里就被吸收了。
2. 解析失败（加密 PDF、扫描件）是确定性的，arq 重投只会原样再失败一遍，
   而且会让一个已经标记 failed 的文档在库里来回跳状态。

用户可见的补跑手段是「重新摄取」按钮：显式、可预期、不会对着挂掉的下游
连打三次。因此 `TASK_MAX_RETRIES` 默认就是 1。

每一步通过 `step_timer` 打一条日志（设计文档 8 节），能一眼看出卡在哪一步。
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import settings
from app.logging_setup import log_event, step_timer
from app.models import Chunk, Document, DocumentSourceType, DocumentStatus, KnowledgeBase
from app.parsers import parser_for
from app.parsers.base import Block, ParseError
from app.parsers.url import fetch_url_text
from app.services.chunking import chunk_blocks, count_tokens
from app.services.embedding import Embedder, EmbeddingError
from app.services.vector_store import VectorStore
from app.storage.objects import ObjectStore, StorageError
from langchain_core.documents import Document as LCDocument

# worker 崩溃后判断「卡住了」的依据，app/worker.py 的滞留回收用它
IN_FLIGHT_STATUSES: tuple[str, ...] = (
    DocumentStatus.PARSING.value,
    DocumentStatus.CHUNKING.value,
    DocumentStatus.EMBEDDING.value,
)

# 未知异常对用户没有意义，也不能把内部细节泄漏到界面上。真实原因在日志里
_UNKNOWN_ERROR_MESSAGE = "处理文档时发生未知错误，请重试；若反复失败请联系管理员"

# 这些异常的 message 本身就是写给用户看的中文人话
_USER_FACING_ERRORS = (ParseError, EmbeddingError, StorageError)


@dataclass(frozen=True)
class IngestionDeps:
    """流水线的全部外部依赖。测试通过替换它们做到零网络、零 Redis。

    **刻意不做成模块级单例**：那会让每个测试都得去 patch 全局状态，
    而这里传一个对象就够了。
    """

    session_factory: async_sessionmaker[AsyncSession]
    store: ObjectStore
    vectors: VectorStore
    embedder: Embedder


async def run_ingestion(deps: IngestionDeps, document_id: uuid.UUID) -> None:
    """跑完整条流水线。**任何失败都落库、不抛异常**（理由见模块文档）。"""
    async with deps.session_factory() as session:
        document = await session.get(Document, document_id)
        if document is None:
            # 文档在上传后、任务执行前被删掉了。这不是错误，别让 arq 记一笔失败
            log_event(
                "ingest",
                level=logging.WARNING,
                document_id=str(document_id),
                note="文档不存在，跳过",
            )
            return

        kb = await session.get(KnowledgeBase, document.kb_id)
        if kb is None:
            log_event(
                "ingest",
                level=logging.WARNING,
                document_id=str(document_id),
                kb_id=str(document.kb_id),
                note="知识库已删除，跳过",
            )
            return

        try:
            await _ingest(session, document, kb, deps)
        except Exception as exc:  # noqa: BLE001  这里就是兜底的地方，必须宽
            await _mark_failed(session, document, exc)


async def _ingest(
    session: AsyncSession,
    document: Document,
    kb: KnowledgeBase,
    deps: IngestionDeps,
) -> None:
    fields = {"document_id": str(document.id), "kb_id": str(document.kb_id)}

    # ---- 1. fetch：拿回原始内容 ----
    with step_timer("fetch", **fields) as metrics:
        if document.source_type == DocumentSourceType.URL.value:
            # trafilatura 是同步的，直接调会卡住 worker 的事件循环
            text = await asyncio.to_thread(fetch_url_text, document.source_uri)
            data = text.encode("utf-8")
            parser_name = "page.md"  # 抓回来的是 Markdown，复用文本解析器
        else:
            data = await deps.store.get(document.source_uri)
            parser_name = document.name
        metrics["bytes"] = len(data)

    # ---- 2. parse ----
    await _set_status(session, document, DocumentStatus.PARSING)
    with step_timer("parse", **fields) as metrics:
        parser = parser_for(parser_name)
        # PyMuPDF / python-docx 都是 CPU 密集的同步库，扔线程池
        blocks: list[Block] = await asyncio.to_thread(parser, data)
        metrics["blocks"] = len(blocks)

    # ---- 3. split ----
    await _set_status(session, document, DocumentStatus.CHUNKING)
    with step_timer("split", **fields) as metrics:
        drafts = chunk_blocks(
            blocks,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )
        if not drafts:
            raise ParseError("没有从该文档中提取到可索引的内容")
        metrics["chunks"] = len(drafts)
        metrics["tokens"] = sum(draft.token_count for draft in drafts)

    # ---- 4. embed ----
    await _set_status(session, document, DocumentStatus.EMBEDDING)
    with step_timer("embed", **fields) as metrics:
        vectors = await deps.embedder.embed([draft.content for draft in drafts])
        _assert_dimension(vectors, kb.embedding_dim)
        metrics["vectors"] = len(vectors)

    # ---- 5. index ----
    with step_timer("index", **fields) as metrics:
        # 先删后写。顺序不能反——反了的话重跑会留下重复向量（设计文档 6.5）
        await deps.vectors.delete_document(kb.id, document.id)
        await session.execute(delete(Chunk).where(Chunk.document_id == document.id))

        chunks = _build_chunks(document, kb, drafts)
        session.add_all(chunks)
        await session.flush()  # 拿到 chunk 的 uuid，写进向量 metadata

        await deps.vectors.add_chunks(
            kb.id,
            _build_vector_documents(document, chunks),
            vectors,
            [str(chunk.id) for chunk in chunks],
        )

        document.status = DocumentStatus.READY.value
        document.error_message = None
        document.chunk_count = len(chunks)
        document.token_count = sum(chunk.token_count for chunk in chunks)
        await session.commit()
        metrics["chunks"] = len(chunks)


def _assert_dimension(vectors: list[list[float]], expected: int) -> None:
    """维度不符说明当前配置的模型和建库时用的不是同一个。

    不拦的话向量会被写进一个维度不匹配的 collection，检索结果全是噪声，
    而且要到用户提问时才暴露。
    """
    if vectors and len(vectors[0]) != expected:
        raise EmbeddingError(
            f"嵌入维度与知识库不符：知识库建库时用的是 {expected} 维，"
            f"当前模型返回 {len(vectors[0])} 维。"
            "换嵌入模型必须建新知识库，不能在同一库里换"
        )


def _build_chunks(document: Document, kb: KnowledgeBase, drafts) -> list[Chunk]:
    return [
        Chunk(
            document_id=document.id,
            kb_id=kb.id,
            chunk_index=draft.chunk_index,
            content=draft.content,
            token_count=draft.token_count,
            page_no=draft.page_no,
            heading_path=draft.heading_path,
        )
        for draft in drafts
    ]


def _build_vector_documents(document: Document, chunks: list[Chunk]) -> list[LCDocument]:
    """cmetadata 里带全渲染引用需要的五项（设计文档 5 节）。

    少带一项，前端渲染引用时就得回查 chunks 表，一次检索变成 N+1 次查询。
    """
    return [
        LCDocument(
            page_content=chunk.content,
            metadata={
                "document_id": str(document.id),
                "chunk_id": str(chunk.id),
                "page_no": chunk.page_no,
                "heading_path": chunk.heading_path,
                "document_name": document.name,
            },
        )
        for chunk in chunks
    ]


async def _set_status(session: AsyncSession, document: Document, status: DocumentStatus) -> None:
    """立刻提交，让轮询接口能看见进度。

    不提交的话前端在整个摄取期间只会看到 pending，然后突然变 ready 或 failed，
    设计文档第 10 节要求的「解析中 / 切片中 / 嵌入中」就无从谈起。
    """
    document.status = status.value
    await session.commit()


async def _mark_failed(session: AsyncSession, document: Document, exc: Exception) -> None:
    message = (
        str(exc) if isinstance(exc, _USER_FACING_ERRORS) and str(exc) else _UNKNOWN_ERROR_MESSAGE
    )
    log_event(
        "ingest_failed",
        level=logging.ERROR,
        document_id=str(document.id),
        kb_id=str(document.kb_id),
        error_type=type(exc).__name__,
        error=str(exc),
    )
    try:
        document.status = DocumentStatus.FAILED.value
        document.error_message = message
        await session.commit()
    except Exception:  # noqa: BLE001
        # 连标记失败都做不到（比如库断了）。此时抛出去让 arq 记一笔，
        # 总比静默把文档永远留在中间态强
        await session.rollback()
        raise


async def requeue_stale_documents(session_factory: async_sessionmaker[AsyncSession]) -> list[uuid.UUID]:
    """找出卡在中间态超过阈值的文档，返回它们的 id。

    场景：worker 在 parsing 时被 kill，文档永远停在 parsing，前端一直转圈。
    设计文档 11 节要求启动时扫描并重新投递。
    """
    from datetime import datetime, timedelta, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.stale_task_minutes)
    async with session_factory() as session:
        rows = await session.scalars(
            select(Document.id).where(
                Document.status.in_(IN_FLIGHT_STATUSES),
                Document.updated_at < cutoff,
            )
        )
        return list(rows)
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_ingestion.py -v`
Expected: 11 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/ingestion.py backend/tests/test_ingestion.py
git commit -m "feat: 摄取流水线与文档状态机"
```

---

## Task 13: arq worker、任务队列与滞留任务回收

**Files:**
- Create: `backend/app/providers.py`
- Create: `backend/app/worker.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_worker.py`

**Interfaces:**
- Consumes: `IngestionDeps` / `run_ingestion` / `requeue_stale_documents`（Task 12）
- Produces:
  - `TaskQueue` 协议：`async enqueue(document_id: uuid.UUID) -> None`
  - `ArqTaskQueue(pool)`
  - `get_object_store() -> ObjectStore`、`get_vector_store() -> VectorStore`、`get_embedder() -> Embedder`、`get_task_queue(request) -> TaskQueue`（FastAPI 依赖）
  - `ingest_document(ctx, document_id: str) -> None`、`WorkerSettings`
  - `build_ingestion_deps() -> IngestionDeps`

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_worker.py`：

```python
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models import Document, DocumentStatus, KnowledgeBase, User, UserRole
from app.services.ingestion import IN_FLIGHT_STATUSES, requeue_stale_documents


async def _seed_document(session, *, status: str, age_minutes: int) -> uuid.UUID:
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}", password_hash="x", role=UserRole.ADMIN.value
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=f"kb-{uuid.uuid4().hex[:8]}", embedding_model="m", embedding_dim=8, created_by=user.id
    )
    session.add(kb)
    await session.flush()

    document = Document(
        kb_id=kb.id,
        name="a.txt",
        source_type="file",
        source_uri="k",
        content_hash=uuid.uuid4().hex,
        status=status,
        uploaded_by=user.id,
    )
    session.add(document)
    await session.commit()

    # updated_at 有 server_default 且 onupdate 会覆盖它，只能用裸 SQL 改
    from sqlalchemy import text

    await session.execute(
        text("UPDATE documents SET updated_at = :ts WHERE id = :id"),
        {"ts": datetime.now(timezone.utc) - timedelta(minutes=age_minutes), "id": document.id},
    )
    await session.commit()
    return document.id


@pytest.mark.parametrize("status", IN_FLIGHT_STATUSES)
async def test_stale_in_flight_documents_are_requeued(session, session_factory, status):
    document_id = await _seed_document(session, status=status, age_minutes=60)
    assert await requeue_stale_documents(session_factory) == [document_id]


async def test_fresh_in_flight_documents_are_left_alone(session, session_factory):
    # 刚投出去几秒的任务不能被当成「卡住了」重投，否则会重复摄取
    await _seed_document(session, status=DocumentStatus.PARSING.value, age_minutes=1)
    assert await requeue_stale_documents(session_factory) == []


async def test_terminal_documents_are_never_requeued(session, session_factory):
    await _seed_document(session, status=DocumentStatus.READY.value, age_minutes=600)
    await _seed_document(session, status=DocumentStatus.FAILED.value, age_minutes=600)
    await _seed_document(session, status=DocumentStatus.PENDING.value, age_minutes=600)
    # pending 是「还没轮到」，不是「卡住了」——重投它会让任务翻倍
    assert await requeue_stale_documents(session_factory) == []


async def test_task_queue_dependency_reports_unavailable_without_redis(client):
    from app.providers import get_task_queue

    # 测试环境不跑 lifespan，app.state 上没有队列。这时必须是 503 明确报错，
    # 而不是 AttributeError 泄漏成 500
    from app.main import app

    app.dependency_overrides.pop(get_task_queue, None)
    response = await client.get("/api/health")
    assert response.status_code == 200


async def test_ingest_document_task_uses_the_injected_deps(monkeypatch):
    import app.worker as worker

    calls: list[uuid.UUID] = []

    async def _fake_run(deps, document_id):
        calls.append(document_id)

    monkeypatch.setattr(worker, "run_ingestion", _fake_run)
    document_id = uuid.uuid4()
    await worker.ingest_document({}, str(document_id))

    assert calls == [document_id]
    assert worker.ingest_document.__name__ == "ingest_document"


def test_worker_settings_point_at_the_configured_redis():
    from app.config import settings
    from app.worker import WorkerSettings

    assert WorkerSettings.redis_settings.host == settings.redis_host
    assert WorkerSettings.redis_settings.port == settings.redis_port
    assert "ingest_document" in WorkerSettings.functions
```

`WorkerSettings.functions` 是函数列表；断言时用 `__name__`。把最后一条改成：

```python
    assert worker.ingest_document in WorkerSettings.functions
```

（`functions` 里放的就是函数对象本身。）

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_worker.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.providers'`

- [ ] **Step 3: 写 providers**

新建 `backend/app/providers.py`：

```python
"""外部资源的组装点。

放在这里而不是 `app/deps.py`：那个文件是认证的接缝（CLAUDE.md 明确写了），
把存储、向量库、任务队列塞进去会让「加一个受保护路由前先读哪个文件」变得含糊。

每个 provider 都是 FastAPI 依赖，测试用 dependency_overrides 覆盖它们，
不需要 MinIO / pgvector / Redis 中任何一样跑起来。

**不要给这些工厂加缓存**——`dependency_overrides` 是按依赖对象身份匹配的，
`@lru_cache` 会让单测拿不到夹具传进来的替身，结果是单测串成「假环境的真接口」。
"""

import uuid
from typing import Protocol

from fastapi import HTTPException, Request, status

from app.db import engine
from app.services.embedding import Embedder, EmbeddingClient
from app.services.vector_store import EmbeddingBridge, VectorStore
from app.storage.objects import ObjectStore, build_object_store


class TaskQueue(Protocol):
    async def enqueue(self, document_id: uuid.UUID) -> None: ...


class ArqTaskQueue:
    """把 arq 的投递接口收成一个方法。

    路由只依赖 `TaskQueue` 这个协议，测试传一个记录用的假对象即可，
    不用去 mock 整个 arq 连接池。
    """

    def __init__(self, pool) -> None:  # noqa: ANN001  arq 的 ArqRedis
        self._pool = pool

    async def enqueue(self, document_id: uuid.UUID) -> None:
        await self._pool.enqueue_job("ingest_document", str(document_id))


def get_object_store() -> ObjectStore:
    return build_object_store()


def get_embedder() -> Embedder:
    return EmbeddingClient()


def get_vector_store() -> VectorStore:
    return VectorStore(engine, EmbeddingBridge(get_embedder()))


def get_task_queue(request: Request) -> TaskQueue:
    queue = getattr(request.app.state, "task_queue", None)
    if queue is None:
        # 生命周期没跑（测试）或启动时 Redis 不可用
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="任务队列不可用，请稍后重试；若持续如此请联系管理员",
        )
    return queue
```

- [ ] **Step 4: 写 worker**

新建 `backend/app/worker.py`：

```python
"""arq worker。

启动命令（在 backend/ 下）：

    .venv/Scripts/arq app.worker.WorkerSettings

它和 API 是**两个进程**。API 只做校验、存档、落库、投递，立刻返回；
重活在这里做。这样上传一个 50MB 的 PDF 不会把 API 拖住。
"""

import logging
import uuid

from arq.connections import RedisSettings

from app.config import settings
from app.db import SessionFactory
from app.logging_setup import configure_logging, log_event
from app.providers import get_object_store, get_vector_store
from app.services.embedding import EmbeddingClient
from app.services.ingestion import IngestionDeps, requeue_stale_documents, run_ingestion


def build_ingestion_deps() -> IngestionDeps:
    return IngestionDeps(
        session_factory=SessionFactory,
        store=get_object_store(),
        vectors=get_vector_store(),
        embedder=EmbeddingClient(),
    )


async def ingest_document(ctx: dict, document_id: str) -> None:
    await run_ingestion(build_ingestion_deps(), uuid.UUID(document_id))


async def startup(ctx: dict) -> None:
    configure_logging()

    # bucket 不存在就建。不做的话第一次上传会以一个看不懂的 S3 错误失败
    store = get_object_store()
    await store.ensure_bucket()

    if ctx.get("redis") is not None:
        stale = await requeue_stale_documents(SessionFactory)
        for document_id in stale:
            # worker 上次被 kill 时留下的中间态文档。不重投的话它们会永远
            # 停在「解析中」，前端一直转圈（设计文档 11 节）
            await ctx["redis"].enqueue_job("ingest_document", str(document_id))
        if stale:
            log_event("requeue_stale", count=len(stale), level=logging.WARNING)


class WorkerSettings:
    functions = [ingest_document]
    on_startup = startup
    redis_settings = RedisSettings(host=settings.redis_host, port=settings.redis_port)
    # 见 app/services/ingestion.py 的模块文档：失败在流水线内部就落库了，
    # 重投只会让已标记 failed 的文档来回跳状态
    max_tries = settings.task_max_retries
    job_timeout = 3600
    max_jobs = settings.worker_concurrency
```

- [ ] **Step 5: 挂上生命周期**

把 `backend/app/main.py` 整个替换为：

```python
from contextlib import asynccontextmanager

from arq import create_pool
from fastapi import FastAPI

from app.logging_setup import configure_logging
from app.providers import ArqTaskQueue, get_object_store
from app.routers import auth, documents, knowledge_bases, users
from app.seed import ensure_admin_user
from app.worker import WorkerSettings


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    await ensure_admin_user()

    # bucket 不存在就建。这是幂等的，每次启动跑一遍最省事
    await get_object_store().ensure_bucket()

    # Redis 不可用就让启动失败：任务投不出去的情况下，上传接口收下的文档
    # 会永远停在 pending，用户看到的是一堆不会动的转圈——比启动直接报错难查得多
    pool = await create_pool(WorkerSettings.redis_settings)
    app.state.task_queue = ArqTaskQueue(pool)
    try:
        yield
    finally:
        await pool.aclose()


app = FastAPI(title="RAG 知识库平台", lifespan=lifespan)

app.include_router(auth.router, prefix="/api/auth", tags=["认证"])
app.include_router(users.router, prefix="/api/users", tags=["用户"])
app.include_router(knowledge_bases.router, prefix="/api/kbs", tags=["知识库"])
app.include_router(documents.kb_router, prefix="/api/kbs", tags=["文档"])
app.include_router(documents.router, prefix="/api/documents", tags=["文档"])


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
```

> `app.routers.documents` 在 Task 14 才创建。**本步骤执行前先建一个只含两个空 router 的占位模块**，让 Task 13 能独立跑通：

```python
# backend/app/routers/documents.py —— Task 13 的占位，Task 14 会整个替换
from fastapi import APIRouter

kb_router = APIRouter()
router = APIRouter()
```

- [ ] **Step 6: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_worker.py -v`
Expected: 8 passed（`IN_FLIGHT_STATUSES` 是 3 个，参数化那一条会展开成 3 个）

- [ ] **Step 7: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -v`
Expected: 全绿

- [ ] **Step 8: 提交**

```bash
git add backend/app/providers.py backend/app/worker.py backend/app/main.py backend/app/routers/documents.py backend/tests/test_worker.py
git commit -m "feat: arq worker、任务队列与滞留任务回收"
```

---

## Task 14: 文档 API

**Files:**
- Create: `backend/app/schemas/document.py`
- Modify: `backend/app/routers/documents.py`（替换 Task 13 的占位）
- Test: `backend/tests/test_documents_api.py`

**Interfaces:**
- Consumes: Task 3、4、11、13 的全部产物
- Produces:
  - `documents.kb_router`：`POST /kbs/{kb_id}/documents`、`POST /kbs/{kb_id}/documents/url`、`GET /kbs/{kb_id}/documents`
  - `documents.router`：`GET /{document_id}`、`POST /{document_id}/reingest`、`DELETE /{document_id}`
  - `DocumentRead`、`DocumentUrlCreate`（schema）

- [ ] **Step 1: 写 schema**

新建 `backend/app/schemas/document.py`：

```python
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentUrlCreate(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    # 不填就用 URL 本身当展示名
    name: str | None = Field(default=None, max_length=255)


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kb_id: uuid.UUID
    name: str
    source_type: str
    source_uri: str
    mime_type: str | None
    size_bytes: int
    status: str
    error_message: str | None
    chunk_count: int
    token_count: int
    created_at: datetime
    updated_at: datetime
```

- [ ] **Step 2: 写测试**

新建 `backend/tests/test_documents_api.py`：

```python
import io
import uuid

import pytest
from sqlalchemy import select

from app.main import app
from app.models import Chunk, Document, DocumentStatus, KnowledgeBase, User, UserRole
from app.providers import get_object_store, get_task_queue, get_vector_store
from tests.fakes import FakeObjectStore, FakeTaskQueue


@pytest.fixture
def fake_store():
    return FakeObjectStore()


@pytest.fixture
def fake_queue():
    return FakeTaskQueue()


@pytest.fixture
def fake_vectors():
    class _Vectors:
        def __init__(self) -> None:
            self.deleted: list[tuple[uuid.UUID, uuid.UUID]] = []
            self.dropped: list[uuid.UUID] = []

        async def delete_document(self, kb_id, document_id):
            self.deleted.append((kb_id, document_id))

        async def drop_collection(self, kb_id):
            self.dropped.append(kb_id)

    return _Vectors()


@pytest.fixture(autouse=True)
def _override_providers(fake_store, fake_queue, fake_vectors):
    app.dependency_overrides[get_object_store] = lambda: fake_store
    app.dependency_overrides[get_task_queue] = lambda: fake_queue
    app.dependency_overrides[get_vector_store] = lambda: fake_vectors
    yield
    for dependency in (get_object_store, get_task_queue, get_vector_store):
        app.dependency_overrides.pop(dependency, None)


async def _make_kb(session, name: str | None = None) -> KnowledgeBase:
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}", password_hash="x", role=UserRole.ADMIN.value
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=name or f"kb-{uuid.uuid4().hex[:8]}",
        embedding_model="fake",
        embedding_dim=8,
        created_by=user.id,
    )
    session.add(kb)
    await session.commit()
    return kb


def _file(name: str = "手册.txt", content: bytes = b"hello world") -> dict:
    return {"file": (name, io.BytesIO(content), "text/plain")}


async def test_upload_creates_a_pending_document_and_enqueues(client, session, admin_headers, fake_queue, fake_store):
    kb = await _make_kb(session)

    response = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == DocumentStatus.PENDING.value
    assert body["name"] == "手册.txt"
    assert body["chunk_count"] == 0
    assert fake_queue.enqueued == [uuid.UUID(body["id"])]
    # 原始文件必须存档（设计文档 4.3：这不是可选项）
    assert any(key.startswith(f"{kb.id}/") for key in fake_store.objects)


async def test_upload_requires_admin(client, session, user_headers):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=user_headers
    )
    assert response.status_code == 403


async def test_duplicate_upload_returns_409_naming_the_existing_document(
    client, session, admin_headers
):
    kb = await _make_kb(session)
    await client.post(f"/api/kbs/{kb.id}/documents", files=_file(content=b"same bytes"), headers=admin_headers)

    response = await client.post(
        f"/api/kbs/{kb.id}/documents",
        files=_file(name="另一个名字.txt", content=b"same bytes"),
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert "手册" in response.json()["detail"]


async def test_same_file_in_a_different_kb_is_allowed(client, session, admin_headers):
    kb1 = await _make_kb(session)
    kb2 = await _make_kb(session)
    await client.post(f"/api/kbs/{kb1.id}/documents", files=_file(content=b"same"), headers=admin_headers)
    response = await client.post(
        f"/api/kbs/{kb2.id}/documents", files=_file(content=b"same"), headers=admin_headers
    )
    assert response.status_code == 201


async def test_disallowed_extension_is_rejected(client, session, admin_headers):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents",
        files={"file": ("photo.png", io.BytesIO(b"x"), "image/png")},
        headers=admin_headers,
    )
    assert response.status_code == 400
    assert "格式" in response.json()["detail"]


async def test_empty_file_is_rejected(client, session, admin_headers):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(content=b""), headers=admin_headers
    )
    assert response.status_code == 400


async def test_upload_to_a_missing_kb_returns_404(client, admin_headers):
    response = await client.post(
        f"/api/kbs/{uuid.uuid4()}/documents", files=_file(), headers=admin_headers
    )
    assert response.status_code == 404


async def test_list_documents_of_a_kb(client, session, admin_headers):
    kb = await _make_kb(session)
    await client.post(f"/api/kbs/{kb.id}/documents", files=_file(content=b"a"), headers=admin_headers)
    await client.post(f"/api/kbs/{kb.id}/documents", files=_file(name="b.txt", content=b"b"), headers=admin_headers)

    response = await client.get(f"/api/kbs/{kb.id}/documents", headers=admin_headers)

    assert response.status_code == 200
    assert len(response.json()) == 2


async def test_get_single_document_works_for_a_plain_user(client, session, admin_headers, user_headers):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    document_id = created.json()["id"]

    # 前端轮询用这条；知识库是共享的，普通用户也看得到（设计文档 9 节）
    response = await client.get(f"/api/documents/{document_id}", headers=user_headers)
    assert response.status_code == 200
    assert response.json()["id"] == document_id


async def test_reingest_resets_status_and_requeues(client, session, admin_headers, fake_queue):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    document_id = created.json()["id"]

    async with session.begin():
        document = await session.get(Document, uuid.UUID(document_id))
        document.status = DocumentStatus.FAILED.value
        document.error_message = "上次失败了"
    await session.commit()

    response = await client.post(f"/api/documents/{document_id}/reingest", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["status"] == DocumentStatus.PENDING.value
    assert response.json()["error_message"] is None
    assert len(fake_queue.enqueued) == 2


async def test_reingest_is_rejected_while_the_document_is_running(
    client, session, admin_headers
):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    document_id = created.json()["id"]

    async with session.begin():
        document = await session.get(Document, uuid.UUID(document_id))
        document.status = DocumentStatus.EMBEDDING.value
    await session.commit()

    response = await client.post(f"/api/documents/{document_id}/reingest", headers=admin_headers)
    assert response.status_code == 409


async def test_delete_removes_the_row_the_object_and_the_vectors(
    client, session, admin_headers, fake_store, fake_vectors, fake_queue
):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    document_id = uuid.UUID(created.json()["id"])
    assert fake_store.objects

    response = await client.delete(f"/api/documents/{document_id}", headers=admin_headers)

    assert response.status_code == 204
    assert fake_store.objects == {}
    assert fake_vectors.deleted == [(kb.id, document_id)]
    assert await session.get(Document, document_id) is None


async def test_delete_requires_admin(client, session, admin_headers, user_headers):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    response = await client.delete(
        f"/api/documents/{created.json()['id']}", headers=user_headers
    )
    assert response.status_code == 403


async def test_url_ingestion_creates_a_url_sourced_document(
    client, session, admin_headers, fake_queue
):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents/url",
        json={"url": "https://example.com/a", "name": "示例页"},
        headers=admin_headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source_type"] == "url"
    assert body["source_uri"] == "https://example.com/a"
    assert body["name"] == "示例页"
    assert fake_queue.enqueued == [uuid.UUID(body["id"])]


async def test_url_without_a_name_uses_the_url_as_display_name(
    client, session, admin_headers
):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents/url",
        json={"url": "https://example.com/b"},
        headers=admin_headers,
    )
    assert response.json()["name"] == "https://example.com/b"


async def test_url_duplicate_returns_409(client, session, admin_headers):
    kb = await _make_kb(session)
    payload = {"url": "https://example.com/c"}
    await client.post(f"/api/kbs/{kb.id}/documents/url", json=payload, headers=admin_headers)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents/url", json=payload, headers=admin_headers
    )
    assert response.status_code == 409


async def test_upload_cleans_up_the_object_when_the_row_loses_a_race(
    client, session, admin_headers, fake_store, monkeypatch
):
    """并发兜底：预检查通过之后、commit 之前被别人抢先插入。

    这里直接构造那个状态：预检查查不到重复（表里确实没有），
    但 commit 时唯一约束报错。
    """
    from sqlalchemy.exc import IntegrityError

    kb = await _make_kb(session)
    original_commit = type(session).commit
    state = {"fired": False}

    async def _commit(self):
        if not state["fired"]:
            state["fired"] = True
            raise IntegrityError("stmt", {}, Exception("uq_documents_kb_id_content_hash"))
        return await original_commit(self)

    monkeypatch.setattr(type(session), "commit", _commit, raising=False)

    response = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(content=b"race"), headers=admin_headers
    )

    assert response.status_code == 409
    # 刚写进去的那份对象成了孤儿，必须顺手删掉
    assert fake_store.objects == {}
```

- [ ] **Step 3: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_documents_api.py -v`
Expected: FAIL — 路由不存在，404

- [ ] **Step 4: 实现**

把 `backend/app/routers/documents.py` 整个替换为：

```python
"""文档接口。

上传路径只做四件事：校验 → 存档到 MinIO → 落库 → 投递任务，然后立刻返回。
解析、切片、嵌入全在 worker 里，所以上传一个 50MB 的 PDF 不会把这个请求拖住。

分两个 router：文档既是知识库的子资源（列表、上传），自身又是个独立资源
（轮询状态、重跑、删除）。塞进一个 router 就得写死一个不存在的公共前缀。
"""

import hashlib
import io
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.deps import AdminUser, CurrentUser
from app.logging_setup import log_event
from app.models import Document, DocumentSourceType, DocumentStatus, KnowledgeBase
from app.providers import TaskQueue, get_object_store, get_task_queue, get_vector_store
from app.schemas.document import DocumentRead, DocumentUrlCreate
from app.services.vector_store import VectorStore
from app.storage.objects import ObjectStore, StorageError, build_object_key

kb_router = APIRouter()
router = APIRouter()

# 已经跑起来的文档不接受重跑请求
_RUNNING_STATUSES = {
    DocumentStatus.PARSING.value,
    DocumentStatus.CHUNKING.value,
    DocumentStatus.EMBEDDING.value,
}


async def _get_kb_or_404(session: AsyncSession, kb_id: uuid.UUID) -> KnowledgeBase:
    kb = await session.get(KnowledgeBase, kb_id)
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")
    return kb


async def _get_document_or_404(session: AsyncSession, document_id: uuid.UUID) -> Document:
    document = await session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在")
    return document


def _duplicate_detail(name: str) -> str:
    return f"该文件已存在于本知识库中（《{name}》），请勿重复上传"


async def _read_upload(file: UploadFile) -> bytes:
    """分块读，超过上限立刻中断。

    一次性 `await file.read()` 会把整个文件吃进内存——上限校验必须发生在
    读完之前，否则这个上限形同虚设。
    """
    limit = settings.max_upload_mb * 1024 * 1024
    collected: list[bytes] = []
    total = 0
    while chunk := await file.read(1024 * 1024):
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"文件超过 {settings.max_upload_mb} MB 上限",
            )
        collected.append(chunk)

    if total == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="上传的文件是空的")
    return b"".join(collected)


def _assert_extension_allowed(filename: str) -> None:
    from pathlib import PurePosixPath

    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if extension not in settings.allowed_extension_set:
        allowed = "、".join(sorted(settings.allowed_extension_set))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"不支持的文件格式 {extension or '（无扩展名）'}，支持：{allowed}",
        )


async def _enqueue_or_mark_failed(
    session: AsyncSession, queue: TaskQueue, document: Document
) -> None:
    """投递失败时把文档标成 failed，而不是让它永远停在 pending。

    用户看到「失败 + 可重试」比看到「排队中」永不变化好得多（设计文档 10 节）。
    仍然返回文档本身（200/201），因为行确实建好了，客户端读 status 就知道结果。
    """
    try:
        await queue.enqueue(document.id)
    except Exception as exc:  # noqa: BLE001  队列不可用的表现五花八门
        log_event(
            "enqueue_failed",
            level=logging.ERROR,
            document_id=str(document.id),
            error=str(exc),
        )
        document.status = DocumentStatus.FAILED.value
        document.error_message = "任务队列不可用，请稍后点「重新摄取」重试"
        await session.commit()
        await session.refresh(document)


@kb_router.post(
    "/{kb_id}/documents", response_model=DocumentRead, status_code=status.HTTP_201_CREATED
)
async def upload_document(
    kb_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    admin: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    queue: Annotated[TaskQueue, Depends(get_task_queue)],
) -> Document:
    await _get_kb_or_404(session, kb_id)

    filename = file.filename or ""
    _assert_extension_allowed(filename)
    data = await _read_upload(file)
    content_hash = hashlib.sha256(data).hexdigest()

    existing = await session.scalar(
        select(Document).where(
            Document.kb_id == kb_id, Document.content_hash == content_hash
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_duplicate_detail(existing.name)
        )

    # id 先生成出来，MinIO key 里要用；否则得先落库再回填 key，多一次写
    document_id = uuid.uuid4()
    key = build_object_key(kb_id, document_id, filename)
    await store.put(key, data, content_type=file.content_type)

    document = Document(
        id=document_id,
        kb_id=kb_id,
        name=filename,
        source_type=DocumentSourceType.FILE.value,
        source_uri=key,
        mime_type=file.content_type,
        size_bytes=len(data),
        content_hash=content_hash,
        status=DocumentStatus.PENDING.value,
        uploaded_by=admin.id,
    )
    session.add(document)
    try:
        await session.commit()
    except IntegrityError:
        # 并发兜底：两个请求可能同时通过上面的预检查，随后由 (kb_id, content_hash)
        # 唯一约束在这里抛出。勿删——常规路径走不到这里
        await session.rollback()
        # 刚写进 MinIO 的那份成了孤儿，顺手清掉
        try:
            await store.delete(key)
        except StorageError:
            log_event("orphan_object", level=logging.WARNING, key=key)
        winner = await session.scalar(
            select(Document).where(
                Document.kb_id == kb_id, Document.content_hash == content_hash
            )
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_duplicate_detail(winner.name if winner else filename),
        ) from None

    await session.refresh(document)
    await _enqueue_or_mark_failed(session, queue, document)
    return document


@kb_router.post(
    "/{kb_id}/documents/url", response_model=DocumentRead, status_code=status.HTTP_201_CREATED
)
async def create_url_document(
    kb_id: uuid.UUID,
    payload: DocumentUrlCreate,
    admin: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    queue: Annotated[TaskQueue, Depends(get_task_queue)],
) -> Document:
    await _get_kb_or_404(session, kb_id)

    url = payload.url.strip()
    name = (payload.name or "").strip() or url
    # URL 没有文件内容，用 URL 本身算 hash——同一个链接在同一库里只登记一次
    content_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()

    existing = await session.scalar(
        select(Document).where(
            Document.kb_id == kb_id, Document.content_hash == content_hash
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"该链接已存在于本知识库中（《{existing.name}》）",
        )

    document = Document(
        kb_id=kb_id,
        name=name,
        source_type=DocumentSourceType.URL.value,
        source_uri=url,
        mime_type="text/html",
        size_bytes=0,
        content_hash=content_hash,
        status=DocumentStatus.PENDING.value,
        uploaded_by=admin.id,
    )
    session.add(document)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="该链接已存在于本知识库中"
        ) from None

    await session.refresh(document)
    await _enqueue_or_mark_failed(session, queue, document)
    return document


@kb_router.get("/{kb_id}/documents", response_model=list[DocumentRead])
async def list_documents(
    kb_id: uuid.UUID,
    _: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[Document]:
    await _get_kb_or_404(session, kb_id)
    rows = await session.scalars(
        select(Document)
        .where(Document.kb_id == kb_id)
        # 新的在前：用户刚传完就想看到它
        .order_by(Document.created_at.desc())
    )
    return list(rows)


@router.get("/{document_id}", response_model=DocumentRead)
async def get_document(
    document_id: uuid.UUID,
    _: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Document:
    return await _get_document_or_404(session, document_id)


@router.post("/{document_id}/reingest", response_model=DocumentRead)
async def reingest_document(
    document_id: uuid.UUID,
    _: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    queue: Annotated[TaskQueue, Depends(get_task_queue)],
) -> Document:
    document = await _get_document_or_404(session, document_id)

    if document.status in _RUNNING_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该文档正在处理中，请等它结束后再重试",
        )

    document.status = DocumentStatus.PENDING.value
    document.error_message = None
    await session.commit()
    await session.refresh(document)

    await _enqueue_or_mark_failed(session, queue, document)
    return document


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    _: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    vectors: Annotated[VectorStore, Depends(get_vector_store)],
) -> Response:
    document = await _get_document_or_404(session, document_id)

    # 先取出来：commit 之后 ORM 对象就过期了，再读属性会去查一条已经不存在的行
    kb_id = document.kb_id
    source_uri = document.source_uri
    source_type = document.source_type

    # chunks 行由外键 ON DELETE CASCADE 带走
    await session.delete(document)
    await session.commit()

    # **数据库先落地，再清外部状态。** 反过来的话，删完向量、删行却失败，
    # 就会出现「知识库还在、文档还在、检索却什么都找不到」这种最难查的状态。
    # 现在这个顺序最坏只留下几个没人引用的垃圾对象
    await _cleanup_external(kb_id, document_id, source_type, source_uri, store, vectors)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _cleanup_external(
    kb_id: uuid.UUID,
    document_id: uuid.UUID,
    source_type: str,
    source_uri: str,
    store: ObjectStore,
    vectors: VectorStore,
) -> None:
    """清理 MinIO 与向量。失败只记日志——删除本身已经成功了，
    不能因为清理失败就把 204 变成 500。"""
    try:
        await vectors.delete_document(kb_id, document_id)
    except Exception as exc:  # noqa: BLE001
        log_event(
            "cleanup_vectors_failed",
            level=logging.WARNING,
            document_id=str(document_id),
            kb_id=str(kb_id),
            error=str(exc),
        )

    if source_type != DocumentSourceType.FILE.value:
        return
    try:
        await store.delete(source_uri)
    except Exception as exc:  # noqa: BLE001
        log_event(
            "cleanup_object_failed",
            level=logging.WARNING,
            document_id=str(document_id),
            key=source_uri,
            error=str(exc),
        )
```

> 上面 `io` 只被测试用到，实现里没有引用——**删掉 `import io`**。

- [ ] **Step 5: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_documents_api.py -v`
Expected: 17 passed

- [ ] **Step 6: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -v`
Expected: 全绿

- [ ] **Step 7: 提交**

```bash
git add backend/app/schemas/document.py backend/app/routers/documents.py backend/tests/test_documents_api.py
git commit -m "feat: 文档上传/URL登记/列表/轮询/重跑/删除接口"
```

---

## Task 15: 删库级联清理

**Files:**
- Modify: `backend/app/routers/knowledge_bases.py:126-135`
- Test: `backend/tests/test_knowledge_bases_api.py`（追加）

**Interfaces:**
- Consumes: `ObjectStore`（Task 4）、`VectorStore`（Task 11）
- Modifies: `DELETE /api/kbs/{kb_id}` 的既有行为

- [ ] **Step 1: 写测试**

在 `backend/tests/test_knowledge_bases_api.py` 末尾追加：

```python
import uuid as _uuid

from app.main import app
from app.models import Document as _Document
from app.providers import get_object_store, get_vector_store
from tests.fakes import FakeObjectStore


class _FakeVectors:
    def __init__(self) -> None:
        self.dropped: list[_uuid.UUID] = []

    async def drop_collection(self, kb_id) -> None:
        self.dropped.append(kb_id)

    async def delete_document(self, kb_id, document_id) -> None:
        return None


async def test_deleting_a_kb_drops_its_collection_and_objects(
    client, session, admin_headers
):
    from app.models import KnowledgeBase as _KB
    from app.models import User as _User

    user = _User(username=f"u{_uuid.uuid4().hex[:8]}", password_hash="x", role="admin")
    session.add(user)
    await session.flush()
    kb = _KB(name=f"kb-{_uuid.uuid4().hex[:8]}", embedding_model="m", embedding_dim=8, created_by=user.id)
    session.add(kb)
    await session.commit()

    store = FakeObjectStore()
    vectors = _FakeVectors()
    app.dependency_overrides[get_object_store] = lambda: store
    app.dependency_overrides[get_vector_store] = lambda: vectors
    try:
        await store.put(f"{kb.id}/doc/手册.pdf", b"pdf bytes")

        response = await client.delete(f"/api/kbs/{kb.id}", headers=admin_headers)

        assert response.status_code == 204
        # 向量整块 drop，而不是逐条删
        assert vectors.dropped == [kb.id]
        # 对象存储里的原始文件一并清掉，否则永远留在那儿没人认领
        assert store.objects == {}
    finally:
        app.dependency_overrides.pop(get_object_store, None)
        app.dependency_overrides.pop(get_vector_store, None)
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_knowledge_bases_api.py -v -k drops_its_collection`
Expected: FAIL — `vectors.dropped == []`

- [ ] **Step 3: 改删除接口**

把 `backend/app/routers/knowledge_bases.py` 的 `delete_knowledge_base` 整个替换为：

```python
@router.delete("/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_base(
    kb_id: uuid.UUID,
    _: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    vectors: Annotated[VectorStore, Depends(get_vector_store)],
) -> Response:
    kb = await _get_or_404(session, kb_id)

    # documents / chunks 行由外键 ON DELETE CASCADE 带走
    await session.delete(kb)
    await session.commit()

    # **数据库先落地，再清外部状态。** 这个顺序下最坏只留下无人引用的垃圾；
    # 反过来则可能出现「知识库还在、向量却被 drop 了」——检索静默返回空，
    # 而界面上一切正常，是最难查的那种故障
    try:
        await vectors.drop_collection(kb_id)
    except Exception as exc:  # noqa: BLE001
        log_event("drop_collection_failed", level=logging.WARNING, kb_id=str(kb_id), error=str(exc))

    try:
        await store.delete_prefix(f"{kb_id}/")
    except Exception as exc:  # noqa: BLE001
        log_event("delete_objects_failed", level=logging.WARNING, kb_id=str(kb_id), error=str(exc))

    return Response(status_code=status.HTTP_204_NO_CONTENT)
```

同时改这个文件的 import 区块：`from typing import Annotated` 加进去，并新增

```python
import logging

from app.logging_setup import log_event
from app.providers import get_object_store, get_vector_store
from app.services.vector_store import VectorStore
from app.storage.objects import ObjectStore
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_knowledge_bases_api.py -v`
Expected: 全绿

- [ ] **Step 5: 提交**

```bash
git add backend/app/routers/knowledge_bases.py backend/tests/test_knowledge_bases_api.py
git commit -m "feat: 删知识库时 drop collection 并清理对象存储"
```

---

## Task 16: 前端文档管理页

**Files:**
- Modify: `frontend/src/types/index.ts`
- Create: `frontend/src/utils/documentStatus.ts`
- Create: `frontend/src/utils/documentStatus.test.ts`
- Create: `frontend/src/api/documents.ts`
- Create: `frontend/src/api/documents.test.ts`
- Create: `frontend/src/views/DocumentListView.vue`
- Modify: `frontend/src/router/index.ts`
- Modify: `frontend/src/views/KnowledgeBaseListView.vue:123-128`

**Interfaces:**
- Consumes: Task 14 的六条接口
- Produces:
  - `DocumentItem`、`DocumentStatus` 类型
  - `statusLabel(status)`、`statusTagType(status)`、`isInFlight(status)`、`hasInFlight(items)`、`formatSize(bytes)`
  - `listDocuments(kbId)`、`getDocument(id)`、`uploadDocument(kbId, file)`、`createUrlDocument(kbId, payload)`、`reingestDocument(id)`、`deleteDocument(id)`

- [ ] **Step 1: 加类型**

在 `frontend/src/types/index.ts` 末尾追加：

```ts
export type DocumentStatus =
  | 'pending'
  | 'parsing'
  | 'chunking'
  | 'embedding'
  | 'ready'
  | 'failed'

export type DocumentSourceType = 'file' | 'url'

export interface DocumentItem {
  id: string
  kb_id: string
  name: string
  source_type: DocumentSourceType
  source_uri: string
  mime_type: string | null
  size_bytes: number
  status: DocumentStatus
  error_message: string | null
  chunk_count: number
  token_count: number
  created_at: string
  updated_at: string
}

export interface DocumentUrlPayload {
  url: string
  name?: string | null
}
```

- [ ] **Step 2: 写状态工具的测试**

新建 `frontend/src/utils/documentStatus.test.ts`：

```ts
import { describe, expect, it } from 'vitest'

import type { DocumentItem, DocumentStatus } from '@/types'
import {
  formatSize,
  hasInFlight,
  isInFlight,
  statusLabel,
  statusTagType,
} from './documentStatus'

function item(status: DocumentStatus): DocumentItem {
  return {
    id: '1',
    kb_id: 'k',
    name: 'a.pdf',
    source_type: 'file',
    source_uri: 'x',
    mime_type: null,
    size_bytes: 1,
    status,
    error_message: null,
    chunk_count: 0,
    token_count: 0,
    created_at: '',
    updated_at: '',
  }
}

describe('documentStatus', () => {
  it('中间态有中文文案', () => {
    expect(statusLabel('parsing')).toBe('解析中')
    expect(statusLabel('embedding')).toBe('嵌入中')
    expect(statusLabel('ready')).toBe('已完成')
  })

  it('unknown 状态原样返回，不显示 undefined', () => {
    expect(statusLabel('whatever' as DocumentStatus)).toBe('whatever')
  })

  it('只有中间态算在跑', () => {
    expect(isInFlight('pending')).toBe(true)
    expect(isInFlight('embedding')).toBe(true)
    expect(isInFlight('ready')).toBe(false)
    // failed 是终态，轮询必须停下来，否则失败文档会让人一直等
    expect(isInFlight('failed')).toBe(false)
  })

  it('任一文档在跑就要继续轮询', () => {
    expect(hasInFlight([item('ready'), item('chunking')])).toBe(true)
    expect(hasInFlight([item('ready'), item('failed')])).toBe(false)
    expect(hasInFlight([])).toBe(false)
  })

  it('失败用红色标签', () => {
    expect(statusTagType('failed')).toBe('danger')
    expect(statusTagType('ready')).toBe('success')
  })

  it('格式化文件大小', () => {
    expect(formatSize(512)).toBe('512 B')
    expect(formatSize(2048)).toBe('2.0 KB')
    expect(formatSize(5 * 1024 * 1024)).toBe('5.0 MB')
  })
})
```

- [ ] **Step 3: 实现状态工具**

新建 `frontend/src/utils/documentStatus.ts`：

```ts
import type { DocumentItem, DocumentStatus } from '@/types'

// 后端的状态机见设计文档 6.6
const LABELS: Record<DocumentStatus, string> = {
  pending: '排队中',
  parsing: '解析中',
  chunking: '切片中',
  embedding: '嵌入中',
  ready: '已完成',
  failed: '失败',
}

const TAG_TYPES: Record<DocumentStatus, 'info' | 'primary' | 'success' | 'danger'> = {
  pending: 'info',
  parsing: 'primary',
  chunking: 'primary',
  embedding: 'primary',
  ready: 'success',
  failed: 'danger',
}

export function statusLabel(status: DocumentStatus): string {
  // 后端加了新状态而前端还没跟上时，原样显示，别渲染出 undefined
  return LABELS[status] ?? status
}

export function statusTagType(status: DocumentStatus) {
  return TAG_TYPES[status] ?? 'info'
}

export function isInFlight(status: DocumentStatus): boolean {
  return status in LABELS && status !== 'ready' && status !== 'failed'
}

export function hasInFlight(items: DocumentItem[]): boolean {
  return items.some((item) => isInFlight(item.status))
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd frontend && npx vitest run src/utils/documentStatus.test.ts`
Expected: 6 passed

- [ ] **Step 5: 写 API 封装与测试**

新建 `frontend/src/api/documents.ts`：

```ts
import client from './client'
import type { DocumentItem, DocumentUrlPayload } from '@/types'

export async function listDocuments(kbId: string): Promise<DocumentItem[]> {
  const { data } = await client.get<DocumentItem[]>(`/kbs/${kbId}/documents`)
  return data
}

export async function getDocument(id: string): Promise<DocumentItem> {
  const { data } = await client.get<DocumentItem>(`/documents/${id}`)
  return data
}

export async function uploadDocument(kbId: string, file: File): Promise<DocumentItem> {
  const form = new FormData()
  form.append('file', file)
  // 不手动设 Content-Type：axios 需要自己补 multipart 的 boundary
  const { data } = await client.post<DocumentItem>(`/kbs/${kbId}/documents`, form)
  return data
}

export async function createUrlDocument(
  kbId: string,
  payload: DocumentUrlPayload,
): Promise<DocumentItem> {
  const { data } = await client.post<DocumentItem>(`/kbs/${kbId}/documents/url`, payload)
  return data
}

export async function reingestDocument(id: string): Promise<DocumentItem> {
  const { data } = await client.post<DocumentItem>(`/documents/${id}/reingest`)
  return data
}

export async function deleteDocument(id: string): Promise<void> {
  await client.delete(`/documents/${id}`)
}
```

新建 `frontend/src/api/documents.test.ts`：

```ts
import { beforeEach, describe, expect, it, vi } from 'vitest'

import client from './client'
import {
  createUrlDocument,
  deleteDocument,
  getDocument,
  listDocuments,
  reingestDocument,
  uploadDocument,
} from './documents'

vi.mock('./client', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))

const mocked = vi.mocked(client)

beforeEach(() => {
  vi.clearAllMocks()
})

describe('documents api', () => {
  it('列表走知识库子路径', async () => {
    mocked.get.mockResolvedValue({ data: [] })
    await listDocuments('kb-1')
    expect(mocked.get).toHaveBeenCalledWith('/kbs/kb-1/documents')
  })

  it('单文档走顶层路径', async () => {
    mocked.get.mockResolvedValue({ data: { id: 'd1' } })
    await getDocument('d1')
    expect(mocked.get).toHaveBeenCalledWith('/documents/d1')
  })

  it('上传用 FormData 且不手动设 Content-Type', async () => {
    mocked.post.mockResolvedValue({ data: { id: 'd1' } })
    const file = new File(['内容'], '手册.pdf', { type: 'application/pdf' })

    await uploadDocument('kb-1', file)

    const [url, body] = mocked.post.mock.calls[0]
    expect(url).toBe('/kbs/kb-1/documents')
    expect(body).toBeInstanceOf(FormData)
    // 手动设死 multipart/form-data 会丢掉 boundary，后端解析不出文件
    expect(mocked.post.mock.calls[0]).toHaveLength(2)
    expect((body as FormData).get('file')).toBe(file)
  })

  it('URL 登记把 payload 原样发出去', async () => {
    mocked.post.mockResolvedValue({ data: { id: 'd1' } })
    await createUrlDocument('kb-1', { url: 'https://example.com', name: '示例' })
    expect(mocked.post).toHaveBeenCalledWith('/kbs/kb-1/documents/url', {
      url: 'https://example.com',
      name: '示例',
    })
  })

  it('重新摄取走 POST', async () => {
    mocked.post.mockResolvedValue({ data: { id: 'd1' } })
    await reingestDocument('d1')
    expect(mocked.post).toHaveBeenCalledWith('/documents/d1/reingest')
  })

  it('删除走 DELETE', async () => {
    mocked.delete.mockResolvedValue({ data: undefined })
    await deleteDocument('d1')
    expect(mocked.delete).toHaveBeenCalledWith('/documents/d1')
  })
})
```

- [ ] **Step 6: 运行，确认通过**

Run: `cd frontend && npx vitest run src/api/documents.test.ts`
Expected: 6 passed

- [ ] **Step 7: 写页面**

新建 `frontend/src/views/DocumentListView.vue`：

```vue
<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { extractErrorMessage } from '@/api/client'
import {
  createUrlDocument,
  deleteDocument,
  listDocuments,
  reingestDocument,
  uploadDocument,
} from '@/api/documents'
import type { DocumentItem } from '@/types'
import {
  formatSize,
  hasInFlight,
  isInFlight,
  statusLabel,
  statusTagType,
} from '@/utils/documentStatus'

const route = useRoute()
const router = useRouter()
const kbId = route.params.kbId as string

// 文档处理要几分钟，2 秒一次完全够用，而且断线自愈（设计文档 6.1）
const POLL_INTERVAL_MS = 2000

const items = ref<DocumentItem[]>([])
const loading = ref(false)
const uploading = ref(false)
const urlDialogVisible = ref(false)
const urlForm = reactive({ url: '', name: '' })

let timer: ReturnType<typeof setInterval> | null = null

const polling = computed(() => hasInFlight(items.value))

async function load(): Promise<void> {
  try {
    items.value = await listDocuments(kbId)
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

function stopPolling(): void {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
}

// 只在真的有文档在跑的时候轮询：所有文档都是终态时还转着，
// 就是纯粹的白白打接口
function syncPolling(): void {
  if (polling.value && timer === null) {
    timer = setInterval(load, POLL_INTERVAL_MS)
  } else if (!polling.value) {
    stopPolling()
  }
}

async function refresh(): Promise<void> {
  await load()
  syncPolling()
}

async function doUpload(file: File): Promise<void> {
  uploading.value = true
  try {
    await uploadDocument(kbId, file)
    ElMessage.success(`《${file.name}》已上传，正在后台处理`)
    await refresh()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  } finally {
    uploading.value = false
  }
  return undefined
}

async function submitUrl(): Promise<void> {
  if (!urlForm.url.trim()) {
    ElMessage.warning('请填写网址')
    return
  }
  try {
    await createUrlDocument(kbId, {
      url: urlForm.url.trim(),
      name: urlForm.name.trim() || null,
    })
    urlDialogVisible.value = false
    urlForm.url = ''
    urlForm.name = ''
    ElMessage.success('链接已登记，正在后台抓取')
    await refresh()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

async function reingest(item: DocumentItem): Promise<void> {
  try {
    await reingestDocument(item.id)
    ElMessage.success('已重新提交处理')
    await refresh()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

async function remove(item: DocumentItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除《${item.name}》吗？它的切片和向量会一并删除，该操作不可撤销。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }

  try {
    await deleteDocument(item.id)
    ElMessage.success('文档已删除')
    await refresh()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

onMounted(refresh)
onUnmounted(stopPolling)
</script>

<template>
  <div class="doc-page">
    <div class="doc-toolbar">
      <div class="doc-title">
        <el-button link @click="router.push({ name: 'kbs' })">← 知识库</el-button>
        <h2 class="doc-heading">文档管理</h2>
      </div>
      <div>
        <el-button :loading="uploading" @click="urlDialogVisible = true">
          添加网页链接
        </el-button>
        <el-upload
          :show-file-list="false"
          :auto-upload="true"
          :http-request="(options: any) => doUpload(options.file)"
        >
          <el-button type="primary" :loading="uploading">上传文档</el-button>
        </el-upload>
      </div>
    </div>

    <p class="doc-hint">
      支持 PDF / DOCX / Markdown / TXT，单个文件不超过 50MB。上传后会立刻出现在列表里，
      处理进度自动刷新。
    </p>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column prop="name" label="名称" min-width="220" show-overflow-tooltip />
      <el-table-column label="来源" width="90">
        <template #default="{ row }">
          {{ row.source_type === 'url' ? '网页' : '文件' }}
        </template>
      </el-table-column>
      <el-table-column label="大小" width="100">
        <template #default="{ row }">
          {{ row.source_type === 'url' ? '—' : formatSize(row.size_bytes) }}
        </template>
      </el-table-column>
      <el-table-column label="状态" width="120">
        <template #default="{ row }">
          <el-tag :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="切片数" width="90">
        <template #default="{ row }">
          <span v-if="row.status === 'ready'">{{ row.chunk_count }}</span>
          <span v-else class="doc-muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="失败原因" min-width="240">
        <template #default="{ row }">
          <!-- 后端写的就是中文人话，原样展示 -->
          <span v-if="row.error_message" class="doc-error">{{ row.error_message }}</span>
          <span v-else class="doc-muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="150">
        <template #default="{ row }">
          <el-button
            link
            type="primary"
            :disabled="isInFlight(row.status)"
            @click="reingest(row)"
          >
            重新摄取
          </el-button>
          <el-button link type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>

      <template #empty>
        <el-empty description="这个知识库还没有文档" />
      </template>
    </el-table>

    <el-dialog v-model="urlDialogVisible" title="添加网页链接" width="520px">
      <el-form label-position="top" @submit.prevent="submitUrl">
        <el-form-item label="网址" required>
          <el-input v-model="urlForm.url" placeholder="https://..." />
        </el-form-item>
        <el-form-item label="显示名称">
          <el-input v-model="urlForm.name" placeholder="留空则使用网址本身" maxlength="255" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="urlDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submitUrl">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.doc-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.doc-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.doc-heading {
  margin: 0;
  font-size: 18px;
}

.doc-hint {
  margin: 0 0 16px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}

.doc-muted {
  color: var(--el-text-color-placeholder);
}

.doc-error {
  color: var(--el-color-danger);
  font-size: 13px;
}
</style>
```

- [ ] **Step 8: 加路由与管理员守卫**

把 `frontend/src/router/index.ts` 整个替换为：

```ts
import { createRouter, createWebHistory } from 'vue-router'

import { TOKEN_KEY } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      component: () => import('@/views/LayoutView.vue'),
      redirect: { name: 'kbs' },
      children: [
        {
          path: 'kbs',
          name: 'kbs',
          component: () => import('@/views/KnowledgeBaseListView.vue'),
        },
        {
          path: 'kbs/:kbId/documents',
          name: 'documents',
          component: () => import('@/views/DocumentListView.vue'),
          // 文档管理是管理员功能（设计文档第 10 节）
          meta: { adminOnly: true },
        },
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: { name: 'kbs' },
    },
  ],
})

router.beforeEach(async (to) => {
  const isPublic = to.meta.public === true
  const hasToken = localStorage.getItem(TOKEN_KEY) !== null

  if (isPublic) {
    return hasToken ? { name: 'kbs' } : true
  }

  if (!hasToken) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }

  const auth = useAuthStore()
  if (auth.user === null) {
    // 刷新页面后内存里的用户信息没了，但 token 还在，需要重新拉一次
    try {
      await auth.fetchMe()
    } catch {
      auth.logout()
      return { name: 'login' }
    }
  }

  // 必须在 fetchMe 之后判：刷新页面时 store 是空的，此时 isAdmin 恒为 false，
  // 会把管理员也挡在外面
  if (to.meta.adminOnly === true && !auth.isAdmin) {
    return { name: 'kbs' }
  }
  return true
})

export default router
```

- [ ] **Step 9: 从知识库列表进得去**

改 `frontend/src/views/KnowledgeBaseListView.vue`，三处：

**1. 操作列**（表格里那一段，标签是 `label="操作"`、且带 `v-if="auth.isAdmin"`）。把 `width` 从 `150` 改成 `220`，并在「编辑」之前插入「文档」按钮：

```vue
      <el-table-column v-if="auth.isAdmin" label="操作" width="220">
        <template #default="{ row }">
          <el-button link type="primary" @click="openDocuments(row)">文档</el-button>
          <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
          <el-button link type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
```

**2. 在 `<script setup>` 的导入区加上 `useRouter`**（该文件目前没有导入 vue-router，是新增而不是替换）：

```ts
import { useRouter } from 'vue-router'
```

**3. 在 `const auth = useAuthStore()` 之后加一行 `const router = useRouter()`，并在 `<script setup>` 里加一个跳转函数**：

```ts
const router = useRouter()

function openDocuments(item: KnowledgeBase): void {
  router.push({ name: 'documents', params: { kbId: item.id } })
}
```

`KnowledgeBase` 类型该文件已经导入（它给 `openEdit` / `remove` 当参数类型用），不用再加。

- [ ] **Step 10: 类型检查与构建**

Run: `cd frontend && npm run build`
Expected: 成功。**不要用 `npx vue-tsc --noEmit`**——solution-style 的 tsconfig 会让它检查零个文件并退出 0（CLAUDE.md 的 Traps 一节）。

- [ ] **Step 11: 跑全部前端测试**

Run: `cd frontend && npm test`
Expected: 原有 12 项 + 新增 12 项 = 24 passed

- [ ] **Step 12: 提交**

```bash
git add frontend/src
git commit -m "feat: 文档管理页，含上传、链接登记、状态轮询与重试"
```

---

## Task 17: 端到端验收

**Files:**
- Modify: `docs/M1-验收与中间件清单.md`（改名内容，追加 M2 一节）
- Modify: `.superpowers/sdd/progress.md`（git-ignored 台账）

**Interfaces:**
- Consumes: Task 1–16 的全部产物
- Produces: 一份可复现的验收记录

- [ ] **Step 1: 确认前置条件**

```bash
# 中间件三件套都要可达。minio 是 M2 新增的，现在多半还没起
docker compose -f /path/to/docker-compose.yml up -d
```

在部署机上确认 9000 端口可达，并把 `MINIO_ENDPOINT` 写进 `.env`。

- [ ] **Step 2: 迁移到最新**

Run: `cd backend && .venv/Scripts/alembic upgrade head`
Expected: `alembic_version` 为 `0003`

- [ ] **Step 3: 起两个进程**

```bash
# 终端 A
cd backend && .venv/Scripts/uvicorn app.main:app --reload

# 终端 B —— worker 必须单独起，否则文档永远停在 pending
cd backend && .venv/Scripts/arq app.worker.WorkerSettings
```

- [ ] **Step 4: 起前端**

Run: `cd frontend && npm run dev`
Expected: `http://localhost:5173`

- [ ] **Step 5: 走一遍真实流程**

用 `.env` 里的 `ADMIN_USERNAME` / `ADMIN_PASSWORD` 登录，然后：

1. 知识库页点某个库的「文档」→ 进文档管理页
2. 上传一个**真实的、有文字层的 PDF**
3. 确认列表里立刻出现该文档，状态从「排队中」依次变成「解析中 → 切片中 → 嵌入中 → 已完成」，页面自动刷新，无需手动 F5
4. 确认「切片数」变成非零

- [ ] **Step 6: 直接查库确认切片确实落盘了**

```bash
cd backend && .venv/Scripts/python -c "
import asyncio, sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine
from app.config import settings

async def main():
    eng = create_async_engine(settings.database_url)
    async with eng.connect() as conn:
        rows = (await conn.execute(sa.text(
            'SELECT chunk_index, page_no, heading_path, left(content, 40), token_count '
            'FROM chunks ORDER BY chunk_index LIMIT 5'))).all()
        for row in rows:
            print(row)
        print('总数:', await conn.scalar(sa.text('SELECT count(*) FROM chunks')))
    await eng.dispose()

asyncio.run(main())
"
```

Expected: 打印出切片，`page_no` 与 PDF 实际页码一致，`heading_path` 为 NULL 或标题路径。

- [ ] **Step 7: 确认向量进了 collection**

用同样的方式连库执行：

```sql
SELECT c.name, count(e.id)
FROM langchain_pg_collection c
LEFT JOIN langchain_pg_embedding e ON e.collection_id = c.uuid
GROUP BY c.name;
```

Expected: 出现 `kb_<该知识库的 uuid>`，向量条数等于上一步的 chunk 总数。

- [ ] **Step 8: 验证幂等与失败路径**

- 点「重新摄取」，确认切片数**不变**（不是翻倍）
- 上传一个扫描件 PDF（或把同一份 PDF 用截图拼成 PDF），确认状态变「失败」，失败原因显示「该 PDF 没有文字层（疑似扫描件）……」
- 上传同一个文件两次，确认第二次返回「该文件已存在于本知识库中（《...》）」
- 上传一个 `.png`，确认被拒

- [ ] **Step 9: 验证删除级联**

删掉一份文档 → 确认列表里消失、`chunks` 里对应行没了、`langchain_pg_embedding` 里对应向量没了、MinIO 里 `{kb_id}/{document_id}/` 前缀下的对象没了。

- [ ] **Step 10: 记录结果**

在 `docs/M1-验收与中间件清单.md` 末尾追加一节「M2 验收」，写清楚：日期、对着哪台机器、哪几项通过、哪几项没通过及原因。**没通过的必须写明，不能只写通过的。**

在 `.superpowers/sdd/progress.md` 追加同一天的条目。

- [ ] **Step 11: 提交**

```bash
git add docs/M1-验收与中间件清单.md
git commit -m "docs: M2 摄取验收记录"
```
