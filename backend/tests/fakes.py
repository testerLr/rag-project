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

    async def embed(self, texts: list[str], *, on_progress=None) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail_with is not None:
            # 在产出任何向量**之前**抛——摄取侧因此看不到嵌入阶段的中间进度，
            # 这正是 test_failed_embedding_keeps_the_progress_it_reached 要的
            raise self.fail_with
        vectors = FakeEmbeddings(self.dim).embed_documents(texts)
        if on_progress is not None:
            await on_progress(len(vectors), len(texts))
        return vectors


class FakeTaskQueue:
    """记录被投递的文档 id，不碰 Redis。"""

    def __init__(self) -> None:
        self.enqueued: list[uuid.UUID] = []

    async def enqueue(self, document_id: uuid.UUID) -> None:
        self.enqueued.append(document_id)


def make_metadata(document_id: str, chunk_id: str, **extra: Any) -> dict[str, Any]:
    return {"document_id": document_id, "chunk_id": chunk_id, **extra}
