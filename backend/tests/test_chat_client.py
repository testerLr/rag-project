from types import SimpleNamespace

import pytest

from app.services.chat import ChatClient, ChatError


def _chunk(content: str | None, *, usage: object | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content=content))],
        usage=usage,
    )


class _StubStream:
    def __init__(self, chunks: list) -> None:
        self._chunks = chunks

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for chunk in self._chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


class _StubCompletions:
    def __init__(self, outcome) -> None:
        self.outcome = outcome
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _client(outcome, **kwargs) -> tuple[ChatClient, _StubCompletions]:
    client = ChatClient(
        base_url="http://stub", api_key="stub-key", model="stub-model", **kwargs
    )
    stub = _StubCompletions(outcome)
    client._client.chat.completions = stub
    return client, stub


async def _collect(client: ChatClient, messages=None) -> list[str]:
    return [piece async for piece in client.stream(messages or [{"role": "user", "content": "问"}])]


async def test_yields_text_deltas_in_order():
    client, _ = _client(_StubStream([_chunk("甲"), _chunk("乙"), _chunk("丙")]))
    assert await _collect(client) == ["甲", "乙", "丙"]


async def test_skips_none_content_deltas():
    # 首个事件常常只有 role、content 是 None；转发给前端会变成 "null"
    client, _ = _client(_StubStream([_chunk(None), _chunk("甲"), _chunk(None)]))
    assert await _collect(client) == ["甲"]


async def test_empty_string_deltas_are_skipped():
    client, _ = _client(_StubStream([_chunk(""), _chunk("甲")]))
    assert await _collect(client) == ["甲"]


async def test_requests_streaming_and_the_configured_model():
    client, stub = _client(_StubStream([_chunk("甲")]))
    await _collect(client)
    assert stub.calls[0]["model"] == "stub-model"
    assert stub.calls[0]["stream"] is True


async def test_disables_sdk_level_retries():
    # 流式请求重试会让已经吐出去的 token 重复
    client, _ = _client(_StubStream([_chunk("甲")]))
    assert client._client.max_retries == 0


async def test_mid_stream_error_becomes_a_chat_error():
    client, _ = _client(_StubStream([_chunk("甲"), RuntimeError("连接断了")]))
    with pytest.raises(ChatError) as excinfo:
        await _collect(client)
    assert "回答" in str(excinfo.value) or "模型" in str(excinfo.value)


async def test_open_failure_becomes_a_chat_error():
    client, _ = _client(RuntimeError("503"))
    with pytest.raises(ChatError, match="模型"):
        await _collect(client)


async def test_missing_api_key_fails_with_a_configuration_message():
    client = ChatClient(base_url="http://stub", api_key="", model="m")
    stub = _StubCompletions(_StubStream([_chunk("甲")]))
    client._client.chat.completions = stub
    with pytest.raises(ChatError) as excinfo:
        await _collect(client)
    assert "配置" in str(excinfo.value)
    assert stub.calls == []


async def test_reports_usage_from_the_final_chunk():
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    client, _ = _client(_StubStream([_chunk("甲"), _chunk(None, usage=usage)]))
    pieces = await _collect(client)

    assert pieces == ["甲"]
    assert client.last_usage == {"prompt_tokens": 10, "completion_tokens": 5}


async def test_last_usage_is_none_when_the_vendor_sends_none():
    client, _ = _client(_StubStream([_chunk("甲")]))
    await _collect(client)
    assert client.last_usage is None
