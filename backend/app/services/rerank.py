"""重排客户端（阿里云百炼 DashScope 原生接口）。

刻意不套 OpenAI 兼容层：DashScope 的重排请求是 `input.query` + `input.documents`，
响应是 `output.results[]`，和 OpenAI 的 embedding/chat 结构都不一样。
硬套一层适配只会让两边的错误信息互相污染。

**这里返回的 score 是相关度，越大越相关。**
和召回阶段的余弦距离方向相反——见 app/services/retrieval.py 顶部说明。
"""

import logging
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.config import RERANK_ENDPOINT, settings
from app.logging_setup import log_event

_REQUEST_TIMEOUT_SECONDS = 30.0


class RerankError(Exception):
    """重排失败。message 必须是中文人话。

    调用方（retrieval.py）**必须**捕获它并降级，不能让它冒泡成 5xx——
    重排是外部 HTTP 调用，它挂了不该让整个问答功能不可用。
    """


@dataclass(frozen=True)
class RerankHit:
    """一条重排结果。

    index 是**该文档在传入 documents 数组里的原始下标**，不是排名。
    结果已按 score 降序排好，用 index 映射回切片对象。
    """

    index: int
    score: float


class Reranker(Protocol):
    async def rerank(self, query: str, documents: list[str]) -> list[RerankHit]: ...


class DashScopeReranker:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        top_n: int | None = None,
        timeout: float = _REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self._api_key = api_key if api_key is not None else settings.effective_rerank_api_key
        self._model = model or settings.rerank_model
        self._top_n = top_n or settings.rerank_top_n
        self._client = httpx.AsyncClient(timeout=timeout)
        # 上一次调用的 token 用量。30 条候选约 2500 token，是每次提问的固定开销，
        # 设计文档 8 节要求在日志里单独记它，便于发现它在成本里的占比。
        # 厂商没返回 usage 时保持 None——不能因此让问答失败
        self.last_usage: dict[str, int] | None = None

    async def rerank(self, query: str, documents: list[str]) -> list[RerankHit]:
        if not documents:
            return []
        if not self._api_key:
            raise RerankError(
                "重排模型 API Key 未配置。这是服务端配置问题，请联系管理员"
            )

        self.last_usage = None

        payload = {
            "model": self._model,
            "input": {"query": query, "documents": documents},
            "parameters": {
                # 传超过文档数会被厂商判为参数错误，得先夹一下
                "top_n": min(self._top_n, len(documents)),
                "return_documents": False,
            },
        }

        try:
            response = await self._client.post(
                RERANK_ENDPOINT,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
            )
        except Exception as exc:  # noqa: BLE001  超时 / DNS / TLS 都从这里出
            raise RerankError(f"重排服务调用失败：{exc}") from exc

        if response.status_code != 200:
            raise RerankError(
                f"重排服务返回错误（HTTP {response.status_code}）：{response.text[:200]}"
            )

        try:
            body = response.json()
            results = body["output"]["results"]
        except (ValueError, KeyError, TypeError) as exc:
            raise RerankError(f"重排服务返回了无法解析的结果：{exc}") from exc

        usage = body.get("usage")
        if isinstance(usage, dict):
            # DashScope 的字段名是 total_tokens；不同版本可能给 input/output 拆分
            tokens = usage.get("total_tokens")
            if tokens is None:
                tokens = (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)
            self.last_usage = {"total_tokens": int(tokens)}

        hits = _parse_hits(results)
        # 厂商返回时已排好序，这里再排一次是为了不依赖它的顺序保证——
        # 排错方向的代价是检索结果整体颠倒，且不会报错
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits


def _parse_hits(results: Any) -> list[RerankHit]:
    """把厂商的 results 数组转成 `RerankHit`，**丢不掉任何一条不该丢的**。

    这里刻意不用列表推导加下标取值：`results` 是**外部服务的输出**，
    `index` 可能是字符串、浮点、甚至 null。不校验的话，
    `retrieve()` 里那句 `0 <= hit.index < len(candidates)` 会直接抛 TypeError，
    整次问答变成「服务暂时不可用」——而设计文档 11 节的要求是丢弃脏数据、
    照常回答。

    越界在这里**不**判断：那需要知道候选集长度，是调用方的事（`retrieve()` 会判并记日志）。
    这里只管类型。
    """
    if not isinstance(results, list):
        raise RerankError("重排服务返回了无法解析的结果：results 不是数组")

    hits: list[RerankHit] = []
    for item in results:
        if not isinstance(item, dict):
            log_event("rerank_hit_malformed", level=logging.ERROR, reason="不是对象", item=str(item))
            continue
        index = item.get("index")
        score = item.get("relevance_score")
        # bool 是 int 的子类，得显式排掉——True 当下标用不会报错，只会静默取第 1 条
        if isinstance(index, bool) or not isinstance(index, int):
            log_event(
                "rerank_hit_malformed",
                level=logging.ERROR,
                reason="index 不是整数",
                index=repr(index),
            )
            continue
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            log_event(
                "rerank_hit_malformed",
                level=logging.ERROR,
                reason="relevance_score 不是数字",
                score=repr(score),
            )
            continue
        hits.append(RerankHit(index=index, score=float(score)))
    return hits


def build_reranker() -> DashScopeReranker:
    return DashScopeReranker()
