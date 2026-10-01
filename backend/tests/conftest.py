import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
try:
    from testcontainers.community.postgres import PostgresContainer
except ModuleNotFoundError:  # testcontainers < 4.x：community 子包尚不存在
    # pyproject.toml 声明的版本下限早于 community 命名空间，回退到旧导入路径。
    # 只捕获 ModuleNotFoundError：若 community 子包自身导入失败，应暴露而非被掩盖。
    from testcontainers.postgres import PostgresContainer

from app.config import settings
from app.db import get_session
from app.main import app
from app.models import Base, User, UserRole
from app.security import hash_password

ADMIN_PASSWORD = "admin-test-pw"
USER_PASSWORD = "user-test-pw"


def _assert_is_test_database(url: str) -> None:
    """拒绝把外部测试库指向业务库。

    engine 夹具在每个用例前都 drop_all + create_all，指错库等于删库，
    而且不会报错、只会静默清空。库名不含 test 的一律拒绝。
    """
    name = make_url(url).database or ""
    if "test" not in name.lower():
        raise RuntimeError(
            f"TEST_DATABASE_URL 指向的库名 {name!r} 不含 'test'，拒绝运行："
            "这些测试会清空该库的全部表。请改用专用测试库（如 rag_test）。"
        )


@pytest.fixture(scope="session")
def database_url():
    """测试库连接串。

    默认起一个一次性 Postgres 容器（testcontainers，需要本机 Docker）。
    若配置了 TEST_DATABASE_URL，则改连外部测试库——用于开发机没有 Docker、
    中间件部署在另一台机器上的场景。

    容器是同步的、不占事件循环，所以可以放心用 session 作用域；
    下面的 engine 刻意做成函数作用域，避免 asyncpg 连接跨事件循环报错。
    """
    if settings.test_database_url:
        _assert_is_test_database(settings.test_database_url)
        yield settings.test_database_url
        return

    with PostgresContainer("pgvector/pgvector:pg17", driver="asyncpg") as pg:
        yield pg.get_connection_url()


@pytest_asyncio.fixture
async def engine(database_url):
    eng = create_async_engine(database_url)
    async with eng.begin() as conn:
        # 测试建表走 `create_all`，不走 alembic，所以 0002 迁移里的 CREATE EXTENSION
        # 在这里不会执行。M2 的 chunks 表带 vector 列，缺了扩展 create_all 会直接失败——
        # 偏偏迁移漂移测试仍然全过（它只比元数据，不建业务表），是最难查的那种组合。
        # 因此这里必须显式补上。
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        # 同上：这两张表不由我们的 Base 管理，drop_all 清不掉。
        # 留着会让向量维度被上一次运行的残留锁死（见本步骤开头的说明）。
        await conn.execute(text("DROP TABLE IF EXISTS langchain_pg_embedding"))
        await conn.execute(text("DROP TABLE IF EXISTS langchain_pg_collection"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def session(session_factory):
    async with session_factory() as s:
        yield s


@pytest_asyncio.fixture
async def client(session_factory):
    async def _override_get_session():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = _override_get_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    # 只移除本夹具注册的覆盖，避免误清其他夹具设置的 dependency_overrides。
    app.dependency_overrides.pop(get_session, None)


async def _create_user(session, username: str, password: str, role: str) -> User:
    user = User(
        username=username,
        password_hash=hash_password(password),
        role=role,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _login(client: AsyncClient, username: str, password: str) -> dict[str, str]:
    response = await client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest_asyncio.fixture
async def admin_headers(client, session) -> dict[str, str]:
    await _create_user(session, "admin1", ADMIN_PASSWORD, UserRole.ADMIN.value)
    return await _login(client, "admin1", ADMIN_PASSWORD)


@pytest_asyncio.fixture
async def user_headers(client, session) -> dict[str, str]:
    await _create_user(session, "user1", USER_PASSWORD, UserRole.USER.value)
    return await _login(client, "user1", USER_PASSWORD)
