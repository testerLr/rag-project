from contextlib import asynccontextmanager

from arq import create_pool
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.errors import humanize_validation_errors
from app.logging_setup import configure_logging
from app.providers import ArqTaskQueue
from app.routers import auth, chat, documents, knowledge_bases, users
from app.seed import ensure_admin_user
from app.worker import WorkerSettings


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    await ensure_admin_user()

    # Redis 不可用就让启动失败：任务投不出去的情况下，上传接口收下的文档
    # 会永远停在 pending，用户看到的是一堆不会动的转圈——比启动直接报错难查得多
    pool = await create_pool(WorkerSettings.redis_settings)
    app.state.task_queue = ArqTaskQueue(pool)
    try:
        yield
    finally:
        await pool.aclose()


app = FastAPI(title="RAG 知识库平台", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """把 FastAPI 默认的英文校验错误换成中文。

    返回的 detail 是**字符串**而不是原生的数组。前端的 `extractDetail` 两种都认，
    所以这不破坏任何调用方；而其他消费方（curl、日志）读到的至少是一句能看懂的话。

    前端的前置校验是体验，不是防线——任何直接调 API 的路径都会走到这里。
    """
    return JSONResponse(
        status_code=422,
        content={"detail": humanize_validation_errors(exc.errors())},
    )


app.include_router(auth.router, prefix="/api/auth", tags=["认证"])
app.include_router(users.router, prefix="/api/users", tags=["用户"])
app.include_router(knowledge_bases.router, prefix="/api/kbs", tags=["知识库"])
app.include_router(documents.kb_router, prefix="/api/kbs", tags=["文档"])
app.include_router(documents.router, prefix="/api/documents", tags=["文档"])
app.include_router(chat.router, prefix="/api", tags=["问答"])


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
