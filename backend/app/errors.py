"""把 pydantic 的校验错误翻译成中文人话。

FastAPI 原生返回的 `detail` 是英文（"String should have at least 8 characters"），
前端 `extractDetail` 会取 `detail[0].msg` 原样展示——非技术人员看到的就是这个。
项目规则是「detail 必须是中文人话」，所以在这里统一收口。

**这个函数在异常处理器里跑**：它自己抛异常会把 422 变成 500，比原来的问题更糟。
所以它对任何输入都必须返回一个非空字符串，绝不抛。
"""

from typing import Any

# 能定位到的字段 → 中文名。没登记的字段原样用 loc 里那一段，
# 至少能让用户知道是哪个字段，而不是渲染出 None
_FIELD_LABELS: dict[str, str] = {
    "username": "用户名",
    "password": "密码",
    "name": "名称",
    "description": "描述",
    "url": "网址",
    "question": "问题",
    "kb_id": "知识库",
    "document_id": "文档",
    "user_id": "用户",
    "role": "角色",
    "is_active": "启用状态",
    "file": "文件",
}

# loc 的前几段是「这个字段在请求的哪一块」，对用户没有意义
_LOCATION_PREFIXES = frozenset({"body", "query", "path", "header", "cookie"})

_GENERIC = "请求参数有误，请检查后重试"


def _field_label(loc: Any) -> str | None:
    """从 loc 里取最后一段**字符串**。

    loc 形如 ["body", "items", 0, "name"]：下标记号（int）对用户没有意义，跳过。
    """
    if not isinstance(loc, (list, tuple)):
        return None
    for part in reversed(loc):
        if isinstance(part, str) and part not in _LOCATION_PREFIXES:
            return _FIELD_LABELS.get(part, part)
    return None


def humanize_validation_errors(errors: Any) -> str:
    """第一条错误 → 一句中文。

    只报第一条：一次全列出来在界面上是一堵墙，而用户一次也只改得动一个字段。
    """
    if not isinstance(errors, list) or not errors:
        return _GENERIC

    first = errors[0] if isinstance(errors[0], dict) else {}
    error_type = first.get("type")
    label = _field_label(first.get("loc"))
    ctx = first.get("ctx") if isinstance(first.get("ctx"), dict) else {}

    if error_type == "missing":
        return f"缺少必填字段：{label}" if label else "缺少必填字段"

    if error_type == "string_too_short":
        limit = ctx.get("min_length")
        if label and isinstance(limit, int):
            return f"{label}至少 {limit} 个字符"
        return f"{label}太短" if label else "填写的内容太短"

    if error_type == "string_too_long":
        limit = ctx.get("max_length")
        if label and isinstance(limit, int):
            return f"{label}最多 {limit} 个字符"
        return f"{label}太长" if label else "填写的内容太长"

    return _GENERIC
