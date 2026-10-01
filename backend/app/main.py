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
