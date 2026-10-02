from app.errors import humanize_validation_errors


def test_missing_field_names_the_field_in_chinese():
    errors = [
        {
            "type": "missing",
            "loc": ["body", "username"],
            "msg": "Field required",
            "input": {},
        }
    ]
    assert humanize_validation_errors(errors) == "缺少必填字段：用户名"


def test_too_short_reports_the_limit():
    errors = [
        {
            "type": "string_too_short",
            "loc": ["body", "password"],
            "msg": "String should have at least 8 characters",
            "ctx": {"min_length": 8},
        }
    ]
    assert humanize_validation_errors(errors) == "密码至少 8 个字符"


def test_too_long_reports_the_limit():
    errors = [
        {
            "type": "string_too_long",
            "loc": ["body", "name"],
            "msg": "String should have at most 255 characters",
            "ctx": {"max_length": 255},
        }
    ]
    assert humanize_validation_errors(errors) == "名称最多 255 个字符"


def test_unknown_field_label_falls_back_to_the_raw_name():
    # 没登记过的字段不能渲染成 None，也不能不说是哪个字段
    errors = [{"type": "missing", "loc": ["body", "some_new_field"], "msg": "Field required"}]
    assert humanize_validation_errors(errors) == "缺少必填字段：some_new_field"


def test_unknown_error_type_falls_back_to_a_generic_chinese_sentence():
    errors = [{"type": "some_future_type", "loc": ["body", "x"], "msg": "Whatever"}]
    message = humanize_validation_errors(errors)
    assert message == "请求参数有误，请检查后重试"


def test_location_prefix_is_skipped():
    # loc 形如 ["body", "items", 0, "name"]：取最后一段可读的名字，别渲染出下标
    errors = [
        {
            "type": "string_too_short",
            "loc": ["body", "items", 0, "name"],
            "msg": "x",
            "ctx": {"min_length": 2},
        }
    ]
    assert humanize_validation_errors(errors) == "名称至少 2 个字符"


def test_only_the_first_error_is_reported():
    # 一次全报出来在 UI 上是一堵墙，用户也只改得动一个
    errors = [
        {"type": "missing", "loc": ["body", "username"], "msg": "x"},
        {"type": "missing", "loc": ["body", "password"], "msg": "x"},
    ]
    assert humanize_validation_errors(errors) == "缺少必填字段：用户名"


def test_empty_error_list_still_returns_chinese():
    # FastAPI 理论上不会给空列表，但兜底不能返回空串——
    # 空 detail 前端会渲染成一片空白
    assert humanize_validation_errors([]) == "请求参数有误，请检查后重试"


def test_non_utf8_friendly_input_does_not_raise():
    # loc 里可能混进 int / 怪值；这个函数在异常处理器里跑，
    # 它自己抛异常会变成 500 —— 比原来的 422 还糟
    assert humanize_validation_errors([{"type": "missing", "loc": [0, None]}])


def test_handler_is_registered_on_the_app_and_returns_a_chinese_string():
    """接线测试：光有纯函数不够，得有东西真的把它挂上去。

    直接驱动已注册的处理器，不经过 TestClient——TestClient 会跑 lifespan，
    那需要 PostgreSQL 和 Redis，本机没有。
    """
    import asyncio
    import json

    from fastapi.exceptions import RequestValidationError

    from app.main import app

    handler = app.exception_handlers[RequestValidationError]
    exc = RequestValidationError(
        [
            {
                "type": "string_too_short",
                "loc": ["body", "password"],
                "msg": "String should have at least 8 characters",
                "ctx": {"min_length": 8},
            }
        ]
    )

    response = asyncio.run(handler(None, exc))
    payload = json.loads(response.body)

    assert response.status_code == 422
    assert payload["detail"] == "密码至少 8 个字符"
