import logging
import uuid

import pytest
from langchain_core.documents import Document as LCDocument

from app.services.rerank import RerankError, RerankHit
from app.services.retrieval import NO_HIT_MESSAGE, retrieve


class _FakeVectors:
    """替掉 VectorStore。返回 (文档, 余弦距离)，与 M2 search 的契约一致。"""

    def __init__(self, hits: list[tuple[LCDocument, float]], *, explode: bool = False) -> None:
        self._hits = hits
        self._explode = explode
        self.calls: list[tuple[uuid.UUID, str, int]] = []

    async def search(self, kb_id, query, *, k, min_score=None):
        self.calls.append((kb_id, query, k))
        if self._explode:
            raise RuntimeError("collection 挂了")
        return self._hits


class _FakeReranker:
    def __init__(self, hits: list[RerankHit] | None = None, *, fail: Exception | None = None) -> None:
        self._hits = hits
        self._fail = fail
        self.calls: list[tuple[str, list[str]]] = []

    async def rerank(self, query: str, documents: list[str]) -> list[RerankHit]:
        self.calls.append((query, list(documents)))
        if self._fail is not None:
            raise self._fail
        return self._hits if self._hits is not None else [
            RerankHit(index=i, score=1.0 - i * 0.1) for i in range(len(documents))
        ]


def _doc(text: str, *, chunk_id: str = "c1", page_no: int = 1, heading: str = "手册") -> LCDocument:
    return LCDocument(
        page_content=text,
        metadata={
            "chunk_id": chunk_id,
            "document_id": str(uuid.uuid4()),
            "document_name": "手册.pdf",
            "page_no": page_no,
            "heading_path": heading,
        },
    )


async def test_returns_chunks_converted_from_distance_to_similarity():
    # 距离 0.1 → 相似度 0.9，必须高于 min_score=0.35 而被保留
    vectors = _FakeVectors([(_doc("命中内容"), 0.1)])
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_FakeReranker()
    )

    assert len(result.chunks) == 1
    assert result.chunks[0].similarity == pytest.approx(0.9)


async def test_filters_out_low_similarity_candidates_before_reranking():
    # 距离 0.8 → 相似度 0.2，低于默认阈值 0.35，应被丢掉且不进重排
    vectors = _FakeVectors([(_doc("无关内容"), 0.8)])
    reranker = _FakeReranker()
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker
    )

    assert result.chunks == []
    assert result.candidate_count == 0
    assert reranker.calls == [], "候选集为空时不该调重排"


async def test_requests_top_k_candidates_from_the_vector_store():
    vectors = _FakeVectors([])
    await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_FakeReranker(), top_k=7
    )
    assert vectors.calls[0][2] == 7


async def test_rerank_index_maps_back_to_the_candidate_not_the_rank():
    # 重排说「第 1 篇最相关」——必须是 candidates[1]，不是 candidates[0]
    candidates = [_doc("第一篇", chunk_id="a"), _doc("第二篇", chunk_id="b")]
    vectors = _FakeVectors([(candidates[0], 0.1), (candidates[1], 0.2)])
    reranker = _FakeReranker([RerankHit(index=1, score=0.99), RerankHit(index=0, score=0.5)])

    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker
    )

    assert result.chunks[0].chunk_id == "b"
    assert result.chunks[0].rerank_score == 0.99


async def test_carries_citation_fields_through():
    vectors = _FakeVectors([(_doc("内容", chunk_id="c9", page_no=12, heading="部署 / 3.2"), 0.1)])
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_FakeReranker()
    )

    chunk = result.chunks[0]
    assert chunk.chunk_id == "c9"
    assert chunk.page_no == 12
    assert chunk.heading_path == "部署 / 3.2"
    assert chunk.document_name == "手册.pdf"


async def test_drops_chunks_below_the_rerank_threshold():
    vectors = _FakeVectors([(_doc("甲", chunk_id="a"), 0.1), (_doc("乙", chunk_id="b"), 0.15)])
    reranker = _FakeReranker(
        [RerankHit(index=0, score=0.9), RerankHit(index=1, score=0.001)]
    )
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker
    )

    assert [chunk.chunk_id for chunk in result.chunks] == ["a"]


async def test_degrades_to_vector_order_when_rerank_fails():
    vectors = _FakeVectors([(_doc("甲", chunk_id="a"), 0.1), (_doc("乙", chunk_id="b"), 0.2)])
    reranker = _FakeReranker(fail=RerankError("重排服务调用失败"))

    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker
    )

    # 重排挂了不能让问答失败——退回向量序，照常给答案
    assert result.rerank_degraded is True
    assert [chunk.chunk_id for chunk in result.chunks] == ["a", "b"]
    assert result.chunks[0].rerank_score is None


async def test_degraded_path_still_respects_rerank_top_n():
    docs = [_doc(f"第{i}篇", chunk_id=f"c{i}") for i in range(10)]
    vectors = _FakeVectors([(doc, 0.1 + i * 0.01) for i, doc in enumerate(docs)])
    reranker = _FakeReranker(fail=RerankError("挂了"))

    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker, rerank_top_n=3
    )

    assert len(result.chunks) == 3


async def test_vector_store_failure_is_not_swallowed():
    # 向量库挂了是基础设施问题，不能伪装成「没找到内容」
    vectors = _FakeVectors([], explode=True)
    with pytest.raises(RuntimeError, match="collection 挂了"):
        await retrieve(
            kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_FakeReranker()
        )


async def test_empty_collection_returns_empty_result():
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=_FakeVectors([]), reranker=_FakeReranker()
    )
    assert result.chunks == []
    assert result.rerank_degraded is False


async def test_reports_rerank_timing_and_token_usage_for_cost_tracking():
    class _MeteredReranker:
        """带 last_usage 的重排器，模拟厂商返回用量。"""

        def __init__(self) -> None:
            self.last_usage = {"total_tokens": 2431}

        async def rerank(self, query, documents):
            return [RerankHit(index=0, score=0.9)]

    vectors = _FakeVectors([(_doc("甲"), 0.1)])
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_MeteredReranker()
    )

    # 重排是每次提问的固定开销，设计文档 8 节要求在日志里单独记它
    assert result.rerank_ms > 0
    assert result.rerank_tokens == 2431


async def test_rerank_tokens_is_none_when_the_vendor_omits_usage():
    # 厂商不返回用量时不能编一个 0——那会让成本统计无声地变成错的
    class _UnmeteredReranker:
        last_usage = None

        async def rerank(self, query, documents):
            return [RerankHit(index=0, score=0.9)]

    vectors = _FakeVectors([(_doc("甲"), 0.1)])
    result = await retrieve(
        kb_id=uuid.uuid4(),
        question="问题",
        vectors=vectors,
        reranker=_UnmeteredReranker(),
    )

    assert result.rerank_tokens is None
    assert result.chunks, "重排成功但没报用量时，命中结果仍应正常返回"


def test_no_hit_message_is_chinese_and_mentions_the_knowledge_base():
    assert "知识库" in NO_HIT_MESSAGE
    assert NO_HIT_MESSAGE.endswith("。")


async def test_out_of_range_rerank_index_is_dropped():
    # 设计文档 11 节：越界要丢弃并记日志，绝不能抛异常
    class _BadIndexReranker:
        async def rerank(self, query, documents):
            return [RerankHit(index=0, score=0.9), RerankHit(index=99, score=0.95)]

    vectors = _FakeVectors([(_doc("甲"), 0.1), (_doc("乙"), 0.2)])
    result = await retrieve(
        kb_id=uuid.uuid4(),
        question="问题",
        vectors=vectors,
        reranker=_BadIndexReranker(),
    )

    # 越界那条被丢，合法那条照常返回——不能因为一条脏数据把整次问答废掉
    assert len(result.chunks) == 1
    assert "甲" in result.chunks[0].content


async def test_negative_rerank_index_is_dropped_not_wrapped_around():
    # 负索引在 Python 里不报错，会静默取到**末尾**的切片——
    # 用户会拿到一份引用了错文档的答案，而且毫无迹象。必须显式拦掉
    class _NegativeIndexReranker:
        async def rerank(self, query, documents):
            return [RerankHit(index=-1, score=0.99)]

    vectors = _FakeVectors([(_doc("甲"), 0.1), (_doc("乙"), 0.2)])
    result = await retrieve(
        kb_id=uuid.uuid4(),
        question="问题",
        vectors=vectors,
        reranker=_NegativeIndexReranker(),
    )

    assert result.chunks == []


async def test_out_of_range_index_is_logged_as_an_error():
    """下标越界时丢弃该条，错误日志记一次。不依赖 caplog fixture——
    loguru 根本不走 stdlib 的 caplog，所以 patch loguru 的内部方法既脆又会
    影响所有 caller。`app.logging_setup._emit` 是测试专用 shim。
    """
    from unittest.mock import patch

    class _BadIndexReranker:
        async def rerank(self, query, documents):
            return [RerankHit(index=99, score=0.95)]

    vectors = _FakeVectors([(_doc("甲"), 0.1)])
    with patch("app.logging_setup._emit") as spy:
        await retrieve(
            kb_id=uuid.uuid4(),
            question="问题",
            vectors=vectors,
            reranker=_BadIndexReranker(),
        )

    # _emit(level, event, fields)：level 在 args[0] (40=ERROR), event 在 args[1],
    # fields 在 args[2]
    calls = [
        c for c in spy.call_args_list
        if c.args and c.args[0] == 40 and c.args[1] == "rerank_index_out_of_range"
    ]
    assert len(calls) == 1
    fields = calls[0].args[2]
    assert fields.get("index") == 99
    assert fields.get("candidate_count") == 1


async def test_all_hits_out_of_range_falls_back_to_a_no_hit_result():
    # 全被丢弃 = 没有可用结果，应走「没找到相关内容」那条路，而不是崩
    class _AllBadReranker:
        async def rerank(self, query, documents):
            return [RerankHit(index=5, score=0.9)]

    vectors = _FakeVectors([(_doc("甲"), 0.1)])
    result = await retrieve(
        kb_id=uuid.uuid4(),
        question="问题",
        vectors=vectors,
        reranker=_AllBadReranker(),
    )

    assert result.chunks == []
    assert result.rerank_degraded is False


async def test_candidates_are_exposed_on_the_result():
    """event=chat 日志的 retrievched_chunks 字段取自 result.candidates，必须暴露。

    召回后通过相似度阈值的候选全数都进 candidates，即使它们被重排丢掉了或低于
    rerank 阈值——日志需要区分"召回找到但被重排丢光"与"召回就没召回来"。
    """
    # _FakeReranker 默认按 index 顺序给高分，所有候选都会被重排"选中"——但
    # 这里我们要表达"候选和最终 chunks 的差异"，所以手写一个 reranker：
    # 2 个候选，只把 index=0 留下、index=1 丢掉
    class _PartialReranker:
        async def rerank(self, query, documents):
            return [
                RerankHit(index=0, score=0.95),
                RerankHit(index=1, score=0.0),  # rerank_min_score=0.05，会被丢
            ]

    vectors = _FakeVectors(
        [
            (_doc("甲"), 0.05),  # sim = 0.95
            (_doc("乙"), 0.10),  # sim = 0.90
        ]
    )
    result = await retrieve(
        kb_id=uuid.uuid4(),
        question="问题",
        vectors=vectors,
        reranker=_PartialReranker(),
    )

    # 重排前 2 条候选都过了相似度阈值
    assert len(result.candidates) == 2
    assert [c.content for c in result.candidates] == ["甲", "乙"]
    # 但只有甲被送进 prompt（乙的 rerank_score < 阈值）
    assert [c.content for c in result.chunks] == ["甲"]
    # candidates 是独立副本——后续对 chunks 的修改不应回写到 candidates
    # （这条保证日志层和 prompt 层互不污染）
    assert result.candidates[0] is not result.chunks[0]


async def test_empty_candidates_returns_empty_lists_on_both_paths():
    """无候选时 chunks / candidates 都应该是空列表，日志层收到的是 [] 而非 None。"""
    vectors = _FakeVectors([])
    result = await retrieve(
        kb_id=uuid.uuid4(),
        question="问题",
        vectors=vectors,
        reranker=_FakeReranker(),  # 不会被调到——但实现里已经空返回了
    )

    assert result.chunks == []
    assert result.candidates == []
