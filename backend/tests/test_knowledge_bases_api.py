import pytest

from app.config import settings


async def test_any_logged_in_user_can_list_kbs(client, user_headers):
    response = await client.get("/api/kbs", headers=user_headers)

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/kbs", {"name": "产品文档"}),
        ("PATCH", "/api/kbs/00000000-0000-0000-0000-000000000000", {"name": "改不动"}),
        ("DELETE", "/api/kbs/00000000-0000-0000-0000-000000000000", None),
    ],
)
async def test_write_routes_require_admin(client, user_headers, method, path, body):
    # 该用例存在的原因：POST/PATCH/DELETE 也必须拒绝普通用户，否则漏挂 AdminUser 依赖不会被发现
    response = await client.request(method, path, headers=user_headers, json=body)

    assert response.status_code == 403
    assert response.json()["detail"] == "该操作需要管理员权限"


async def test_create_kb_records_embedding_config(client, admin_headers):
    response = await client.post(
        "/api/kbs",
        headers=admin_headers,
        json={"name": "产品文档", "description": "对外产品说明"},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "产品文档"
    assert body["description"] == "对外产品说明"
    # 建库时必须固化嵌入模型和维度，检索时要靠它选对模型
    assert body["embedding_model"] == settings.embedding_model
    assert body["embedding_dim"] == settings.embedding_dim


async def test_create_kb_with_duplicate_name_returns_409(client, admin_headers):
    payload = {"name": "重名测试"}
    assert (await client.post("/api/kbs", headers=admin_headers, json=payload)).status_code == 201

    second = await client.post("/api/kbs", headers=admin_headers, json=payload)

    assert second.status_code == 409
    assert second.json()["detail"] == "知识库 重名测试 已存在"


async def test_create_kb_with_empty_name_returns_422(client, admin_headers):
    response = await client.post("/api/kbs", headers=admin_headers, json={"name": ""})

    assert response.status_code == 422


async def test_get_kb_by_id_returns_detail(client, admin_headers):
    created = await client.post("/api/kbs", headers=admin_headers, json={"name": "详情测试"})
    kb_id = created.json()["id"]

    response = await client.get(f"/api/kbs/{kb_id}", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["id"] == kb_id


async def test_get_unknown_kb_returns_404(client, admin_headers):
    response = await client.get(
        "/api/kbs/00000000-0000-0000-0000-000000000000", headers=admin_headers
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "知识库不存在"


async def test_patch_kb_renames_it(client, admin_headers):
    created = await client.post("/api/kbs", headers=admin_headers, json={"name": "旧名字"})
    kb_id = created.json()["id"]

    response = await client.patch(
        f"/api/kbs/{kb_id}", headers=admin_headers, json={"name": "新名字"}
    )

    assert response.status_code == 200
    assert response.json()["name"] == "新名字"


async def test_patch_kb_clears_description(client, admin_headers):
    # 显式传 description: null 表示清空，必须真正落库（否则 UI 报成功但旧描述仍在）
    created = await client.post(
        "/api/kbs",
        headers=admin_headers,
        json={"name": "清空描述", "description": "原有描述"},
    )
    kb_id = created.json()["id"]

    response = await client.patch(
        f"/api/kbs/{kb_id}", headers=admin_headers, json={"description": None}
    )

    assert response.status_code == 200, response.text
    assert response.json()["description"] is None

    # 再取一次，确认清空已持久化而不只是本次响应里省略
    fetched = await client.get(f"/api/kbs/{kb_id}", headers=admin_headers)
    assert fetched.json()["description"] is None


async def test_patch_kb_omitting_description_keeps_it(client, admin_headers):
    # 省略该键与显式 null 语义不同：省略必须保留原值
    created = await client.post(
        "/api/kbs",
        headers=admin_headers,
        json={"name": "保留描述", "description": "保留我"},
    )
    kb_id = created.json()["id"]

    response = await client.patch(
        f"/api/kbs/{kb_id}", headers=admin_headers, json={"name": "改名保留描述"}
    )

    assert response.status_code == 200
    assert response.json()["description"] == "保留我"


async def test_delete_kb_removes_it(client, admin_headers):
    created = await client.post("/api/kbs", headers=admin_headers, json={"name": "待删除"})
    kb_id = created.json()["id"]

    deleted = await client.delete(f"/api/kbs/{kb_id}", headers=admin_headers)
    assert deleted.status_code == 204

    assert (await client.get(f"/api/kbs/{kb_id}", headers=admin_headers)).status_code == 404
