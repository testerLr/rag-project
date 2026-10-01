import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
try:
    from testcontainers.community.postgres import PostgresContainer
except ModuleNotFoundError:  # testcontainers < 4.x：community 子包尚不存在
    # pyproject.toml 声明的版本下限早于 community 命名空间，回退到旧导入路径。
    # 只捕获 ModuleNotFoundError：若 community 子包自身导入失败，应暴露而非被掩盖。
    from testcontainers.postgres import PostgresContainer

from app.db import get_session
from app.main import app
from app.models import Base, User, UserRole
from app.security import hash_password

ADMIN_PASSWORD = "admin-test-pw"
USER_PASSWORD = "user-test-pw"


@pytest.fixture(scope="session")
def pg_container():
    """整个测试会话共用一个 Postgres 容器。

    容器是同步的、不占事件循环，所以可以放心用 session 作用域；
    下面的 engine 刻意做成函数作用域，避免 asyncpg 连接跨事件循环报错。
    """
    with PostgresContainer("pgvector/pgvector:pg17", driver="asyncpg") as pg:
        yield pg


@pytest_asyncio.fixture
async def engine(pg_container):
    eng = create_async_engine(pg_container.get_connection_url())
    async with eng.begin() as conn:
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
