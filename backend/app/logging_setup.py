"""结构化日志。

按设计文档第 8 节：摄取链路的每一步各打一条，带 document_id / kb_id / 耗时 / 产出规模。
两条硬性要求写在这里，而不是散落在调用方：

1. **日志失败绝不能影响主流程。** `log_event` 内部吞掉一切异常。
2. **内容里可能含敏感数据。** `LOG_INCLUDE_CONTENT=false` 时不写正文。
"""

import json
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from app.config import settings

# 这些字段装的是正文类内容，LOG_INCLUDE_CONTENT=false 时整条剔除。
# error 不在其中：它是给用户看的中文原因，也是排查的抓手，本身不含文档正文。
_CONTENT_FIELDS = frozenset({"content", "question", "answer", "hits"})

_configured = False


class JsonFormatter(logging.Formatter):
    """一条日志一行 JSON，便于日后直接喂给日志收集器。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload.update(fields)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        # default=str 是为了 UUID / datetime / Path 这类值不会让整条日志丢掉
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging() -> None:
    """装配根 logger。幂等，重复调用不会叠加 handler。

    刻意**不**清空已有 handler：uvicorn 和 pytest 都往根上挂 handler，
    清掉它们会让 `--reload` 的访问日志和 caplog 一起消失。
    """
    global _configured
    if _configured:
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())
    _configured = True


def log_event(event: str, *, level: int = logging.INFO, **fields: Any) -> None:
    """打一条结构化事件。

    用法：`log_event("parse", document_id=str(doc.id), blocks=len(blocks))`

    **任何异常都被吞掉**——这是刻意的（设计文档 8 节）。
    """
    try:
        payload = dict(fields)
        if not settings.log_include_content:
            payload = {k: v for k, v in payload.items() if k not in _CONTENT_FIELDS}
        logging.getLogger("rag").log(level, event, extra={"fields": payload})
    except Exception:  # noqa: BLE001  刻意的：日志失败必须静默
        pass


@contextmanager
def step_timer(event: str, **fields: Any) -> Iterator[dict[str, Any]]:
    """给流水线的一步计时。

    用法：

        with step_timer("parse", document_id=str(doc.id)) as m:
            blocks = parse(data)
            m["blocks"] = len(blocks)      # 产出规模，退出时一并打出

    成功打 INFO 带 `duration_ms`；抛异常时打 ERROR 带 `error` 并**原样重抛**，
    不改变控制流——调用方仍然负责把文档标记为 failed。
    """
    started = time.perf_counter()

    def _duration() -> float:
        return round((time.perf_counter() - started) * 1000, 1)

    metrics: dict[str, Any] = {}
    try:
        yield metrics
    except Exception as exc:
        # 两个 ** 一起展开时，同名键会抛 TypeError。先合并成一个 dict 避免。
        payload = {**fields, **metrics, "error": str(exc)}
        log_event(event, level=logging.ERROR, duration_ms=_duration(), **payload)
        raise
    else:
        log_event(event, duration_ms=_duration(), **{**fields, **metrics})
