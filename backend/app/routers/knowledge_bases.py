import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.deps import AdminUser, CurrentUser
from app.logging_setup import log_event
from app.models import KnowledgeBase
from app.providers import get_object_store, get_vector_store
from app.schemas.knowledge_base import (
    KnowledgeBaseCreate,
    KnowledgeBaseRead,
    KnowledgeBaseUpdate,
)
from app.services.vector_store import VectorStore
from app.storage.objects import ObjectStore

router = APIRouter()


async def _get_or_404(session: AsyncSession, kb_id: uuid.UUID) -> KnowledgeBase:
    kb = await session.get(KnowledgeBase, kb_id)
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")
    return kb


async def _assert_name_available(
    session: AsyncSession, name: str, exclude_id: uuid.UUID | None = None
) -> None:
    stmt = select(KnowledgeBase).where(KnowledgeBase.name == name)
    if exclude_id is not None:
        stmt = stmt.where(KnowledgeBase.id != exclude_id)
    if await session.scalar(stmt) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"知识库 {name} 已存在"
        )


@router.get("", response_model=list[KnowledgeBaseRead])
async def list_knowledge_bases(
    _: CurrentUser,
    session: AsyncSession = Depends(get_session),
) -> list[KnowledgeBase]:
    result = await session.scalars(select(KnowledgeBase).order_by(KnowledgeBase.created_at))
    return list(result)


@router.post("", response_model=KnowledgeBaseRead, status_code=status.HTTP_201_CREATED)
async def create_knowledge_base(
    payload: KnowledgeBaseCreate,
    admin: AdminUser,
    session: AsyncSession = Depends(get_session),
) -> KnowledgeBase:
    await _assert_name_available(session, payload.name)

    kb = KnowledgeBase(
        name=payload.name,
        description=payload.description,
        # 固化建库时的嵌入配置：换模型必须建新库，否则向量空间不匹配
        embedding_model=settings.embedding_model,
        embedding_dim=settings.embedding_dim,
        created_by=admin.id,
    )
    session.add(kb)
    try:
        await session.commit()
    except IntegrityError:
        # 并发兜底：两个请求可能同时通过上面的预检查，随后由 name 唯一约束在这里抛出
        # IntegrityError。回滚会话并返回与预检查完全相同的 409，避免泄漏成 500。
        # 勿删：它专为预检查与提交之间的竞态窗口而存在，常规路径走不到这里。
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"知识库 {payload.name} 已存在",
        )
    await session.refresh(kb)
    return kb


@router.get("/{kb_id}", response_model=KnowledgeBaseRead)
async def get_knowledge_base(
    kb_id: uuid.UUID,
    _: CurrentUser,
    session: AsyncSession = Depends(get_session),
) -> KnowledgeBase:
    return await _get_or_404(session, kb_id)


@router.patch("/{kb_id}", response_model=KnowledgeBaseRead)
async def update_knowledge_base(
    kb_id: uuid.UUID,
    payload: KnowledgeBaseUpdate,
    _: AdminUser,
    session: AsyncSession = Depends(get_session),
) -> KnowledgeBase:
    kb = await _get_or_404(session, kb_id)

    # 以“客户端是否包含该键”而非“值是否为 None”判断意图：
    # 显式传 description: null 代表清空，必须落库；省略该键才是不改动。
    fields = payload.model_fields_set

    # name 是 NOT NULL 列：显式 null 不构成改名，忽略。
    if "name" in fields and payload.name is not None and payload.name != kb.name:
        await _assert_name_available(session, payload.name, exclude_id=kb.id)
        kb.name = payload.name

    # description 可空：显式 null 表示清空。
    if "description" in fields:
        kb.description = payload.description

    try:
        await session.commit()
    except IntegrityError:
        # 并发兜底：同 create，改名同样可能撞上 name 唯一约束。
        # 用 kb.name（上面刚赋值的实际名称）而非 payload.name，后者在纯描述更新时为 None。
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"知识库 {kb.name} 已存在",
        )
    await session.refresh(kb)
    return kb


@router.delete("/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_base(
    kb_id: uuid.UUID,
    _: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    store: Annotated[ObjectStore, Depends(get_object_store)],
    vectors: Annotated[VectorStore, Depends(get_vector_store)],
) -> Response:
    kb = await _get_or_404(session, kb_id)

    # documents / chunks 行由外键 ON DELETE CASCADE 带走
    await session.delete(kb)
    await session.commit()

    # **数据库先落地，再清外部状态。** 这个顺序下最坏只留下无人引用的垃圾；
    # 反过来则可能出现「知识库还在、向量却被 drop 了」——检索静默返回空，
    # 而界面上一切正常，是最难查的那种故障
    try:
        await vectors.drop_collection(kb_id)
    except Exception as exc:  # noqa: BLE001
        log_event("drop_collection_failed", level=logging.WARNING, kb_id=str(kb_id), error=str(exc))

    try:
        await store.delete_prefix(f"{kb_id}/")
    except Exception as exc:  # noqa: BLE001
        log_event("delete_objects_failed", level=logging.WARNING, kb_id=str(kb_id), error=str(exc))

    return Response(status_code=status.HTTP_204_NO_CONTENT)
