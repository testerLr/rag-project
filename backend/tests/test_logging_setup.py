import json
import logging

import pytest

from app.config import settings
from app.logging_setup import JsonFormatter, configure_logging, log_event, step_timer


def _make_record(**fields) -> logging.LogRecord:
    record = logging.LogRecord(
        name="rag", level=logging.INFO, pathname=__file__, lineno=1,
        msg="parse", args=(), exc_info=None,
    )
    record.fields = fields
    return record


def test_json_formatter_emits_parseable_json():
    line = JsonFormatter().format(_make_record(document_id="d1", blocks=3))
    payload = json.loads(line)
    assert payload["event"] == "parse"
    assert payload["level"] == "INFO"
    assert payload["document_id"] == "d1"
    assert payload["blocks"] == 3


def test_json_formatter_survives_unserializable_value():
    # 日志里混进 UUID / datetime 是常态，不能因此整条日志消失
    import uuid

    line = JsonFormatter().format(_make_record(document_id=uuid.uuid4()))
    assert json.loads(line)["document_id"] is not None


def test_log_event_attaches_fields(caplog):
    with caplog.at_level(logging.INFO, logger="rag"):
        log_event("split", document_id="d1", chunks=7)
    record = caplog.records[-1]
    assert record.getMessage() == "split"
    assert record.fields == {"document_id": "d1", "chunks": 7}


def test_log_event_drops_content_when_disabled(monkeypatch, caplog):
    monkeypatch.setattr(settings, "log_include_content", False)
    with caplog.at_level(logging.INFO, logger="rag"):
        log_event("index", document_id="d1", content="这段正文不该被写进日志")
    assert caplog.records[-1].fields == {"document_id": "d1"}


def test_log_event_never_raises(monkeypatch):
    class Boom:
        def __str__(self) -> str:
            raise RuntimeError("序列化失败")

    # json.dumps 会调用 default=str -> Boom.__str__ -> 抛异常。
    # log_event 必须吞掉它：日志失败绝不能把一次正常的摄取搞挂。
    log_event("index", document_id="d1", weird=Boom())


def test_step_timer_reports_duration_and_metrics(caplog):
    with caplog.at_level(logging.INFO, logger="rag"):
        with step_timer("parse", document_id="d1") as metrics:
            metrics["blocks"] = 4
    fields = caplog.records[-1].fields
    assert fields["blocks"] == 4
    assert fields["document_id"] == "d1"
    assert fields["duration_ms"] >= 0


def test_step_timer_logs_error_and_reraises(caplog):
    with caplog.at_level(logging.ERROR, logger="rag"):
        with pytest.raises(ValueError):
            with step_timer("parse", document_id="d1"):
                raise ValueError("坏文件")
    record = caplog.records[-1]
    assert record.levelno == logging.ERROR
    assert record.fields["error"] == "坏文件"


def test_configure_logging_is_idempotent():
    """configure_logging 必须幂等：重复调用不会让 root 上的 handler 翻倍。

    本测试不依赖模块的 `_configured` 内部 flag——那个状态会被 pytest 的
    caplog fixture 在某些路径上重置，断言它容易脆。重点观察外部可观测的
    副作用：root logger 的 handler 数量。
    """
    import logging

    saved = logging.getLogger().handlers.copy()

    try:
        # 第一次 configure_logging 在本进程内可能 +0（之前的测试已配置）
        # 也可能 +1（被重置过）。从这之后起，**后续 N 次**调用不应该让
        # handler 数再变化——这是幂等真正该保住的属性
        configure_logging()
        after_first = len(logging.getLogger().handlers)

        for _ in range(10):
            configure_logging()

        assert len(logging.getLogger().handlers) == after_first, (
            "configure_logging 重复调用让 handler 翻倍，不是幂等的"
        )
    finally:
        for handler in logging.getLogger().handlers:
            if handler not in saved:
                logging.getLogger().removeHandler(handler)
