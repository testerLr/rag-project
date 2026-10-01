"""迁移脚本的自动化覆盖。

其余 DB 测试都用 Base.metadata.create_all 直接建表，从不执行 alembic 迁移，
因此手写的迁移脚本（alembic/versions/0001_initial_schema.py）即使写错也能全绿。
本文件用 alembic 的编程式 API 真正跑一遍 upgrade head，再断言迁移得到的库结构
与 ORM 元数据完全一致（无 drift）。
"""

import asyncio
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy.engine import make_url

from app.config import settings
from app.models import Base

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def _point_settings_at_container(pg_container, monkeypatch) -> None:
    """让 app.config.settings.database_url 指向测试容器。

    alembic/env.py 在运行时读取 settings.database_url 注入 sqlalchemy.url，
    所以这里改的是 env.py 实际走的同一条路径，而不是另写一份 URL。
    """
    url = make_url(pg_container.get_connection_url())
    monkeypatch.setattr(settings, "postgres_host", url.host)
    monkeypatch.setattr(settings, "postgres_port", url.port)
    monkeypatch.setattr(settings, "postgres_db", url.database)
    monkeypatch.setattr(settings, "postgres_user", url.username)
    monkeypatch.setattr(settings, "postgres_password", url.password)


async def test_upgrade_head_matches_orm_metadata(engine, pg_container, monkeypatch):
    _point_settings_at_container(pg_container, monkeypatch)

    # engine 夹具已用 create_all 建过表；先清空，让 alembic 从零建库，
    # 否则 upgrade 会因表已存在而失败，也就验证不到迁移脚本本身。
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    def _run_upgrade() -> None:
        cfg = Config(str(ALEMBIC_INI))
        # 显式指向 backend 目录，避免依赖运行时 cwd。
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        cfg.set_main_option("prepend_sys_path", str(BACKEND_DIR))
        command.upgrade(cfg, "head")

    # env.py 用 asyncio.run 驱动异步迁移，无法在已有事件循环内直接调用；
    # 放到线程里执行（该线程没有运行中的事件循环）。
    await asyncio.to_thread(_run_upgrade)

    async with engine.connect() as conn:

        def _diff(sync_conn):
            context = MigrationContext.configure(sync_conn)
            return compare_metadata(context, Base.metadata)

        diffs = await conn.run_sync(_diff)

    # 有任何差异都说明迁移脚本与 ORM 模型不同步。
    assert diffs == []
