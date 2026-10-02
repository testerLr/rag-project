import json
import uuid

import pytest
from langchain_core.documents import Document as LCDocument

from app.main import app
from app.models import KnowledgeBase, User, UserRole
from app.providers import get_chat_client, get_reranker, get_vector_store


class _FakeVectors:
    def __init__(self, hits=None) -> None:
        self._hits = hits if hits is not None else [(_doc(), 0.1)]

    async def search(self, kb_id, query, *, k, min_score=None):
        return self._hits


class _FakeReranker:
    async def rerank(self, query, documents):
        from app.services.rerank import RerankHit

        return [RerankHit(index=i, score=0.9 - i * 0.1) for i in range(len(documents))]


class _FakeChat:
    """必须覆盖——不覆盖的话这个接口测试会连真实 MiniMax 端点、真花钱。"""

    def __init__(self, pieces=None) -> None:
        self._pieces = pieces or ["答", "案"]
        self.last_usage = None

    @property
    def model(self) -> str:
        return "stub-chat-model"

    async def stream(self, messages, *, temperature=None):
        for piece in self._pieces:
            yield piece


def _doc(text: str = "命中内容") -> LCDocument:
    return LCDocument(
        page_content=text,
        metadata={
            "chunk_id": "c1",
            "document_id": str(uuid.uuid4()),
            "document_name": "手册.pdf",
            "page_no": 3,
            "heading_path": "手册 / 配置",
        },
    )


@pytest.fixture(autouse=True)
def _override_providers():
    app.dependency_overrides[get_vector_store] = lambda: _FakeVectors()
    app.dependency_overrides[get_reranker] = lambda: _FakeReranker()
    app.dependency_overrides[get_chat_client] = lambda: _FakeChat()
    yield
    for dependency in (get_vector_store, get_reranker, get_chat_client):
        app.dependency_overrides.pop(dependency, None)


async def _make_kb(session) -> KnowledgeBase:
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}", password_hash="x", role=UserRole.ADMIN.value
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=f"kb-{uuid.uuid4().hex[:8]}", embedding_model="fake", embedding_dim=8, created_by=user.id
    )
    session.add(kb)
    await session.commit()
    return kb


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in body.split("\n\n"):
        name = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                data = line[len("data: ") :]
        if name and data:
            events.append((name, json.loads(data)))
    return events


async def test_chat_requires_login(client, session):
    kb = await _make_kb(session)
    response = await client.post("/api/chat", json={"kb_id": str(kb.id), "question": "问"})
    assert response.status_code == 401


async def test_chat_streams_sources_tokens_and_done(client, session, user_headers):
    kb = await _make_kb(session)

    response = await client.post(
        "/api/chat",
        json={"kb_id": str(kb.id), "question": "怎么做"},
        headers=user_headers,
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(response.text)
    names = [name for name, _ in events]

    assert names[0] == "sources"
    assert "token" in names
    assert names[-1] == "done"


async def test_sources_event_precedes_tokens(client, session, user_headers):
    kb = await _make_kb(session)
    response = await client.post(
        "/api/chat", json={"kb_id": str(kb.id), "question": "问"}, headers=user_headers
    )
    names = [name for name, _ in _parse_sse(response.text)]
    assert names.index("sources") < names.index("token")


async def test_unknown_kb_returns_404(client, user_headers):
    response = await client.post(
        "/api/chat", json={"kb_id": str(uuid.uuid4()), "question": "问"}, headers=user_headers
    )
    assert response.status_code == 404
    assert "知识库" in response.json()["detail"]


async def test_empty_question_is_rejected(client, session, user_headers):
    kb = await _make_kb(session)
    response = await client.post(
        "/api/chat", json={"kb_id": str(kb.id), "question": ""}, headers=user_headers
    )
    assert response.status_code == 422


async def test_no_hit_still_streams_a_complete_event_sequence(client, session, user_headers):
    app.dependency_overrides[get_vector_store] = lambda: _FakeVectors(hits=[])
    try:
        kb = await _make_kb(session)
        response = await client.post(
            "/api/chat", json={"kb_id": str(kb.id), "question": "问"}, headers=user_headers
        )
        events = _parse_sse(response.text)
        names = [name for name, _ in events]

        assert names == ["sources", "token", "done"]
        assert events[0][1]["sources"] == []
        assert "知识库" in events[1][1]["text"]
    finally:
        app.dependency_overrides[get_vector_store] = lambda: _FakeVectors()


async def test_first_token_is_the_answer_itself_when_there_is_no_think_block(
    client, session, user_headers
):
    # 设计文档 12 节点名的端到端守卫：没有 think 标签时，
    # **第一个 token 就是正文开头**，一个字都不能被状态机吞掉。
    # 单元测试守的是状态机本身，这条守的是「它被正确地接了上去」。
    app.dependency_overrides[get_chat_client] = lambda: _FakeChat(["部署", "手册"])
    try:
        kb = await _make_kb(session)
        response = await client.post(
            "/api/chat",
            json={"kb_id": str(kb.id), "question": "怎么做"},
            headers=user_headers,
        )
        events = _parse_sse(response.text)
        tokens = [data["text"] for name, data in events if name == "token"]

        assert tokens == ["部署", "手册"]
    finally:
        app.dependency_overrides[get_chat_client] = lambda: _FakeChat()
