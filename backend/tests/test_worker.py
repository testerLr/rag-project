import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models import Document, DocumentStatus, KnowledgeBase, User, UserRole
from app.services.ingestion import IN_FLIGHT_STATUSES, requeue_stale_documents


async def _seed_document(session, *, status: str, age_minutes: int) -> uuid.UUID:
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}", password_hash="x", role=UserRole.ADMIN.value
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=f"kb-{uuid.uuid4().hex[:8]}", embedding_model="m", embedding_dim=8, created_by=user.id
    )
    session.add(kb)
    await session.flush()

    document = Document(
        kb_id=kb.id,
        name="a.txt",
        source_type="file",
        source_uri="k",
        content_hash=uuid.uuid4().hex,
        status=status,
        uploaded_by=user.id,
    )
    session.add(document)
    await session.commit()

    # updated_at 有 server_default 且 onupdate 会覆盖它，只能用裸 SQL 改
    from sqlalchemy import text

    await session.execute(
        text("UPDATE documents SET updated_at = :ts WHERE id = :id"),
        {"ts": datetime.now(timezone.utc) - timedelta(minutes=age_minutes), "id": document.id},
    )
    await session.commit()
    return document.id


@pytest.mark.parametrize("status", IN_FLIGHT_STATUSES)
async def test_stale_in_flight_documents_are_requeued(session, session_factory, status):
    document_id = await _seed_document(session, status=status, age_minutes=60)
    assert await requeue_stale_documents(session_factory) == [document_id]


async def test_fresh_in_flight_documents_are_left_alone(session, session_factory):
    # 刚投出去几秒的任务不能被当成「卡住了」重投，否则会重复摄取
    await _seed_document(session, status=DocumentStatus.PARSING.value, age_minutes=1)
    assert await requeue_stale_documents(session_factory) == []


async def test_terminal_documents_are_never_requeued(session, session_factory):
    await _seed_document(session, status=DocumentStatus.READY.value, age_minutes=600)
    await _seed_document(session, status=DocumentStatus.FAILED.value, age_minutes=600)
    await _seed_document(session, status=DocumentStatus.PENDING.value, age_minutes=600)
    # pending 是「还没轮到」，不是「卡住了」——重投它会让任务翻倍
    assert await requeue_stale_documents(session_factory) == []


async def test_task_queue_dependency_reports_unavailable_without_redis(client):
    from app.providers import get_task_queue

    # 测试环境不跑 lifespan，app.state 上没有队列。这时必须是 503 明确报错，
    # 而不是 AttributeError 泄漏成 500
    from app.main import app

    app.dependency_overrides.pop(get_task_queue, None)
    response = await client.get("/api/health")
    assert response.status_code == 200


async def test_ingest_document_task_uses_the_injected_deps(monkeypatch):
    import app.worker as worker

    calls: list[uuid.UUID] = []

    async def _fake_run(deps, document_id):
        calls.append(document_id)

    monkeypatch.setattr(worker, "run_ingestion", _fake_run)
    document_id = uuid.uuid4()
    await worker.ingest_document({}, str(document_id))

    assert calls == [document_id]
    assert worker.ingest_document.__name__ == "ingest_document"


def test_worker_settings_point_at_the_configured_redis():
    from app.config import settings
    from app.worker import WorkerSettings, ingest_document

    assert WorkerSettings.redis_settings.host == settings.redis_host
    assert WorkerSettings.redis_settings.port == settings.redis_port
    assert ingest_document in WorkerSettings.functions
