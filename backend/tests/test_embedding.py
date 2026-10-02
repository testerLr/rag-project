from types import SimpleNamespace

import pytest

from app.services.embedding import EmbeddingClient, EmbeddingError


class _StubEmbeddings:
    """替掉 openai SDK 的 embeddings 资源。测试里绝不发真实请求。"""

    def __init__(self, outcomes: list) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[list[str]] = []
        self.models: list[str] = []

    async def create(self, *, model, input):
        self.calls.append(list(input))
        self.models.append(model)
        # 没有预排结果就默认成功——分批测试只关心 call 数与 model 名
        if not self._outcomes:
            return SimpleNamespace(
                data=[SimpleNamespace(embedding=[float(i)] * 4) for i in range(len(input))]
            )
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(
            data=[SimpleNamespace(embedding=[float(i)] * 4) for i in range(len(input))]
        )


def _client(outcomes: list, *, batch_size: int = 20, max_retries: int = 3) -> tuple:
    client = EmbeddingClient(
        base_url="http://stub",
        api_key="stub-key",
        model="stub-model",
        batch_size=batch_size,
        max_retries=max_retries,
    )
    stub = _StubEmbeddings(outcomes)
    client._client.embeddings = stub
    return client, stub


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    # 退避睡眠在测试里没有意义，只会让测试变慢
    import app.services.embedding as module

    async def _instant(_seconds: float) -> None:
        return None

    monkeypatch.setattr(module.asyncio, "sleep", _instant)


async def test_returns_one_vector_per_text():
    client, _ = _client([None])
    vectors = await client.embed(["甲", "乙", "丙"])
    assert len(vectors) == 3


async def test_splits_into_batches_at_the_configured_size():
    client, stub = _client([None, None], batch_size=20)
    await client.embed([f"文本{i}" for i in range(45)])
    # 45 条、批大小 20 -> 20 / 20 / 5。厂商硬上限超了直接 400，不会自动分批
    assert [len(call) for call in stub.calls] == [20, 20, 5]


async def test_empty_input_makes_no_request():
    client, stub = _client([])
    assert await client.embed([]) == []
    assert stub.calls == []


async def test_retries_then_succeeds():
    client, stub = _client([RuntimeError("boom"), None])
    vectors = await client.embed(["甲"])
    assert len(vectors) == 1
    assert len(stub.calls) == 2


async def test_gives_up_after_max_retries():
    client, stub = _client([RuntimeError("boom"), RuntimeError("boom"), RuntimeError("boom")])
    with pytest.raises(EmbeddingError):
        await client.embed(["甲"])
    assert len(stub.calls) == 3


async def test_missing_api_key_fails_with_a_configuration_message():
    client = EmbeddingClient(base_url="http://stub", api_key="", model="m")
    with pytest.raises(EmbeddingError) as excinfo:
        await client.embed(["甲"])
    # 设计文档 11 节：必须说清楚是配置问题，不是文档问题
    assert "配置" in str(excinfo.value)


async def test_authentication_error_is_reported_as_a_configuration_problem():
    class Unauthorized(Exception):
        status_code = 401

    client, _ = _client([Unauthorized("invalid_api_key")] * 3)
    with pytest.raises(EmbeddingError) as excinfo:
        await client.embed(["甲"])
    assert "配置" in str(excinfo.value) or "Key" in str(excinfo.value)


async def test_arrears_error_names_the_real_cause():
    # 实测踩过：阿里云账号欠费返回 Arrearage。若不特判，用户只会看到一句
    # 「嵌入失败」，完全不知道该去充值
    client, _ = _client([RuntimeError("Arrearage")] * 3)
    with pytest.raises(EmbeddingError, match="欠费"):
        await client.embed(["甲"])


async def test_rate_limit_error_suggests_retrying_later():
    class TooMany(Exception):
        status_code = 429

    client, _ = _client([TooMany("rate limit")] * 3)
    with pytest.raises(EmbeddingError, match="限流"):
        await client.embed(["甲"])


async def test_model_name_reaches_the_api():
    client, stub = _client([None])
    await client.embed(["甲"])
    assert stub.models == ["stub-model"]


async def test_reports_progress_after_each_batch():
    seen: list[tuple[int, int]] = []

    async def on_progress(done: int, total: int) -> None:
        seen.append((done, total))

    client, _ = _client([], batch_size=2)
    await client.embed(["a", "b", "c", "d", "e"], on_progress=on_progress)

    # 5 条、批次 2 → 回调 3 次；最后一批只报实际处理的条数，不补齐成 6
    assert seen == [(2, 5), (4, 5), (5, 5)]


async def test_embed_without_a_callback_still_works():
    client, _ = _client([], batch_size=2)
    vectors = await client.embed(["a", "b"])
    assert len(vectors) == 2


async def test_no_progress_callback_when_there_is_nothing_to_embed():
    seen: list[tuple[int, int]] = []

    async def on_progress(done: int, total: int) -> None:
        seen.append((done, total))

    client, _ = _client([], batch_size=2)
    await client.embed([], on_progress=on_progress)

    # 空输入早返回，不该报一个 (0, 0)——那会让摄取侧算除零
    assert seen == []
