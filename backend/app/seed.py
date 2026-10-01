import logging

from sqlalchemy import select

from app.config import settings
from app.db import SessionFactory
from app.models import User, UserRole
from app.security import hash_password

logger = logging.getLogger(__name__)


async def ensure_admin_user() -> None:
    """首次启动时创建管理员。已存在任何管理员则跳过。"""
    async with SessionFactory() as session:
        existing = await session.scalar(
            select(User).where(User.role == UserRole.ADMIN.value).limit(1)
        )
        if existing is not None:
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
