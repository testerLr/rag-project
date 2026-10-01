import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import AdminUser
from app.models import User, UserRole
from app.schemas.user import UserCreate, UserRead, UserUpdate
from app.security import hash_password

router = APIRouter()


@router.get("", response_model=list[UserRead])
async def list_users(
    _: AdminUser,
    session: AsyncSession = Depends(get_session),
) -> list[User]:
    result = await session.scalars(select(User).order_by(User.created_at))
    return list(result)


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    _: AdminUser,
    session: AsyncSession = Depends(get_session),
) -> User:
    exists = await session.scalar(select(User).where(User.username == payload.username))
    if exists is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"用户名 {payload.username} 已存在",
        )

    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        # 并发兜底：两个请求可能同时通过上面的预检查，随后由唯一约束在这里抛出
        # IntegrityError。回滚会话并返回与预检查完全相同的 409，避免泄漏成 500。
        # 勿删：它专为预检查与提交之间的竞态窗口而存在，常规路径走不到这里。
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"用户名 {payload.username} 已存在",
        )
    await session.refresh(user)
    return user


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    admin: AdminUser,
    session: AsyncSession = Depends(get_session),
) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")

    # 以“客户端是否包含该键”而非“值是否为 None”判断意图，这样显式的 null 也有意义。
    fields = payload.model_fields_set

    if payload.is_active is False and user.id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="不能停用当前登录的账号"
        )

    # 最后一个管理员保护：若本次更新会让系统再无在职管理员（降级或停用最后一名），
    # 则拒绝——默认部署只有一个种子管理员，放行会让系统再也无法创建用户/知识库。
    # 注意：(1) 自停用守卫在上方优先返回更具体的 400，保持既有行为不变；
    #       (2) 这是 check-then-act，并发下理论上可被竞态绕过，此处接受，不加锁。
    if user.role == UserRole.ADMIN.value and user.is_active:
        demoting = "role" in fields and payload.role not in (None, UserRole.ADMIN.value)
        deactivating = "is_active" in fields and payload.is_active is False
        if demoting or deactivating:
            active_admins = await session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == UserRole.ADMIN.value, User.is_active.is_(True))
            )
            if active_admins <= 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="不能移除最后一个管理员",
                )

    if "password" in fields and payload.password is not None:
        user.password_hash = hash_password(payload.password)
    # role / is_active 皆为 NOT NULL 列：显式 null 无意义，忽略而非落库造成 500。
    if "role" in fields and payload.role is not None:
        user.role = payload.role
    if "is_active" in fields and payload.is_active is not None:
        user.is_active = payload.is_active

    await session.commit()
    await session.refresh(user)
    return user
