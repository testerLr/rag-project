"""两阶段检索：向量召回 → 重排。

    question
      ├─ 阶段一 召回：embed → search(k=30) → 距离转相似度 → 过滤 < 0.35
      ├─ 候选集为空 → 不调重排、不调 LLM，直接返回固定话术
      └─ 阶段二 重排：取前 5 → 送进 prompt

**两种分数方向相反，这是整条链路上最容易错的地方**（设计文档 7.1）：

    召回 similarity_search_with_score 的 score = 余弦距离  → 越小越相关
    重排 output.results[].relevance_score        = 相关度    → 越大越相关

把方向搞反了不会报错，只会让检索结果整体颠倒、答案静默变差。
所以召回结果**在这里立刻**转成相似度（`1 - distance`），之后全链路只用相似度，
`rerank_score` 单独存一个字段，两者不混。

**重排失败必须降级**：它是外部 HTTP 调用，超时或限流时若让问答失败，
用户会以为知识库坏了。退回按向量相似度取前 rerank_top_n 个，照常生成答案。
答案质量略降，远好过整个功能不可用。
"""

import logging
import time
import uuid
from dataclasses import dataclass, field

from app.config import settings
from app.logging_setup import log_event
from app.services.rerank import Reranker, RerankError
from app.services.vector_store import VectorStore

# 候选集为空、或重排后最高分仍低于阈值时返回它，**不调用 LLM**。
# 这一步既省钱，也杜绝了模型在没有依据时编造答案——RAG 最常见的失败模式
NO_HIT_MESSAGE = "知识库中没有找到与这个问题相关的内容。"


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    content: str
    document_id: str
    document_name: str
    page_no: int | None
    heading_path: str | None
    # 召回阶段的相似度（1 - 余弦距离），越大越相关
    similarity: float
    # 重排相关度，越大越相关。重排降级时为 None
    rerank_score: float | None = None


@dataclass(frozen=True)
class RetrievalResult:
    chunks: list[RetrievedChunk]
    # 重排前的候选（含被重排丢掉的或低于 rerank 阈值的）——日志需要区分
    # "召回找到了但重排丢光" 与 "召回就没召回来"
    candidates: list[RetrievedChunk] = field(default_factory=list)
    # 重排失败、已退回向量序
    rerank_degraded: bool = False
    # 通过相似度阈值的候选数（重排前的规模）
    candidate_count: int = 0
    # 重排耗时（毫秒）。降级或没调重排时为 0.0
    rerank_ms: float = 0.0
    # 重排阶段消耗的 token。厂商没返回用量时为 None
    rerank_tokens: int | None = None


async def retrieve(
    *,
    kb_id: uuid.UUID,
    question: str,
    vectors: VectorStore,
    reranker: Reranker,
    top_k: int | None = None,
    min_score: float | None = None,
    rerank_top_n: int | None = None,
) -> RetrievalResult:
    """跑完两个阶段，返回最终送进 prompt 的切片。"""
    top_k = top_k if top_k is not None else settings.retrieval_top_k
    min_score = min_score if min_score is not None else settings.retrieval_min_score
    rerank_top_n = rerank_top_n if rerank_top_n is not None else settings.rerank_top_n

    # ---- 阶段一：召回 ----
    # VectorStore.search 内部已把查询嵌入算好，返回 (文档, 余弦距离)
    raw_hits = await vectors.search(kb_id, question, k=top_k)

    candidates: list[RetrievedChunk] = []
    for document, distance in raw_hits:
        similarity = 1.0 - distance
        if similarity < min_score:
            continue
        metadata = document.metadata
        candidates.append(
            RetrievedChunk(
                chunk_id=str(metadata.get("chunk_id", "")),
                content=document.page_content,
                document_id=str(metadata.get("document_id", "")),
                document_name=str(metadata.get("document_name", "")),
                page_no=metadata.get("page_no"),
                heading_path=metadata.get("heading_path"),
                similarity=similarity,
            )
        )

    # 候选集为空 → 不调重排、不调 LLM
    if not candidates:
        return RetrievalResult(
            chunks=[],
            candidates=[],
            rerank_degraded=False,
            candidate_count=0,
        )

    # ---- 阶段二：重排 ----
    rerank_started = time.perf_counter()
    try:
        hits = await reranker.rerank(question, [c.content for c in candidates])
    except RerankError as exc:
        # 降级：退回向量序（candidates 本身就是按相似度降序来的）
        rerank_ms = round((time.perf_counter() - rerank_started) * 1000, 3)
        log_event(
            "rerank_degraded",
            level=logging.WARNING,
            kb_id=str(kb_id),
            candidate_count=len(candidates),
            rerank_ms=rerank_ms,
            error=str(exc),
        )
        return RetrievalResult(
            chunks=candidates[:rerank_top_n],
            candidates=candidates,
            rerank_degraded=True,
            candidate_count=len(candidates),
            rerank_ms=rerank_ms,
        )
    rerank_ms = round((time.perf_counter() - rerank_started) * 1000, 3)
    rerank_tokens = (getattr(reranker, "last_usage", None) or {}).get("total_tokens")

    ranked: list[RetrievedChunk] = []
    for hit in hits:
        # 越界与负索引一律丢弃。重排是**外部服务**，它给的 index 是它说的，
        # 不是我们保证的。不拦的话：正越界抛 IndexError，一路冒到路由的兜底
        # except 变成「问答服务暂时不可用」；负索引更糟——Python 不报错，
        # 静默从末尾取一条，用户拿到引用了错文档的答案且毫无迹象。
        # 放在分数过滤之前：脏数据必须每次都记下来，不能被阈值悄悄吃掉
        if not 0 <= hit.index < len(candidates):
            log_event(
                "rerank_index_out_of_range",
                level=logging.ERROR,
                kb_id=str(kb_id),
                index=hit.index,
                candidate_count=len(candidates),
            )
            continue
        if hit.score < settings.rerank_min_score:
            continue
        candidate = candidates[hit.index]
        ranked.append(
            RetrievedChunk(
                chunk_id=candidate.chunk_id,
                content=candidate.content,
                document_id=candidate.document_id,
                document_name=candidate.document_name,
                page_no=candidate.page_no,
                heading_path=candidate.heading_path,
                similarity=candidate.similarity,
                rerank_score=hit.score,
            )
        )

    return RetrievalResult(
        chunks=ranked[:rerank_top_n],
        candidates=candidates,
        rerank_degraded=False,
        candidate_count=len(candidates),
        rerank_ms=rerank_ms,
        rerank_tokens=rerank_tokens,
    )
