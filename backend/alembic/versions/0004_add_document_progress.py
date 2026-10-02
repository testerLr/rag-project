"""文档摄取进度

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """加 documents.progress。

    前端要显示「嵌入中 45%」这种进度（设计文档第 10 节），靠 status 推不出来——
    只有嵌入是分批可量化的，必须由后端算好落库。

    server_default="0" 而不是仅 default：ALTER TABLE 加 NOT NULL 列时，
    已有行必须能拿到值，否则迁移直接失败。

    加完立刻回填：迁移前就 ready 的文档如果不回填，列表上会显示「已完成 0%」。
    """
    op.add_column(
        "documents",
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute("UPDATE documents SET progress = 100 WHERE status = 'ready'")


def downgrade() -> None:
    op.drop_column("documents", "progress")
