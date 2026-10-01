import io
import uuid

import pytest
from sqlalchemy import select

from app.main import app
from app.models import Chunk, Document, DocumentStatus, KnowledgeBase, User, UserRole
from app.providers import get_object_store, get_task_queue, get_vector_store
from tests.fakes import FakeObjectStore, FakeTaskQueue


@pytest.fixture
def fake_store():
    return FakeObjectStore()


@pytest.fixture
def fake_queue():
    return FakeTaskQueue()


@pytest.fixture
def fake_vectors():
    class _Vectors:
        def __init__(self) -> None:
            self.deleted: list[tuple[uuid.UUID, uuid.UUID]] = []
            self.dropped: list[uuid.UUID] = []

        async def delete_document(self, kb_id, document_id):
            self.deleted.append((kb_id, document_id))

        async def drop_collection(self, kb_id):
            self.dropped.append(kb_id)

    return _Vectors()


@pytest.fixture(autouse=True)
def _override_providers(fake_store, fake_queue, fake_vectors):
    app.dependency_overrides[get_object_store] = lambda: fake_store
    app.dependency_overrides[get_task_queue] = lambda: fake_queue
    app.dependency_overrides[get_vector_store] = lambda: fake_vectors
    yield
    for dependency in (get_object_store, get_task_queue, get_vector_store):
        app.dependency_overrides.pop(dependency, None)


async def _make_kb(session, name: str | None = None) -> KnowledgeBase:
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}", password_hash="x", role=UserRole.ADMIN.value
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=name or f"kb-{uuid.uuid4().hex[:8]}",
        embedding_model="fake",
        embedding_dim=8,
        created_by=user.id,
    )
    session.add(kb)
    await session.commit()
    return kb


def _file(name: str = "手册.txt", content: bytes = b"hello world") -> dict:
    return {"file": (name, io.BytesIO(content), "text/plain")}


async def test_upload_creates_a_pending_document_and_enqueues(client, session, admin_headers, fake_queue, fake_store):
    kb = await _make_kb(session)

    response = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == DocumentStatus.PENDING.value
    assert body["name"] == "手册.txt"
    assert body["chunk_count"] == 0
    assert fake_queue.enqueued == [uuid.UUID(body["id"])]
    # 原始文件必须存档（设计文档 4.3：这不是可选项）
    assert any(key.startswith(f"{kb.id}/") for key in fake_store.objects)


async def test_upload_requires_admin(client, session, user_headers):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=user_headers
    )
    assert response.status_code == 403


async def test_duplicate_upload_returns_409_naming_the_existing_document(
    client, session, admin_headers
):
    kb = await _make_kb(session)
    await client.post(f"/api/kbs/{kb.id}/documents", files=_file(content=b"same bytes"), headers=admin_headers)

    response = await client.post(
        f"/api/kbs/{kb.id}/documents",
        files=_file(name="另一个名字.txt", content=b"same bytes"),
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert "手册" in response.json()["detail"]


async def test_same_file_in_a_different_kb_is_allowed(client, session, admin_headers):
    kb1 = await _make_kb(session)
    kb2 = await _make_kb(session)
    await client.post(f"/api/kbs/{kb1.id}/documents", files=_file(content=b"same"), headers=admin_headers)
    response = await client.post(
        f"/api/kbs/{kb2.id}/documents", files=_file(content=b"same"), headers=admin_headers
    )
    assert response.status_code == 201


async def test_disallowed_extension_is_rejected(client, session, admin_headers):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents",
        files={"file": ("photo.png", io.BytesIO(b"x"), "image/png")},
        headers=admin_headers,
    )
    assert response.status_code == 400
    assert "格式" in response.json()["detail"]


async def test_empty_file_is_rejected(client, session, admin_headers):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(content=b""), headers=admin_headers
    )
    assert response.status_code == 400


async def test_upload_to_a_missing_kb_returns_404(client, admin_headers):
    response = await client.post(
        f"/api/kbs/{uuid.uuid4()}/documents", files=_file(), headers=admin_headers
    )
    assert response.status_code == 404


async def test_list_documents_of_a_kb(client, session, admin_headers):
    kb = await _make_kb(session)
    await client.post(f"/api/kbs/{kb.id}/documents", files=_file(content=b"a"), headers=admin_headers)
    await client.post(f"/api/kbs/{kb.id}/documents", files=_file(name="b.txt", content=b"b"), headers=admin_headers)

    response = await client.get(f"/api/kbs/{kb.id}/documents", headers=admin_headers)

    assert response.status_code == 200
    assert len(response.json()) == 2


async def test_get_single_document_works_for_a_plain_user(client, session, admin_headers, user_headers):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    document_id = created.json()["id"]

    # 前端轮询用这条；知识库是共享的，普通用户也看得到（设计文档 9 节）
    response = await client.get(f"/api/documents/{document_id}", headers=user_headers)
    assert response.status_code == 200
    assert response.json()["id"] == document_id


async def test_reingest_resets_status_and_requeues(client, session, admin_headers, fake_queue):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    document_id = created.json()["id"]

    async with session.begin():
        document = await session.get(Document, uuid.UUID(document_id))
        document.status = DocumentStatus.FAILED.value
        document.error_message = "上次失败了"
    await session.commit()

    response = await client.post(f"/api/documents/{document_id}/reingest", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["status"] == DocumentStatus.PENDING.value
    assert response.json()["error_message"] is None
    assert len(fake_queue.enqueued) == 2


async def test_reingest_is_rejected_while_the_document_is_running(
    client, session, admin_headers
):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    document_id = created.json()["id"]

    async with session.begin():
        document = await session.get(Document, uuid.UUID(document_id))
        document.status = DocumentStatus.EMBEDDING.value
    await session.commit()

    response = await client.post(f"/api/documents/{document_id}/reingest", headers=admin_headers)
    assert response.status_code == 409


async def test_delete_removes_the_row_the_object_and_the_vectors(
    client, session, admin_headers, fake_store, fake_vectors, fake_queue
):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    document_id = uuid.UUID(created.json()["id"])
    assert fake_store.objects

    response = await client.delete(f"/api/documents/{document_id}", headers=admin_headers)

    assert response.status_code == 204
    assert fake_store.objects == {}
    assert fake_vectors.deleted == [(kb.id, document_id)]
    assert await session.get(Document, document_id) is None


async def test_delete_requires_admin(client, session, admin_headers, user_headers):
    kb = await _make_kb(session)
    created = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(), headers=admin_headers
    )
    response = await client.delete(
        f"/api/documents/{created.json()['id']}", headers=user_headers
    )
    assert response.status_code == 403


async def test_url_ingestion_creates_a_url_sourced_document(
    client, session, admin_headers, fake_queue
):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents/url",
        json={"url": "https://example.com/a", "name": "示例页"},
        headers=admin_headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source_type"] == "url"
    assert body["source_uri"] == "https://example.com/a"
    assert body["name"] == "示例页"
    assert fake_queue.enqueued == [uuid.UUID(body["id"])]


async def test_url_without_a_name_uses_the_url_as_display_name(
    client, session, admin_headers
):
    kb = await _make_kb(session)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents/url",
        json={"url": "https://example.com/b"},
        headers=admin_headers,
    )
    assert response.json()["name"] == "https://example.com/b"


async def test_url_duplicate_returns_409(client, session, admin_headers):
    kb = await _make_kb(session)
    payload = {"url": "https://example.com/c"}
    await client.post(f"/api/kbs/{kb.id}/documents/url", json=payload, headers=admin_headers)
    response = await client.post(
        f"/api/kbs/{kb.id}/documents/url", json=payload, headers=admin_headers
    )
    assert response.status_code == 409


async def test_upload_cleans_up_the_object_when_the_row_loses_a_race(
    client, session, admin_headers, fake_store, monkeypatch
):
    """并发兜底：预检查通过之后、commit 之前被别人抢先插入。

    这里直接构造那个状态：预检查查不到重复（表里确实没有），
    但 commit 时唯一约束报错。
    """
    from sqlalchemy.exc import IntegrityError

    kb = await _make_kb(session)
    original_commit = type(session).commit
    state = {"fired": False}

    async def _commit(self):
        if not state["fired"]:
            state["fired"] = True
            raise IntegrityError("stmt", {}, Exception("uq_documents_kb_id_content_hash"))
        return await original_commit(self)

    monkeypatch.setattr(type(session), "commit", _commit, raising=False)

    response = await client.post(
        f"/api/kbs/{kb.id}/documents", files=_file(content=b"race"), headers=admin_headers
    )

    assert response.status_code == 409
    # 刚写进去的那份对象成了孤儿，必须顺手删掉
    assert fake_store.objects == {}
