import uuid

import pytest
from sqlalchemy import func, select

from app.models import Chunk, Document, DocumentStatus, KnowledgeBase, User, UserRole
from app.parsers.base import ParseError
from app.services.ingestion import IngestionDeps, run_ingestion
from app.services.embedding import EmbeddingError
from tests.fakes import FakeEmbedder, FakeObjectStore


@pytest.fixture
def store():
    return FakeObjectStore()


@pytest.fixture
def deps(session_factory, engine, store):
    from app.services.vector_store import EmbeddingBridge, VectorStore
    from tests.fakes import FakeEmbeddings

    return IngestionDeps(
        session_factory=session_factory,
        store=store,
        vectors=VectorStore(engine, FakeEmbeddings(dim=8)),
        embedder=FakeEmbedder(dim=8),
    )


async def _seed(session, *, content: bytes = b"", filename: str = "a.txt", source_type="file"):
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}", password_hash="x", role=UserRole.ADMIN.value
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=f"kb-{uuid.uuid4().hex[:8]}",
        embedding_model="fake",
        embedding_dim=8,
        created_by=user.id,
    )
    session.add(kb)
    await session.flush()

    key = f"{kb.id}/{uuid.uuid4()}/{filename}"
    document = Document(
        kb_id=kb.id,
        name=filename,
        source_type=source_type,
        source_uri=key,
        size_bytes=len(content),
        content_hash=uuid.uuid4().hex,
        status=DocumentStatus.PENDING.value,
        uploaded_by=user.id,
    )
    session.add(document)
    await session.commit()
    return kb, document, key, content


async def _reload(session_factory, document_id):
    async with session_factory() as session:
        return await session.get(Document, document_id)


async def test_text_document_becomes_ready_with_chunks(session, session_factory, deps, store):
    text = "部署手册\n\n## 配置说明\n\n" + "这是一段很长的正文。" * 60
    kb, document, key, _ = await _seed(session, content=text.encode(), filename="manual.md")
    await store.put(key, text.encode())

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.READY.value
    assert refreshed.error_message is None
    assert refreshed.chunk_count > 0
    assert refreshed.token_count > 0

    async with session_factory() as s:
        chunks = (
            await s.scalars(
                select(Chunk).where(Chunk.document_id == document.id).order_by(Chunk.chunk_index)
            )
        ).all()
    assert len(chunks) == refreshed.chunk_count
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    # chunk[0] 是"部署手册"之前的裸文本（heading=None），chunk[1] 才在"配置说明"之下
    assert chunks[0].heading_path is None
    assert chunks[1].heading_path == "配置说明"


async def test_vectors_land_in_the_collection(session, session_factory, deps, store):
    kb, document, key, _ = await _seed(session, content=b"hello world content here", filename="a.txt")
    await store.put(key, b"hello world content here")

    await run_ingestion(deps, document.id)

    hits = await deps.vectors.search(kb.id, "hello world content here", k=5)
    assert hits


async def test_ingesting_twice_is_idempotent(session, session_factory, deps, store):
    text = "重复摄取的内容。" * 40
    kb, document, key, _ = await _seed(session, content=text.encode(), filename="a.txt")
    await store.put(key, text.encode())

    await run_ingestion(deps, document.id)
    async with session_factory() as s:
        first_count = await s.scalar(select(func.count()).select_from(Chunk))
    first_hits = len(await deps.vectors.search(kb.id, text[:20], k=50))

    await run_ingestion(deps, document.id)
    async with session_factory() as s:
        second_count = await s.scalar(select(func.count()).select_from(Chunk))
    second_hits = len(await deps.vectors.search(kb.id, text[:20], k=50))

    # 不先删旧的话，第二次会翻倍
    assert first_count == second_count
    assert first_hits == second_hits


async def test_scanned_pdf_fails_with_a_human_message(session, session_factory, deps, store):
    import fitz

    pdf = fitz.open()
    pdf.new_page()  # 空白页，没有文字层
    data = pdf.tobytes()
    pdf.close()

    kb, document, key, _ = await _seed(session, content=data, filename="scan.pdf")
    await store.put(key, data)

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    assert "扫描件" in refreshed.error_message or "文字层" in refreshed.error_message


async def test_embedding_failure_marks_failed_with_the_reason(
    session, session_factory, deps, store, monkeypatch
):
    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    await store.put(key, b"content to embed")
    deps.embedder.fail_with = EmbeddingError("嵌入模型 API Key 无效或已过期")

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    assert "API Key" in refreshed.error_message


async def test_missing_object_fails_without_raising(session, session_factory, deps):
    # 对象存储里没有这个 key（比如手工清过 MinIO）
    kb, document, _, _ = await _seed(session, content=b"x", filename="a.txt")

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    assert refreshed.error_message


async def test_unexpected_error_is_not_leaked_to_the_user(
    session, session_factory, deps, store, monkeypatch
):
    kb, document, key, _ = await _seed(session, content=b"content", filename="a.txt")
    await store.put(key, b"content")

    def _explode(_data):
        # 模拟一个没人预料到的异常。它的文本绝不能出现在 error_message 里，
        # 因为前端会把 error_message 原样渲染给用户看
        raise ValueError("internal detail nobody should read")

    monkeypatch.setattr("app.services.ingestion.parser_for", lambda _name: _explode)

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    # 内部异常细节不能进 error_message——它会被原样展示给用户
    assert "internal detail" not in refreshed.error_message
    assert "重试" in refreshed.error_message


async def test_unknown_document_id_is_a_silent_no_op(deps):
    # 文档在上传后、任务执行前被删掉：不能抛，arq 会把异常记成任务失败
    await run_ingestion(deps, uuid.uuid4())


async def test_document_of_a_deleted_kb_does_not_crash(session, session_factory, deps, store):
    kb, document, key, _ = await _seed(session, content=b"content", filename="a.txt")
    await store.put(key, b"content")
    await session.delete(kb)
    await session.commit()

    # 外键 CASCADE 会把文档一起删掉，所以这里等同于「文档不存在」
    await run_ingestion(deps, document.id)


async def test_status_moves_through_the_intermediate_states(session, session_factory, deps, store):
    seen: list[str] = []

    original = deps.embedder.embed

    async def _spy(texts, **kwargs):
        async with session_factory() as s:
            doc = await s.get(Document, document_id)
            seen.append(doc.status)
        # 透传 kwargs：摄取侧现在会带 on_progress 回调
        return await original(texts, **kwargs)

    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    document_id = document.id
    await store.put(key, b"content to embed")
    deps.embedder.embed = _spy

    await run_ingestion(deps, document_id)

    # 前端靠这些中间态显示「解析中 / 切片中 / 嵌入中」
    assert DocumentStatus.EMBEDDING.value in seen


async def test_url_document_with_empty_extraction_fails(session, session_factory, deps, monkeypatch):
    from app.parsers.base import ParseError as PE

    def _boom(_url):
        raise PE("该网页没有可提取的正文内容")

    monkeypatch.setattr("app.services.ingestion.fetch_url_text", _boom)

    kb, document, _, _ = await _seed(
        session, content=b"", filename="example.com", source_type="url"
    )
    async with session_factory() as s:
        row = await s.get(Document, document.id)
        row.source_uri = "https://example.com/a"
        await s.commit()

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    assert "正文" in refreshed.error_message


async def test_progress_reaches_100_when_ready(session, session_factory, deps, store):
    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    await store.put(key, b"content to embed")

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.READY.value
    assert refreshed.progress == 100


async def test_embedding_stage_reports_progress_at_least_45(
    session, session_factory, deps, store
):
    seen: list[int] = []
    original = deps.embedder.embed

    async def _spy(texts, **kwargs):
        async with session_factory() as s:
            doc = await s.get(Document, document_id)
            seen.append(doc.progress)
        return await original(texts, **kwargs)

    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    document_id = document.id
    await store.put(key, b"content to embed")
    deps.embedder.embed = _spy

    await run_ingestion(deps, document_id)

    # 进入嵌入的那一刻就该是 45；FakeEmbedder 只调一次 on_progress，
    # 所以这里只钉下界，不断言精确值
    assert seen and min(seen) >= 45


async def test_failed_embedding_keeps_the_progress_it_reached(
    session, session_factory, deps, store
):
    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    await store.put(key, b"content to embed")
    deps.embedder.fail_with = EmbeddingError("嵌入模型 API Key 无效或已过期")

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    # **失败不清零**：用户要看出它卡在哪一步，0% 会让「重试」看起来是唯一的出路
    assert refreshed.progress == 45
