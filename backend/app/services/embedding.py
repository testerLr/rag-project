"""嵌入客户端。

只用 OpenAI 兼容协议，所以换厂商是改配置不是改代码。但 **base_url 和 key
必须来自 `EMBEDDING_*` 那一套**——它和对话模型是两家厂商（设计文档 13 节），
复用 `LLM_*` 会直接 401。
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from openai import AsyncOpenAI

from app.config import settings
from app.logging_setup import log_event

# 首次退避秒数，每次翻倍：1s / 2s / 4s
_INITIAL_BACKOFF_SECONDS = 1.0


class EmbeddingError(Exception):
    """嵌入失败。message 必须是中文人话，会写进 documents.error_message。"""


# （已处理数, 总数）→ 协程。摄取侧用它把「嵌入中」的百分比写进 documents.progress
ProgressCallback = Callable[[int, int], Awaitable[None]]


class Embedder(Protocol):
    async def embed(
        self, texts: list[str], *, on_progress: ProgressCallback | None = None
    ) -> list[list[float]]: ...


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

    async def embed(
        self, texts: list[str], *, on_progress: ProgressCallback | None = None
    ) -> list[list[float]]:
        if not texts:
            # 空输入直接早返回：不能报一个 (0, 0) 出去，那会让摄取侧算除零
            return []
        if not self._api_key:
            raise EmbeddingError(
                "嵌入模型 API Key 未配置。这是服务端配置问题，不是文档问题，请联系管理员"
            )

        total = len(texts)
        vectors: list[list[float]] = []
        for start in range(0, total, self._batch_size):
            vectors.extend(await self._embed_batch(texts[start : start + self._batch_size]))
            if on_progress is not None:
                # 报 len(vectors) 而不是 start + 批次大小：批次中途抛错时
                # 不会报出一个虚高的进度
                await on_progress(len(vectors), total)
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
