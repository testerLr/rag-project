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
