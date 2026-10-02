"""文档接口。

上传路径只做四件事：校验 → 存档到对象存储 → 落库 → 投递任务，然后立刻返回。
解析、切片、嵌入全在 worker 里，所以上传一个 50MB 的 PDF 不会把这个请求拖住。

分两个 router：文档既是知识库的子资源（列表、上传），自身又是个独立资源
（轮询状态、重跑、删除）。塞进一个 router 就得写死一个不存在的公共前缀。
"""

import hashlib
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.deps import AdminUser, CurrentUser
from app.logging_setup import log_event
from app.models import Document, DocumentSourceType, DocumentStatus, KnowledgeBase
from app.providers import TaskQueue, get_object_store, get_task_queue, get_vector_store
from app.schemas.document import DocumentRead, DocumentUrlCreate
from app.services.vector_store import VectorStore
from app.storage.objects import ObjectStore, StorageError, build_object_key

kb_router = APIRouter()
router = APIRouter()

# 已经跑起来的文档不接受重跑请求
_RUNNING_STATUSES = {
    DocumentStatus.PARSING.value,
    DocumentStatus.CHUNKING.value,
    DocumentStatus.EMBEDDING.value,
}


async def _get_kb_or_404(session: AsyncSession, kb_id: uuid.UUID) -> KnowledgeBase:
    kb = await session.get(KnowledgeBase, kb_id)
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")
    return kb


async def _get_document_or_404(session: AsyncSession, document_id: uuid.UUID) -> Document:
    document = await session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在")
    return document


def _duplicate_detail(name: str) -> str:
    return f"该文件已存在于本知识库中（《{name}》），请勿重复上传"


async def _read_upload(file: UploadFile) -> bytes:
    """分块读，超过上限立刻中断。

    一次性 `await file.read()` 会把整个文件吃进内存——上限校验必须发生在
    读完之前，否则这个上限形同虚设。
    """
    limit = settings.max_upload_mb * 1024 * 1024
    collected: list[bytes] = []
    total = 0
    while chunk := await file.read(1024 * 1024):
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"文件超过 {settings.max_upload_mb} MB 上限",
            )
        collected.append(chunk)

    if total == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="上传的文件是空的")
    return b"".join(collected)


def _assert_extension_allowed(filename: str) -> None:
    from pathlib import PurePosixPath

    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if extension not in settings.allowed_extension_set:
        allowed = "、".join(sorted(settings.allowed_extension_set))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"不支持的文件格式 {extension or '（无扩展名）'}，支持：{allowed}",
        )


async def _enqueue_or_mark_failed(
    session: AsyncSession, queue: TaskQueue, document: Document
) -> None:
    """投递失败时把文档标成 failed，而不是让它永远停在 pending。

    用户看到「失败 + 可重试」比看到「排队中」永不变化好得多（设计文档 10 节）。
    仍然返回文档本身（200/201），因为行确实建好了，客户端读 status 就知道结果。
    """
    try:
        await queue.enqueue(document.id)
    except Exception as exc:  # noqa: BLE001  队列不可用的表现五花八门
        log_event(
            "enqueue_failed",
            level=logging.ERROR,
            document_id=str(document.id),
            error=str(exc),
        )
        document.status = DocumentStatus.FAILED.value
        document.error_message = "任务队列不可用，请稍后点「重新摄取」重试"
        await session.commit()
        await session.refresh(document)


@kb_router.post(
    "/{kb_id}/documents", response_model=DocumentRead, status_code=status.HTTP_201_CREATED
)
async def upload_document(
    kb_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    admin: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    queue: Annotated[TaskQueue, Depends(get_task_queue)],
) -> Document:
    await _get_kb_or_404(session, kb_id)

    filename = file.filename or ""
    _assert_extension_allowed(filename)
    data = await _read_upload(file)
    content_hash = hashlib.sha256(data).hexdigest()

    existing = await session.scalar(
        select(Document).where(
            Document.kb_id == kb_id, Document.content_hash == content_hash
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_duplicate_detail(existing.name)
        )

    # id 先生成出来，对象存储 key 里要用；否则得先落库再回填 key，多一次写
    document_id = uuid.uuid4()
    key = build_object_key(kb_id, document_id, filename)
    await store.put(key, data, content_type=file.content_type)

    document = Document(
        id=document_id,
        kb_id=kb_id,
        name=filename,
        source_type=DocumentSourceType.FILE.value,
        source_uri=key,
        mime_type=file.content_type,
        size_bytes=len(data),
        content_hash=content_hash,
        status=DocumentStatus.PENDING.value,
        uploaded_by=admin.id,
    )
    session.add(document)
    try:
        await session.commit()
    except IntegrityError:
        # 并发兜底：两个请求可能同时通过上面的预检查，随后由 (kb_id, content_hash)
        # 唯一约束在这里抛出。勿删——常规路径走不到这里
        await session.rollback()
        # 刚写进对象存储的那份成了孤儿，顺手清掉
        try:
            await store.delete(key)
        except StorageError:
            log_event("orphan_object", level=logging.WARNING, key=key)
        winner = await session.scalar(
            select(Document).where(
                Document.kb_id == kb_id, Document.content_hash == content_hash
            )
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_duplicate_detail(winner.name if winner else filename),
        ) from None

    await session.refresh(document)
    await _enqueue_or_mark_failed(session, queue, document)
    return document


@kb_router.post(
    "/{kb_id}/documents/url", response_model=DocumentRead, status_code=status.HTTP_201_CREATED
)
async def create_url_document(
    kb_id: uuid.UUID,
    payload: DocumentUrlCreate,
    admin: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    queue: Annotated[TaskQueue, Depends(get_task_queue)],
) -> Document:
    await _get_kb_or_404(session, kb_id)

    url = payload.url.strip()
    name = (payload.name or "").strip() or url
    # URL 没有文件内容，用 URL 本身算 hash——同一个链接在同一库里只登记一次
    content_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()

    existing = await session.scalar(
        select(Document).where(
            Document.kb_id == kb_id, Document.content_hash == content_hash
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"该链接已存在于本知识库中（《{existing.name}》）",
        )

    document = Document(
        kb_id=kb_id,
        name=name,
        source_type=DocumentSourceType.URL.value,
        source_uri=url,
        mime_type="text/html",
        size_bytes=0,
        content_hash=content_hash,
        status=DocumentStatus.PENDING.value,
        uploaded_by=admin.id,
    )
    session.add(document)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="该链接已存在于本知识库中"
        ) from None

    await session.refresh(document)
    await _enqueue_or_mark_failed(session, queue, document)
    return document


@kb_router.get("/{kb_id}/documents", response_model=list[DocumentRead])
async def list_documents(
    kb_id: uuid.UUID,
    _: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[Document]:
    await _get_kb_or_404(session, kb_id)
    rows = await session.scalars(
        select(Document)
        .where(Document.kb_id == kb_id)
        # 新的在前：用户刚传完就想看到它
        .order_by(Document.created_at.desc())
    )
    return list(rows)


@router.get("/{document_id}", response_model=DocumentRead)
async def get_document(
    document_id: uuid.UUID,
    _: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Document:
    return await _get_document_or_404(session, document_id)


@router.post("/{document_id}/reingest", response_model=DocumentRead)
async def reingest_document(
    document_id: uuid.UUID,
    _: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    queue: Annotated[TaskQueue, Depends(get_task_queue)],
) -> Document:
    document = await _get_document_or_404(session, document_id)

    if document.status in _RUNNING_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该文档正在处理中，请等它结束后再重试",
        )

    document.status = DocumentStatus.PENDING.value
    document.progress = 0
    document.error_message = None
    await session.commit()
    await session.refresh(document)

    await _enqueue_or_mark_failed(session, queue, document)
    return document


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    _: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    vectors: Annotated[VectorStore, Depends(get_vector_store)],
) -> Response:
    document = await _get_document_or_404(session, document_id)

    # 先取出来：commit 之后 ORM 对象就过期了，再读属性会去查一条已经不存在的行
    kb_id = document.kb_id
    source_uri = document.source_uri
    source_type = document.source_type

    # chunks 行由外键 ON DELETE CASCADE 带走
    await session.delete(document)
    await session.commit()

    # **数据库先落地，再清外部状态。** 反过来的话，删完向量、删行却失败，
    # 就会出现「知识库还在、文档还在、检索却什么都找不到」这种最难查的状态。
    # 现在这个顺序最坏只留下几个没人引用的垃圾对象
    await _cleanup_external(kb_id, document_id, source_type, source_uri, store, vectors)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _cleanup_external(
    kb_id: uuid.UUID,
    document_id: uuid.UUID,
    source_type: str,
    source_uri: str,
    store: ObjectStore,
    vectors: VectorStore,
) -> None:
    """清理对象存储与向量。失败只记日志——删除本身已经成功了，
    不能因为清理失败就把 204 变成 500。"""
    try:
        await vectors.delete_document(kb_id, document_id)
    except Exception as exc:  # noqa: BLE001
        log_event(
            "cleanup_vectors_failed",
            level=logging.WARNING,
            document_id=str(document_id),
            kb_id=str(kb_id),
            error=str(exc),
        )

    if source_type != DocumentSourceType.FILE.value:
        return
    try:
        await store.delete(source_uri)
    except Exception as exc:  # noqa: BLE001
        log_event(
            "cleanup_object_failed",
            level=logging.WARNING,
            document_id=str(document_id),
            key=source_uri,
            error=str(exc),
        )
