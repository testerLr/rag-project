import uuid

import pytest
from langchain_core.documents import Document as LCDocument
from loguru import logger as _loguru

from app.config import settings
from app.services.chat import ChatError
from app.services.qa import QaDeps, answer_stream
from app.services.rerank import RerankHit
from app.services.retrieval import NO_HIT_MESSAGE


class _FakeVectors:
    def __init__(self, hits) -> None:
        self._hits = hits
        self.queries: list[str] = []

    async def search(self, kb_id, query, *, k, min_score=None):
        self.queries.append(query)
        return self._hits


class _FakeReranker:
    def __init__(self, hits=None) -> None:
        self._hits = hits

    async def rerank(self, query, documents):
        return self._hits if self._hits is not None else [
            RerankHit(index=i, score=0.9 - i * 0.1) for i in range(len(documents))
        ]


class _FakeChat:
    def __init__(self, pieces=None, *, fail: Exception | None = None) -> None:
        self._pieces = pieces or ["答", "案"]
        self._fail = fail
        self.calls: list[list[dict]] = []
        self.last_usage = None

    @property
    def model(self) -> str:
        return "stub-chat-model"

    async def stream(self, messages, *, temperature=None):
        self.calls.append(messages)
        if self._fail is not None:
            raise self._fail
        for piece in self._pieces:
            yield piece


def _doc(text: str, *, chunk_id: str = "c1", page_no: int = 3) -> LCDocument:
    return LCDocument(
        page_content=text,
        metadata={
            "chunk_id": chunk_id,
            "document_id": str(uuid.uuid4()),
            "document_name": "手册.pdf",
            "page_no": page_no,
            "heading_path": "手册 / 配置",
        },
    )


def _deps(hits=None, *, chat=None, reranker=None) -> QaDeps:
    return QaDeps(
        vectors=_FakeVectors(hits if hits is not None else [(_doc("命中内容"), 0.1)]),
        reranker=reranker or _FakeReranker(),
        chat=chat or _FakeChat(),
    )


async def _events(deps, question="怎么做"):
    return [
        event
        async for event in answer_stream(
            kb_id=uuid.uuid4(), question=question, user_id=uuid.uuid4(), deps=deps
        )
    ]


async def test_emits_sources_before_any_token():
    events = await _events(_deps())
    types = [event.type for event in events]

    # 先把引用推给前端，引用卡片才能和文字几乎同时出现
    assert types[0] == "sources"
    assert "token" in types
    assert types[-1] == "done"


async def test_sources_carry_the_citation_fields():
    events = await _events(_deps())
    source = events[0].data["sources"][0]

    assert source["document_name"] == "手册.pdf"
    assert source["page_no"] == 3
    assert source["heading_path"] == "手册 / 配置"
    assert "命中内容" in source["content"]
    assert source["index"] == 1


async def test_tokens_carry_text_deltas():
    deps = _deps(chat=_FakeChat(["甲", "乙"]))
    tokens = [e.data["text"] for e in await _events(deps) if e.type == "token"]
    assert tokens == ["甲", "乙"]


async def test_done_carries_timing_and_usage():
    deps = _deps(chat=_FakeChat(["甲"]))
    done = [e for e in await _events(deps) if e.type == "done"][-1]

    assert "request_id" in done.data
    assert done.data["retrieve_ms"] >= 0
    assert done.data["generate_ms"] >= 0
    assert "hit_count" in done.data
    # 设计文档 7.3：done 要带 token 用量，不只是耗时
    assert "prompt_tokens" in done.data
    assert "completion_tokens" in done.data
    assert "rerank_tokens" in done.data


async def test_no_candidates_skips_rerank_and_llm():
    chat = _FakeChat()
    reranker = _FakeReranker()
    deps = _deps(hits=[], chat=chat, reranker=reranker)

    events = await _events(deps)
    types = [e.type for e in events]

    # 无命中时不能调 LLM——既省钱，也杜绝模型凭空编造
    assert chat.calls == []
    assert types[0] == "sources"
    assert events[0].data["sources"] == []
    assert [e.data["text"] for e in events if e.type == "token"] == [NO_HIT_MESSAGE]
    assert types[-1] == "done"


async def test_think_block_is_stripped_from_the_forwarded_tokens():
    chat = _FakeChat(["<thi", "nk>内心独白</thi", "nk>答案"])
    tokens = [e.data["text"] for e in await _events(_deps(chat=chat)) if e.type == "token"]

    joined = "".join(tokens)
    assert joined == "答案"
    assert "内心独白" not in joined


async def test_done_answer_is_the_stripped_version():
    chat = _FakeChat(["<think>独白</think>答案"])
    done = [e for e in await _events(_deps(chat=chat)) if e.type == "done"][-1]
    assert done.data["answer"] == "答案"


async def test_llm_failure_emits_an_error_event_and_stops():
    deps = _deps(chat=_FakeChat(fail=ChatError("对话模型调用失败")))
    events = await _events(deps)

    assert events[0].type == "sources", "检索成功时引用仍应先推给前端"
    assert events[-1].type == "error"
    assert "对话模型" in events[-1].data["detail"]


async def test_retrieval_uses_the_raw_question():
    deps = _deps()
    await _events(deps, question="部署手册里怎么写配置")
    # 一期不做 query rewriting，检索直接拿用户原话——顺带钉住这个决定
    assert deps.vectors.queries == ["部署手册里怎么写配置"]


async def test_degraded_rerank_is_reported_in_done():
    class _FailingReranker:
        async def rerank(self, query, documents):
            from app.services.rerank import RerankError

            raise RerankError("重排服务调用失败")

    deps = _deps(reranker=_FailingReranker())
    done = [e for e in await _events(deps) if e.type == "done"][-1]
    assert done.data["rerank_degraded"] is True


# ---- event=chat 日志载荷 ----
# 设计文档 8 节 + CLAUDE.md 88 行：检索命中明细是排查问答质量问题的唯一抓手。
# Question/answer/retrieved_chunks/reranked_chunks 是新增字段——靠下面的测试守。

@pytest.fixture
def captured():
    """Capture loguru records emitted during the test."""
    records: list[dict] = []

    def sink(message):
        rec = message.record
        records.append(
            {
                "event": rec["message"],
                "extra": dict(rec["extra"]),
            }
        )

    handler_id = _loguru.add(sink, level=0)
    try:
        yield records
    finally:
        _loguru.remove(handler_id)


async def test_chat_log_includes_question_answer_and_chunk_content(captured):
    """成功路径的 event=chat 日志要带齐：question、answer、retrieved_chunks（含 content）、
    reranked_chunks（含 content + rerank_score）、hits 元数据。"""
    deps = _deps()
    await _events(deps, question="怎么做")

    chat = next(r for r in captured if r["event"] == "chat")
    extra = chat["extra"]

    assert extra["question"] == "怎么做"
    assert "答案" in extra["answer"]
    # retrieved_chunks：重排前的候选，带 content
    assert len(extra["retrieved_chunks"]) >= 1
    first = extra["retrieved_chunks"][0]
    assert first["content"] == "命中内容"
    assert first["similarity"] == pytest.approx(0.9)
    assert first["document_name"] == "手册.pdf"
    assert first["page_no"] == 3
    # reranked_chunks：重排后送进 prompt 的，带 rerank_score
    assert len(extra["reranked_chunks"]) == len(extra["hits"])
    assert extra["reranked_chunks"][0]["rerank_score"] is not None
    # 老的 hits 元数据仍保留（CLAUDE.md 88 行要求）
    assert "hits" in extra
    assert "hit_count" in extra
    assert "retrieve_ms" in extra
    assert "rerank_ms" in extra


async def test_chat_log_strips_content_when_disabled(captured, monkeypatch):
    """LOG_INCLUDE_CONTENT=false 时整组内容类字段被剔除——这条守住脱敏契约。"""
    monkeypatch.setattr(settings, "log_include_content", False)
    await _events(_deps(), question="怎么做")

    chat = next(r for r in captured if r["event"] == "chat")
    extra = chat["extra"]

    assert "question" not in extra
    assert "answer" not in extra
    assert "hits" not in extra
    assert "retrieved_chunks" not in extra
    assert "reranked_chunks" not in extra
    # 元数据保留（脱敏的目标是正文，不是知识库）。
    # hit_count 仍可用来判断"召回了多少"——这里是因为 hits 在 _CONTENT_FIELDS 里
    # 也被剔除（hits 数组里没有 content，但属于内容伞下，避免日后扩展时漏掉）。
    # 若日后要区分"hits 元数据 vs hits 正文"，再单独拿出去。
    assert extra["hit_count"] >= 1


async def test_no_hit_chat_log_has_empty_chunk_lists(captured):
    """无命中分支的 event=chat：question/answer 仍在，正文列表为空。"""
    deps = _deps(hits=[])
    await _events(deps, question="怎么做")

    chat = next(r for r in captured if r["event"] == "chat")
    extra = chat["extra"]

    assert extra["question"] == "怎么做"
    assert extra["answer"] == NO_HIT_MESSAGE
    assert extra["retrieved_chunks"] == []
    assert extra["reranked_chunks"] == []
    assert extra["hits"] == []
    assert extra["hit_count"] == 0
