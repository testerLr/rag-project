"""汇总导出全部模型。

Alembic 的 env.py 依赖这个模块被导入，才能通过 Base.metadata 发现所有表。
新增模型必须在这里导出，否则 autogenerate 会漏掉它。
"""

from app.models.base import Base, TimestampMixin, uuid_pk
from app.models.chunk import Chunk
from app.models.document import Document, DocumentSourceType, DocumentStatus
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User, UserRole

__all__ = [
    "Base",
    "Chunk",
    "Document",
    "DocumentSourceType",
    "DocumentStatus",
    "KnowledgeBase",
    "TimestampMixin",
    "User",
    "UserRole",
    "uuid_pk",
]
