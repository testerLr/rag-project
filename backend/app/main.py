from fastapi import FastAPI

app = FastAPI(title="RAG 知识库平台")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
