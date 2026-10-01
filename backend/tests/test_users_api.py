import pytest


async def test_list_users_requires_admin(client, user_headers):
    response = await client.get("/api/users", headers=user_headers)

    assert response.status_code == 403
    assert response.json()["detail"] == "该操作需要管理员权限"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        (
            "POST",
            "/api/users",
            {"username": "x", "password": "x-pw-123456", "role": "user"},
        ),
        (
            "PATCH",
            "/api/users/00000000-0000-0000-0000-000000000000",
            {"role": "admin"},
        ),
    ],
)
async def test_write_routes_require_admin(client, user_headers, method, path, body):
    # 该用例存在的原因：POST/PATCH 也必须拒绝普通用户，否则漏挂 AdminUser 依赖不会被发现
    response = await client.request(method, path, headers=user_headers, json=body)

    assert response.status_code == 403
    assert response.json()["detail"] == "该操作需要管理员权限"


async def test_create_user_and_list_it(client, admin_headers):
    created = await client.post(
        "/api/users",
        headers=admin_headers,
        json={"username": "newbie", "password": "newbie-pw-123", "role": "user"},
    )
    assert created.status_code == 201, created.text

    listed = await client.get("/api/users", headers=admin_headers)
    usernames = [u["username"] for u in listed.json()]

    assert "newbie" in usernames


async def test_create_user_with_duplicate_username_returns_409(client, admin_headers):
    payload = {"username": "dupe", "password": "dupe-pw-123", "role": "user"}
    first = await client.post("/api/users", headers=admin_headers, json=payload)
    assert first.status_code == 201

    second = await client.post("/api/users", headers=admin_headers, json=payload)

    assert second.status_code == 409
    assert second.json()["detail"] == "用户名 dupe 已存在"


async def test_create_user_with_short_password_returns_422(client, admin_headers):
    response = await client.post(
        "/api/users",
        headers=admin_headers,
        json={"username": "shortpw", "password": "123", "role": "user"},
    )

    assert response.status_code == 422


async def test_patch_user_changes_role(client, admin_headers):
    created = await client.post(
        "/api/users",
        headers=admin_headers,
        json={"username": "promote", "password": "promote-pw-123", "role": "user"},
    )
    user_id = created.json()["id"]

    patched = await client.patch(
        f"/api/users/{user_id}", headers=admin_headers, json={"role": "admin"}
    )

    assert patched.status_code == 200
    assert patched.json()["role"] == "admin"


async def test_patch_user_deactivates_and_login_is_blocked(client, admin_headers):
    created = await client.post(
        "/api/users",
        headers=admin_headers,
        json={"username": "doomed", "password": "doomed-pw-123", "role": "user"},
    )
    user_id = created.json()["id"]

    await client.patch(
        f"/api/users/{user_id}", headers=admin_headers, json={"is_active": False}
    )
    login = await client.post(
        "/api/auth/login", json={"username": "doomed", "password": "doomed-pw-123"}
    )

    assert login.status_code == 403


async def test_patch_unknown_user_returns_404(client, admin_headers):
    response = await client.patch(
        "/api/users/00000000-0000-0000-0000-000000000000",
        headers=admin_headers,
        json={"role": "admin"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "用户不存在"


async def test_admin_cannot_deactivate_self(client, admin_headers):
    me = await client.get("/api/auth/me", headers=admin_headers)

    response = await client.patch(
        f"/api/users/{me.json()['id']}", headers=admin_headers, json={"is_active": False}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "不能停用当前登录的账号"


async def test_cannot_demote_last_admin(client, admin_headers):
    # 默认部署只有一个管理员：降级它会留下零管理员，系统再也无法建用户/知识库
    me = await client.get("/api/auth/me", headers=admin_headers)

    response = await client.patch(
        f"/api/users/{me.json()['id']}", headers=admin_headers, json={"role": "user"}
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "不能移除最后一个管理员"


async def test_can_demote_admin_when_another_admin_remains(client, admin_headers):
    # 守卫不能误伤：还有第二个管理员时，降级第一个应放行
    other = await client.post(
        "/api/users",
        headers=admin_headers,
        json={"username": "admin2", "password": "admin2-pw-123", "role": "admin"},
    )
    assert other.status_code == 201, other.text

    me = await client.get("/api/auth/me", headers=admin_headers)
    response = await client.patch(
        f"/api/users/{me.json()['id']}", headers=admin_headers, json={"role": "user"}
    )

    assert response.status_code == 200
    assert response.json()["role"] == "user"


async def test_cannot_demote_last_admin_when_other_admin_inactive(client, admin_headers):
    # 被停用的管理员不计入“在职管理员”，它兜不住系统
    created = await client.post(
        "/api/users",
        headers=admin_headers,
        json={"username": "admin3", "password": "admin3-pw-123", "role": "admin"},
    )
    other_id = created.json()["id"]
    await client.patch(
        f"/api/users/{other_id}", headers=admin_headers, json={"is_active": False}
    )

    me = await client.get("/api/auth/me", headers=admin_headers)
    response = await client.patch(
        f"/api/users/{me.json()['id']}", headers=admin_headers, json={"role": "user"}
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "不能移除最后一个管理员"
