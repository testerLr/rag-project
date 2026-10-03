"""loguru 实现下 log_event / step_timer / configure_logging 的行为约定。

pytest 的 caplog 只捕 stdlib，loguru 走自己的 sink——所以这里用一个本地
`captured` fixture 挂 capture sink 来代替。所有断言针对 `_emit(level, event, fields)`
的入参，与底层是否换库无关。
"""

import logging

import pytest
from loguru import logger as _loguru

from app import logging_setup as _logging_setup
from app.config import settings
from app.logging_setup import (
    _CONTENT_FIELDS,
    configure_logging,
    log_event,
    step_timer,
)


@pytest.fixture
def captured():
    """Capture loguru records emitted during the test.

    不传 `format`，sink 才会拿到 `Message` namedtuple（带 `.record`）。
    一旦传 `format`，loguru 把格式化字符串塞给 sink，结构就丢了。
    """
    records: list[dict] = []

    def sink(message):
        rec = message.record
        records.append(
            {
                "event": rec["message"],
                "level_no": rec["level"].no,
                "level_name": rec["level"].name,
                "extra": dict(rec["extra"]),
            }
        )

    handler_id = _loguru.add(sink, level=0)
    try:
        yield records
    finally:
        _loguru.remove(handler_id)


def test_log_event_attaches_fields(captured):
    log_event("split", document_id="d1", chunks=7)
    record = captured[-1]
    assert record["event"] == "split"
    # loguru 的 Level.name 是 "Level 20" 之类，不是 stdlib 的 "INFO"——按数字断
    assert record["level_no"] == logging.INFO
    assert record["extra"] == {"document_id": "d1", "chunks": 7}


def test_log_event_drops_content_when_disabled(monkeypatch, captured):
    # LOG_INCLUDE_CONTENT=false 时整组内容类字段被剔除——包括 Question/Answer/hits/chunks
    # 新加的 retrieved_chunks / reranked_chunks 也在白名单里，所以这条断言同时守两条
    monkeypatch.setattr(settings, "log_include_content", False)
    log_event(
        "index",
        document_id="d1",
        content="这段正文不该被写进日志",
        question="用户的原问题",
        answer="最终答案",
        hits=[{"chunk_id": "c1"}],
        retrieved_chunks=[{"content": "甲"}],
        reranked_chunks=[{"content": "乙"}],
    )
    assert captured[-1]["extra"] == {"document_id": "d1"}


def test_log_event_never_raises(monkeypatch):
    """日志失败绝不能把一次正常的摄取搞挂（设计文档 8 节）。"""
    from unittest.mock import patch

    # _emit 内部任何异常都必须被吞掉
    with patch("app.logging_setup._emit", side_effect=RuntimeError("boom")):
        log_event("index", document_id="d1")  # 不应抛


def test_log_event_error_level(captured):
    # caller 还在传 logging.ERROR=40；loguru 的 ERROR.no 也是 40。直接对数字
    log_event("boom", level=logging.ERROR, document_id="d1")
    record = captured[-1]
    assert record["level_no"] == 40
    assert record["event"] == "boom"
    assert record["extra"] == {"document_id": "d1"}


def test_step_timer_reports_duration_and_metrics(captured):
    with step_timer("parse", document_id="d1") as metrics:
        metrics["blocks"] = 4
    extra = captured[-1]["extra"]
    assert extra["blocks"] == 4
    assert extra["document_id"] == "d1"
    assert extra["duration_ms"] >= 0


def test_step_timer_logs_error_and_reraises(captured):
    with pytest.raises(ValueError):
        with step_timer("parse", document_id="d1"):
            raise ValueError("坏文件")
    record = captured[-1]
    assert record["level_no"] == 40
    assert record["extra"]["error"] == "坏文件"


def test_configure_logging_is_idempotent():
    """configure_logging 必须幂等：重复调用不会让 stdout sink 翻倍。

    通过模块暴露的 `_stdout_handler_id` 跟踪 sink，不依赖 loguru 私有 API。
    访问时必须走 `app.logging_setup._stdout_handler_id`——
    `from ... import _stdout_handler_id` 在 import 时复制了值，后续模块内赋值
    不会反映到本地绑定。
    """
    # 第一次 configure_logging：产生 sink id
    configure_logging()
    assert _logging_setup._stdout_handler_id is not None
    first_id = _logging_setup._stdout_handler_id

    for _ in range(10):
        configure_logging()

    # 第二次起都不该改 sink id——即没加新 sink
    assert _logging_setup._stdout_handler_id == first_id


def test_content_fields_contains_expected_keys():
    """event=chat 新加的 retrieved_chunks / reranked_chunks 必须在 _CONTENT_FIELDS 里。

    这是脱敏契约：漏掉一个新字段会导致 chunk 正文在 LOG_INCLUDE_CONTENT=false
    时仍被写出。靠这条测试守。
    """
    assert "retrieved_chunks" in _CONTENT_FIELDS
    assert "reranked_chunks" in _CONTENT_FIELDS
    assert "question" in _CONTENT_FIELDS
    assert "answer" in _CONTENT_FIELDS