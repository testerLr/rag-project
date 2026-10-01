from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.routers import auth
from app.seed import ensure_admin_user


@asynccontextmanager
async def lifespan(app: FastAPI):
    await ensure_admin_user()
    yield


app = FastAPI(title="RAG 知识库平台", lifespan=lifespan)

app.include_router(auth.router, prefix="/api/auth", tags=["认证"])


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
