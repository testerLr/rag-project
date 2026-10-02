import pytest

from app.services.rerank import DashScopeReranker, RerankError, RERANK_ENDPOINT


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _FakeClient:
    """替掉 httpx.AsyncClient。测试里绝不发真实网络请求。"""

    def __init__(self, outcome) -> None:
        self.outcome = outcome
        self.calls: list[dict] = []

    async def post(self, url, *, json=None, headers=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _reranker(outcome, **kwargs) -> tuple[DashScopeReranker, _FakeClient]:
    reranker = DashScopeReranker(api_key="stub-key", model="stub-rerank", top_n=5, **kwargs)
    client = _FakeClient(outcome)
    reranker._client = client
    return reranker, client


def _ok(results: list[dict]) -> _FakeResponse:
    return _FakeResponse(200, {"output": {"results": results}})


def test_endpoint_is_the_hardcoded_dashscope_native_url():
    # 它和嵌入的 /compatible-mode/v1 不是同一个根路径，拼不出来
    assert RERANK_ENDPOINT == (
        "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
    )


async def test_returns_hits_sorted_by_relevance_descending():
    reranker, _ = _reranker(
        _ok(
            [
                {"index": 2, "relevance_score": 0.9},
                {"index": 0, "relevance_score": 0.5},
            ]
        )
    )
    hits = await reranker.rerank("问题", ["甲", "乙", "丙"])

    assert [hit.index for hit in hits] == [2, 0]
    assert hits[0].score == 0.9


async def test_sends_the_documented_request_shape():
    reranker, client = _reranker(_ok([{"index": 0, "relevance_score": 0.5}]))
    await reranker.rerank("部署怎么做", ["切片一", "切片二", "切片三", "切片四", "切片五"])

    body = client.calls[0]["json"]
    assert client.calls[0]["url"] == RERANK_ENDPOINT
    # DashScope 原生结构：input.query + input.documents，不是 OpenAI 的 input 数组
    assert body["model"] == "stub-rerank"
    assert body["input"]["query"] == "部署怎么做"
    assert body["input"]["documents"] == ["切片一", "切片二", "切片三", "切片四", "切片五"]
    assert body["parameters"]["top_n"] == 5


async def test_sends_bearer_token():
    reranker, client = _reranker(_ok([{"index": 0, "relevance_score": 0.5}]))
    await reranker.rerank("问题", ["甲"])
    assert client.calls[0]["headers"]["Authorization"] == "Bearer stub-key"


async def test_empty_documents_makes_no_request():
    reranker, client = _reranker(_ok([]))
    assert await reranker.rerank("问题", []) == []
    assert client.calls == []


async def test_non_200_raises_a_human_readable_error():
    reranker, _ = _reranker(_FakeResponse(429, text="rate limited"))
    with pytest.raises(RerankError) as excinfo:
        await reranker.rerank("问题", ["甲"])
    assert "重排" in str(excinfo.value)


async def test_network_exception_is_wrapped():
    reranker, _ = _reranker(TimeoutError("timed out"))
    with pytest.raises(RerankError, match="重排"):
        await reranker.rerank("问题", ["甲"])


async def test_malformed_body_raises_a_human_readable_error():
    reranker, _ = _reranker(_FakeResponse(200, {"output": {}}))
    with pytest.raises(RerankError, match="重排"):
        await reranker.rerank("问题", ["甲"])


async def test_missing_api_key_fails_without_a_request():
    reranker = DashScopeReranker(api_key="", model="m")
    client = _FakeClient(_ok([]))
    reranker._client = client
    with pytest.raises(RerankError) as excinfo:
        await reranker.rerank("问题", ["甲"])
    # 配置问题要说清楚，不能报一句笼统的失败
    assert "配置" in str(excinfo.value)
    assert client.calls == []


async def test_top_n_is_clamped_to_the_document_count():
    reranker, client = _reranker(_ok([{"index": 0, "relevance_score": 0.5}]))
    await reranker.rerank("问题", ["甲", "乙"])
    # top_n=5 但只有 2 篇——不能传 5，厂商会报参数错误
    assert client.calls[0]["json"]["parameters"]["top_n"] == 2
