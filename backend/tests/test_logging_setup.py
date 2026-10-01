import json
import logging

import pytest

from app.config import settings
from app.logging_setup import JsonFormatter, log_event, step_timer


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
