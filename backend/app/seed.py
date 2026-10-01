import logging

from sqlalchemy import select

from app.config import settings
from app.db import SessionFactory
from app.models import User, UserRole
from app.security import hash_password

logger = logging.getLogger(__name__)


async def ensure_admin_user() -> None:
    """确保配置的管理员账号存在且具备管理员角色。

    以“用户名”为准做幂等修复，而不是盲插：若同名用户已存在，直接 INSERT 会撞上
    users.username 唯一索引，IntegrityError 未捕获会让 uvicorn 启动失败，
    且只能靠手工改库才能恢复（正是“最后一个管理员被降级”后可能出现的状态）。
    本系统没有自助注册——用户只能由管理员创建——所以把已存在的同名账号就地提升为
    管理员是一条安全的修复路径，不是提权入口。
    """
    async with SessionFactory() as session:
        existing = await session.scalar(
            select(User).where(User.username == settings.admin_username)
        )

        if existing is None:
            # 配置的用户名没被占用，但这不代表该建号：若系统里已经有别的管理员，
            # 就什么都不做。否则每次重启都会凭 settings.admin_password 造出一个
            # 新的默认口令管理员——那是提权面，不是修复。
            other_admin = await session.scalar(
                select(User.id).where(User.role == UserRole.ADMIN.value).limit(1)
            )
            if other_admin is not None:
                return

            session.add(
                User(
                    username=settings.admin_username,
                    password_hash=hash_password(settings.admin_password),
                    role=UserRole.ADMIN.value,
                )
            )
            await session.commit()
            logger.warning(
                "已创建初始管理员账号 %s，请立刻修改密码", settings.admin_username
            )
            return

        if existing.role != UserRole.ADMIN.value:
            # 同名账号存在但不是管理员：就地提升，避免唯一索引冲突导致启动失败。
            existing.role = UserRole.ADMIN.value
            await session.commit()
            logger.warning(
                "用户 %s 已存在但不是管理员，已提升为管理员以恢复管理入口",
                settings.admin_username,
            )
            return

        # 已经是管理员：幂等，无需任何操作。
