import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Chunk, Document, DocumentStatus, KnowledgeBase, User, UserRole


async def _seed(session) -> tuple[KnowledgeBase, User]:
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}",
        password_hash="x",
        role=UserRole.ADMIN.value,
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=f"kb-{uuid.uuid4().hex[:8]}",
        embedding_model="qwen3.7-text-embedding",
        embedding_dim=1024,
        created_by=user.id,
    )
    session.add(kb)
    await session.commit()
    return kb, user


def _document(kb_id: uuid.UUID, user_id: uuid.UUID, **overrides) -> Document:
    defaults = {
        "kb_id": kb_id,
        "name": "手册.pdf",
        "source_type": "file",
        "source_uri": f"{kb_id}/{uuid.uuid4()}/手册.pdf",
        "mime_type": "application/pdf",
        "size_bytes": 1234,
        "content_hash": uuid.uuid4().hex,
        "status": DocumentStatus.PENDING.value,
        "uploaded_by": user_id,
    }
    return Document(**{**defaults, **overrides})


async def test_document_round_trip_with_defaults(session):
    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()
    await session.refresh(doc)

    assert doc.status == DocumentStatus.PENDING.value
    assert doc.chunk_count == 0
    assert doc.token_count == 0
    assert doc.error_message is None
    assert doc.created_at is not None
    assert doc.updated_at is not None


async def test_same_content_hash_twice_in_one_kb_is_rejected(session):
    kb, user = await _seed(session)
    digest = uuid.uuid4().hex
    session.add(_document(kb.id, user.id, content_hash=digest))
    await session.commit()

    session.add(_document(kb.id, user.id, content_hash=digest))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_same_content_hash_in_different_kbs_is_allowed(session):
    kb1, user = await _seed(session)
    kb2, _ = await _seed(session)
    digest = uuid.uuid4().hex
    session.add(_document(kb1.id, user.id, content_hash=digest))
    session.add(_document(kb2.id, user.id, content_hash=digest))
    await session.commit()


async def test_chunk_index_unique_per_document(session):
    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()

    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="甲"))
    await session.commit()

    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="乙"))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_deleting_document_cascades_to_chunks(session):
    from sqlalchemy import func, select

    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()
    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="甲"))
    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=1, content="乙"))
    await session.commit()

    await session.delete(doc)
    await session.commit()

    remaining = await session.scalar(select(func.count()).select_from(Chunk))
    assert remaining == 0


async def test_deleting_kb_cascades_to_documents_and_chunks(session):
    from sqlalchemy import func, select

    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()
    session.add(Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="甲"))
    await session.commit()

    await session.delete(kb)
    await session.commit()

    assert await session.scalar(select(func.count()).select_from(Document)) == 0
    assert await session.scalar(select(func.count()).select_from(Chunk)) == 0


async def test_chunk_metadata_column_is_named_metadata(session):
    from sqlalchemy import text

    kb, user = await _seed(session)
    doc = _document(kb.id, user.id)
    session.add(doc)
    await session.commit()
    session.add(
        Chunk(document_id=doc.id, kb_id=kb.id, chunk_index=0, content="甲", meta={"k": "v"})
    )
    await session.commit()

    # 属性叫 meta，列名必须是 metadata——直接查库确认，防止被 Declarative 的
    # Base.metadata 挤掉后名字悄悄变成 meta
    value = await session.scalar(text("SELECT metadata FROM chunks LIMIT 1"))
    assert value == {"k": "v"}
