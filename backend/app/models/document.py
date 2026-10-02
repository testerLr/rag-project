import enum
import uuid

from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class DocumentStatus(str, enum.Enum):
    """文档状态机，见设计文档 6.6。

    中间态（PARSING/CHUNKING/EMBEDDING）是 worker 崩溃后判断「卡住了」的依据，
    `app/worker.py` 的滞留任务回收靠的就是它们。
    """

    PENDING = "pending"
    PARSING = "parsing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    READY = "ready"
    FAILED = "failed"


class DocumentSourceType(str, enum.Enum):
    FILE = "file"
    URL = "url"


class Document(Base, TimestampMixin):
    __tablename__ = "documents"
    __table_args__ = (
        # 同一知识库里重复上传同一个文件直接拒绝，见设计文档 5 节
        UniqueConstraint("kb_id", "content_hash", name="uq_documents_kb_id_content_hash"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    kb_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # 对象存储 key（本地文件系统下的相对路径）或原始 URL
    source_uri: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DocumentStatus.PENDING.value, index=True
    )
    # 阶段进度 0–100。映射规则见 app/services/ingestion.py 的 _STAGE_PROGRESS：
    # 解析/切片是单次调用、没有中间刻度，只有嵌入是分批可量化的
    progress: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0", default=0)
    # 失败原因，中文人话，前端原样展示
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
