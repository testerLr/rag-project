from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.routers import auth, knowledge_bases, users
from app.seed import ensure_admin_user


@asynccontextmanager
async def lifespan(app: FastAPI):
    await ensure_admin_user()
    yield


app = FastAPI(title="RAG 知识库平台", lifespan=lifespan)

app.include_router(auth.router, prefix="/api/auth", tags=["认证"])
app.include_router(users.router, prefix="/api/users", tags=["用户"])
app.include_router(knowledge_bases.router, prefix="/api/kbs", tags=["知识库"])


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
