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
from app.services.chat import ChatClient, build_chat_client
from app.services.embedding import Embedder, EmbeddingClient
from app.services.rerank import Reranker, build_reranker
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


def get_reranker() -> Reranker:
    return build_reranker()


def get_chat_client() -> ChatClient:
    return build_chat_client()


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
