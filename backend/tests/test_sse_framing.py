"""SSE 帧的序列化契约。

这一条是**不需要数据库**的：`tests/test_chat_api.py` 覆盖了端点的接线，
但它要起 Postgres，本机跑不了。帧的字节形状是前端 `utils/sse.ts` 直接依赖的
协议，不能只靠那条跑不到的测试守着——M3 的最终复查专门点了这个缺口。
"""

import json

from app.main import app
from app.routers.chat import _sse


def test_frame_has_event_line_data_line_and_a_blank_line():
    assert _sse("token", {"text": "甲"}) == 'event: token\ndata: {"text": "甲"}\n\n'


def test_chinese_is_not_escaped():
    # ensure_ascii=False：链路上都是 UTF-8，转义只会让抓包排查时读不懂
    frame = _sse("token", {"text": "你好，世界"})
    assert "你好，世界" in frame
    assert "\\u" not in frame


def test_data_containing_newlines_stays_one_frame():
    # 正文里带换行时不能把帧劈成两半——前端按空行切帧，劈开就直接丢事件
    frame = _sse("token", {"text": "第一行\n第二行"})
    assert frame.count("\n\n") == 1
    assert frame.endswith("\n\n")

    body = frame.split("\n\n")[0]
    data_line = next(line for line in body.splitlines() if line.startswith("data: "))
    assert json.loads(data_line[len("data: ") :]) == {"text": "第一行\n第二行"}


def test_chat_route_is_mounted_under_api():
    # FastAPI 0.142 把 include_router 包成惰性的 _IncludedRouter，
    # app.routes 上的元素没有 .path——必须看 openapi（见 CLAUDE.md 的坑）
    assert "/api/chat" in app.openapi()["paths"]
