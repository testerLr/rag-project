"""结构化日志（loguru 实现）。

按设计文档第 8 节：摄取链路的每一步各打一条，带 document_id / kb_id / 耗时 / 产出规模。
两条硬性要求写在这里，而不是散落在调用方：

1. **日志失败绝不能影响主流程。** `log_event` 内部吞掉一切异常。
2. **内容里可能含敏感数据。** `LOG_INCLUDE_CONTENT=false` 时不写正文。

底层从 0.7.x 切换到 loguru，**外部 API（`log_event` / `step_timer` / `configure_logging`）
完全保留**——27 个调用点零改动。`_emit` 是新增的内部 shim，给测试用
`patch("app.logging_setup._emit")` 拦截，避免直接 patch loguru 全局对象。
"""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from loguru import logger as _loguru

from app.config import settings

# 这些字段装的是正文类内容，LOG_INCLUDE_CONTENT=false 时整条剔除。
# error 不在其中：它是给用户看的中文原因，也是排查的抓手，本身不含文档正文。
# retrieved_chunks / reranked_chunks 是 event=chat 新加的字段，每个元素带 content
# ——一条命令整条剔除，比逐个 chunk content 字段控制更安全。
_CONTENT_FIELDS = frozenset(
    {
        "content",
        "question",
        "answer",
        "hits",
        "retrieved_chunks",
        "reranked_chunks",
    }
)

_configured = False
# 跟踪 configure_logging() 加的 stdout sink id，幂等性测试断言它不变。
_stdout_handler_id: int | None = None


def configure_logging() -> None:
    """装配 loguru 的 stdout JSON sink。幂等——同一进程里只挂一个 stdout sink。

    不用 `_configured` flag 提前 return：那样首次 `_stdout_handler_id` 之后
    测试再调用就会看到 None。我们用 `_stdout_handler_id` 自己当锁——已经有 sink
    在跑就直接 return，每次都重新 `remove` + `add` 也可以（id 唯一），但那样
    会让"我先调一次 configure_logging，挂 capture sink，再调一次"的测试模式
    走不通。保留 sink、按需 remove + add 是兼容 pytest 的形态。
    """
    global _stdout_handler_id

    # loguru 默认往 stderr 打彩色文本（id=0），与我们的 JSON stdout sink 会重复。
    try:
        _loguru.remove(0)
    except ValueError:
        pass

    if _stdout_handler_id is not None:
        return

    _stdout_handler_id = _loguru.add(
        sys.stdout,
        serialize=True,
        level=settings.log_level.upper(),
    )


def _emit(level: int, event: str, fields: dict[str, Any]) -> None:
    """log_event 的真正落点。tests 用 `patch("app.logging_setup._emit")` 拦截。

    单独抽出来便于测试：loguru 的 logger 是全局对象，直接 patch 它的方法既脆又会把
    所有 caller 的影响混在一起；走 _emit 这一层 shim 让断言只看我们关心的字段。

    level 数值约定：与 stdlib logging 对齐——INFO=20, WARNING=30, ERROR=40,
    CRITICAL=50——这样 caller 里 `logging.ERROR` 等常量无需改动。
    """
    try:
        if fields:
            _loguru.bind(**fields).log(level, event)
        else:
            _loguru.log(level, event)
    except Exception:  # noqa: BLE001  刻意的：日志失败必须静默
        pass


def log_event(event: str, *, level: int = 20, **fields: Any) -> None:
    """打一条结构化事件。

    用法：`log_event("parse", document_id=str(doc.id), blocks=len(blocks))`

    **任何异常都被吞掉**——这是刻意的（设计文档 8 节）。
    """
    try:
        payload = dict(fields)
        if not settings.log_include_content:
            payload = {k: v for k, v in payload.items() if k not in _CONTENT_FIELDS}
        _emit(level, event, payload)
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
        log_event(event, level=40, duration_ms=_duration(), **payload)
        raise
    else:
        log_event(event, duration_ms=_duration(), **{**fields, **metrics})