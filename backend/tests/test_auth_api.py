from app.seed import ensure_admin_user


async def test_login_with_correct_credentials_returns_token(client, admin_headers):
    # admin_headers 夹具本身断言了登录返回 200，这里验证 token 可用
    response = await client.get("/api/auth/me", headers=admin_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "admin1"
    assert body["role"] == "admin"


async def test_login_with_wrong_password_returns_401(client, admin_headers):
    response = await client.post(
        "/api/auth/login", json={"username": "admin1", "password": "wrong-password"}
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "用户名或密码错误"


async def test_login_with_unknown_username_returns_same_401(client):
    response = await client.post(
        "/api/auth/login", json={"username": "nobody", "password": "whatever-pw"}
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "用户名或密码错误"


async def test_login_with_inactive_user_returns_403(client, session, admin_headers):
    from app.models import User, UserRole
    from app.security import hash_password

    session.add(
        User(
            username="disabled1",
            password_hash=hash_password("disabled-pw"),
            role=UserRole.USER.value,
            is_active=False,
        )
    )
    await session.commit()

    response = await client.post(
        "/api/auth/login", json={"username": "disabled1", "password": "disabled-pw"}
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "该账号已被停用"


async def test_login_with_inactive_user_and_wrong_password_returns_401(client, session):
    from app.models import User, UserRole
    from app.security import hash_password

    session.add(
        User(
            username="disabled2",
            password_hash=hash_password("disabled-pw"),
            role=UserRole.USER.value,
            is_active=False,
        )
    )
    await session.commit()

    response = await client.post(
        "/api/auth/login", json={"username": "disabled2", "password": "wrong-password"}
    )

    # 密码错误时不能因账号被停用而返回 403，否则会泄露该账号存在的事实
    assert response.status_code == 401
    assert response.json()["detail"] == "用户名或密码错误"


async def test_me_without_token_returns_401(client):
    response = await client.get("/api/auth/me")

    assert response.status_code == 401


async def test_me_with_garbage_token_returns_401(client):
    response = await client.get(
        "/api/auth/me", headers={"Authorization": "Bearer not-a-real-token"}
    )

    assert response.status_code == 401


async def test_seed_creates_admin_only_once(session, session_factory, monkeypatch):
    from app import seed as seed_module

    # 让 seed 走测试用的 session factory
    monkeypatch.setattr(seed_module, "SessionFactory", session_factory)

    await seed_module.ensure_admin_user()
    await seed_module.ensure_admin_user()

    from sqlalchemy import func, select

    from app.models import User, UserRole

    count = await session.scalar(
        select(func.count()).select_from(User).where(User.role == UserRole.ADMIN.value)
    )
    assert count == 1
