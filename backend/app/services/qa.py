"""问答编排：检索 → 拼 prompt → 流式生成 → 事件流。

产出的是一串 `QaEvent`，由路由层（app/routers/chat.py）翻译成 SSE。
把编排和传输分开，是为了让这里能在没有 HTTP 的情况下单测。

事件顺序（设计文档 7.3）：

    sources  → 检索完成后、生成开始前。先把引用推给前端，
               引用卡片才能和文字几乎同时出现，用户不用等生成完才看到依据
    token    → 正文增量（已剥离 <think>）
    done     → request_id、分段耗时、用量、剥离后的完整答案
    error    → 任意阶段出错，附带中文人话

**无命中时不调 LLM**：发 sources(空) + 一句固定话术 + done，走同一套事件。
既省钱，也杜绝模型在没有依据时编造答案。
"""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from app.logging_setup import log_event
from app.services.chat import ChatClient, ChatError, build_chat_client
from app.services.prompt import build_messages
from app.services.rerank import Reranker, RerankError
from app.services.retrieval import NO_HIT_MESSAGE, RetrievedChunk, retrieve
from app.services.think_filter import ThinkStripper
from app.services.vector_store import VectorStore


@dataclass(frozen=True)
class QaDeps:
    vectors: VectorStore
    reranker: Reranker
    chat: ChatClient


@dataclass(frozen=True)
class QaEvent:
    type: str
    data: dict = field(default_factory=dict)


def _source_payload(chunks: list[RetrievedChunk]) -> list[dict]:
    """sources 事件的载荷。编号从 1 开始，与 answer 正文里的 [1] [2] 对应。"""
    return [
        {
            "index": index,
            "chunk_id": chunk.chunk_id,
            "document_id": chunk.document_id,
            "document_name": chunk.document_name,
            "page_no": chunk.page_no,
            "heading_path": chunk.heading_path,
            "content": chunk.content,
            "similarity": round(chunk.similarity, 4),
            "rerank_score": None if chunk.rerank_score is None else round(chunk.rerank_score, 4),
        }
        for index, chunk in enumerate(chunks, start=1)
    ]


async def answer_stream(
    *,
    kb_id: uuid.UUID,
    question: str,
    user_id: uuid.UUID,
    deps: QaDeps,
) -> AsyncIterator[QaEvent]:
    request_id = str(uuid.uuid4())
    log_fields = {
        "request_id": request_id,
        "user_id": str(user_id),
        "kb_id": str(kb_id),
    }

    # ---- 检索 ----
    started = time.perf_counter()
    result = await retrieve(kb_id=kb_id, question=question, vectors=deps.vectors, reranker=deps.reranker)
    retrieve_ms = round((time.perf_counter() - started) * 1000, 1)

    yield QaEvent("sources", {"sources": _source_payload(result.chunks), "degraded": result.rerank_degraded})

    # ---- 无命中：不调 LLM ----
    if not result.chunks:
        log_event(
            "chat",
            **log_fields,
            question=question,
            answer=NO_HIT_MESSAGE,
            hits=[],
            hit_count=0,
            top_score=None,
            retrieve_ms=retrieve_ms,
            rerank_ms=result.rerank_ms,
            generate_ms=0.0,
            rerank_degraded=result.rerank_degraded,
            rerank_tokens=result.rerank_tokens,
        )
        yield QaEvent("token", {"text": NO_HIT_MESSAGE})
        yield QaEvent(
            "done",
            {
                "request_id": request_id,
                "answer": NO_HIT_MESSAGE,
                "hit_count": 0,
                "retrieve_ms": retrieve_ms,
                "generate_ms": 0.0,
                "rerank_degraded": result.rerank_degraded,
            },
        )
        return

    # ---- 生成 ----
    messages = build_messages(question, result.chunks)
    stripper = ThinkStripper()
    pieces: list[str] = []
    started = time.perf_counter()

    try:
        async for delta in deps.chat.stream(messages):
            visible = stripper.feed(delta)
            if visible:
                pieces.append(visible)
                yield QaEvent("token", {"text": visible})
    except ChatError as exc:
        log_event("chat_failed", level=logging.ERROR, **log_fields, error=str(exc))
        yield QaEvent("error", {"detail": str(exc), "request_id": request_id})
        return

    tail = stripper.flush()
    if tail:
        pieces.append(tail)
        yield QaEvent("token", {"text": tail})

    generate_ms = round((time.perf_counter() - started) * 1000, 1)
    answer = "".join(pieces)

    hits = [
        {
            "chunk_id": chunk.chunk_id,
            "document_id": chunk.document_id,
            "page_no": chunk.page_no,
            "similarity": round(chunk.similarity, 4),
            "rerank_score": None if chunk.rerank_score is None else round(chunk.rerank_score, 4),
        }
        for chunk in result.chunks
    ]
    top_score = next((h["rerank_score"] for h in hits if h["rerank_score"] is not None), None)
    usage = deps.chat.last_usage or {}

    # 检索命中明细是这条日志存在的主要理由：答案不对时先看它，
    # 就能区分「检索没召回」还是「模型没答好」
    log_event(
        "chat",
        **log_fields,
        question=question,
        answer=answer,
        hits=hits,
        hit_count=len(hits),
        top_score=top_score,
        retrieve_ms=retrieve_ms,
        rerank_ms=result.rerank_ms,
        generate_ms=generate_ms,
        rerank_degraded=result.rerank_degraded,
        rerank_tokens=result.rerank_tokens,
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        model=deps.chat.model,
    )

    yield QaEvent(
        "done",
        {
            "request_id": request_id,
            "answer": answer,
            "hit_count": len(hits),
            "top_score": top_score,
            "retrieve_ms": retrieve_ms,
            "generate_ms": generate_ms,
            "rerank_degraded": result.rerank_degraded,
            # token 用量随 done 一并发给前端（设计文档 7.3）
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "rerank_tokens": result.rerank_tokens,
        },
    )


def build_qa_deps(vectors: VectorStore, reranker: Reranker) -> QaDeps:
    return QaDeps(vectors=vectors, reranker=reranker, chat=build_chat_client())
