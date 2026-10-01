"""启用 pgvector 扩展

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-01
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """建 vector 扩展。

    扩展由迁移负责，**不让 langchain-postgres 的 PGVector 自动建**——两处都建
    会撞车，且自动建只在首次用到时才发生，届时失败点埋在业务代码里，排查成本高。
    这条决定在设计文档第五节，二选一，不要两个都做。

    IF NOT EXISTS 是必要的：`.128` 上该扩展可能已被别的库或手工装过。
    """
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    """刻意不删。

    DROP EXTENSION 会连带删掉所有 vector 列及其数据，而且这个扩展可能被同一个
    库里的其他东西用着。让一次 `alembic downgrade` 悄悄造成这种破坏，风险远大于
    它带来的对称性。真要删，请手工执行并先确认没有依赖。
    """
