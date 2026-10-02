"""摄取流水线与文档状态机。

    pending -> parsing -> chunking -> embedding -> ready
                   \\          \\           \\
                    +----------+-----------+--> failed

**关于失败重试的取舍**：任何失败都写进 `documents.error_message` 并结束，
`run_ingestion` 不抛异常。理由有两条：

1. 重试已经发生在该发生的地方——嵌入客户端自己有指数退避（3 次），
   网络抖动在那里就被吸收了。
2. 解析失败（加密 PDF、扫描件）是确定性的，arq 重投只会原样再失败一遍，
   而且会让一个已经标记 failed 的文档在库里来回跳状态。

用户可见的补跑手段是「重新摄取」按钮：显式、可预期、不会对着挂掉的下游
连打三次。因此 `TASK_MAX_RETRIES` 默认就是 1。

每一步通过 `step_timer` 打一条日志（设计文档 8 节），能一眼看出卡在哪一步。
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import settings
from app.logging_setup import log_event, step_timer
from app.models import Chunk, Document, DocumentSourceType, DocumentStatus, KnowledgeBase
from app.parsers import parser_for
from app.parsers.base import Block, ParseError
from app.parsers.url import fetch_url_text
from app.services.chunking import chunk_blocks
from app.services.embedding import Embedder, EmbeddingError
from app.services.vector_store import VectorStore
from app.storage.objects import ObjectStore, StorageError
from langchain_core.documents import Document as LCDocument

# worker 崩溃后判断「卡住了」的依据，app/worker.py 的滞留回收用它
IN_FLIGHT_STATUSES: tuple[str, ...] = (
    DocumentStatus.PARSING.value,
    DocumentStatus.CHUNKING.value,
    DocumentStatus.EMBEDDING.value,
)

# 未知异常对用户没有意义，也不能把内部细节泄漏到界面上。真实原因在日志里
_UNKNOWN_ERROR_MESSAGE = "处理文档时发生未知错误，请重试；若反复失败请联系管理员"

# 这些异常的 message 本身就是写给用户看的中文人话
_USER_FACING_ERRORS = (ParseError, EmbeddingError, StorageError)

# 阶段 → 进度。解析和切片都是一次同步调用，没有中间刻度；嵌入是分批的，
# 45 → 95 由 on_progress 逐批推进（见 _ingest 第 4 步）。
# FAILED 刻意缺席：失败时保留最后一次进度，清零会让「它卡在哪一步」这个信息丢掉。
_STAGE_PROGRESS: dict[DocumentStatus, int | None] = {
    DocumentStatus.PARSING: 15,
    DocumentStatus.CHUNKING: 40,
    DocumentStatus.EMBEDDING: 45,
    DocumentStatus.FAILED: None,
}


@dataclass(frozen=True)
class IngestionDeps:
    """流水线的全部外部依赖。测试通过替换它们做到零网络、零 Redis。

    **刻意不做成模块级单例**：那会让每个测试都得去 patch 全局状态，
    而这里传一个对象就够了。
    """

    session_factory: async_sessionmaker[AsyncSession]
    store: ObjectStore
    vectors: VectorStore
    embedder: Embedder


async def run_ingestion(deps: IngestionDeps, document_id: uuid.UUID) -> None:
    """跑完整条流水线。**任何失败都落库、不抛异常**（理由见模块文档）。"""
    async with deps.session_factory() as session:
        document = await session.get(Document, document_id)
        if document is None:
            # 文档在上传后、任务执行前被删掉了。这不是错误，别让 arq 记一笔失败
            log_event(
                "ingest",
                level=logging.WARNING,
                document_id=str(document_id),
                note="文档不存在，跳过",
            )
            return

        kb = await session.get(KnowledgeBase, document.kb_id)
        if kb is None:
            log_event(
                "ingest",
                level=logging.WARNING,
                document_id=str(document_id),
                kb_id=str(document.kb_id),
                note="知识库已删除，跳过",
            )
            return

        try:
            await _ingest(session, document, kb, deps)
        except Exception as exc:  # noqa: BLE001  这里就是兜底的地方，必须宽
            await _mark_failed(session, document, exc)


async def _ingest(
    session: AsyncSession,
    document: Document,
    kb: KnowledgeBase,
    deps: IngestionDeps,
) -> None:
    fields = {"document_id": str(document.id), "kb_id": str(document.kb_id)}

    # ---- 1. fetch：拿回原始内容 ----
    with step_timer("fetch", **fields) as metrics:
        if document.source_type == DocumentSourceType.URL.value:
            # trafilatura 是同步的，直接调会卡住 worker 的事件循环
            text = await asyncio.to_thread(fetch_url_text, document.source_uri)
            data = text.encode("utf-8")
            parser_name = "page.md"  # 抓回来的是 Markdown，复用文本解析器
        else:
            data = await deps.store.get(document.source_uri)
            parser_name = document.name
        metrics["bytes"] = len(data)

    # ---- 2. parse ----
    await _set_status(session, document, DocumentStatus.PARSING)
    with step_timer("parse", **fields) as metrics:
        parser = parser_for(parser_name)
        # PyMuPDF / python-docx 都是 CPU 密集的同步库，扔线程池
        blocks: list[Block] = await asyncio.to_thread(parser, data)
        metrics["blocks"] = len(blocks)

    # ---- 3. split ----
    await _set_status(session, document, DocumentStatus.CHUNKING)
    with step_timer("split", **fields) as metrics:
        drafts = chunk_blocks(
            blocks,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )
        if not drafts:
            raise ParseError("没有从该文档中提取到可索引的内容")
        metrics["chunks"] = len(drafts)
        metrics["tokens"] = sum(draft.token_count for draft in drafts)

    # ---- 4. embed ----
    await _set_status(session, document, DocumentStatus.EMBEDDING)

    async def _report_embed_progress(done: int, total: int) -> None:
        # 45 → 95 留给嵌入，最后 5 点留给写库。
        # min(95, ...) 是防呆：这里假设嵌入端返回的条数不超过输入条数，
        # 一旦某个实现违约，进度会越过 100 跑到界面上
        document.progress = min(95, 45 + int(50 * done / total)) if total else 45
        await session.commit()

    with step_timer("embed", **fields) as metrics:
        vectors = await deps.embedder.embed(
            [draft.content for draft in drafts], on_progress=_report_embed_progress
        )
        _assert_dimension(vectors, kb.embedding_dim)
        metrics["vectors"] = len(vectors)

    # ---- 5. index ----
    with step_timer("index", **fields) as metrics:
        # 先删后写。顺序不能反——反了的话重跑会留下重复向量（设计文档 6.5）
        await deps.vectors.delete_document(kb.id, document.id)
        await session.execute(delete(Chunk).where(Chunk.document_id == document.id))

        chunks = _build_chunks(document, kb, drafts)
        session.add_all(chunks)
        await session.flush()  # 拿到 chunk 的 uuid，写进向量 metadata

        await deps.vectors.add_chunks(
            kb.id,
            _build_vector_documents(document, chunks),
            vectors,
            [str(chunk.id) for chunk in chunks],
        )

        document.status = DocumentStatus.READY.value
        document.progress = 100
        document.error_message = None
        document.chunk_count = len(chunks)
        document.token_count = sum(chunk.token_count for chunk in chunks)
        await session.commit()
        metrics["chunks"] = len(chunks)


def _assert_dimension(vectors: list[list[float]], expected: int) -> None:
    """维度不符说明当前配置的模型和建库时用的不是同一个。

    不拦的话向量会被写进一个维度不匹配的 collection，检索结果全是噪声，
    而且要到用户提问时才暴露。
    """
    if vectors and len(vectors[0]) != expected:
        raise EmbeddingError(
            f"嵌入维度与知识库不符：知识库建库时用的是 {expected} 维，"
            f"当前模型返回 {len(vectors[0])} 维。"
            "换嵌入模型必须建新知识库，不能在同一库里换"
        )


def _build_chunks(document: Document, kb: KnowledgeBase, drafts) -> list[Chunk]:
    return [
        Chunk(
            document_id=document.id,
            kb_id=kb.id,
            chunk_index=draft.chunk_index,
            content=draft.content,
            token_count=draft.token_count,
            page_no=draft.page_no,
            heading_path=draft.heading_path,
        )
        for draft in drafts
    ]


def _build_vector_documents(document: Document, chunks: list[Chunk]) -> list[LCDocument]:
    """cmetadata 里带全渲染引用需要的五项（设计文档 5 节）。

    少带一项，前端渲染引用时就得回查 chunks 表，一次检索变成 N+1 次查询。
    """
    return [
        LCDocument(
            page_content=chunk.content,
            metadata={
                "document_id": str(document.id),
                "chunk_id": str(chunk.id),
                "page_no": chunk.page_no,
                "heading_path": chunk.heading_path,
                "document_name": document.name,
            },
        )
        for chunk in chunks
    ]


async def _set_status(
    session: AsyncSession,
    document: Document,
    status: DocumentStatus,
    *,
    progress: int | None = None,
) -> None:
    """立刻提交，让轮询接口能看见进度。

    不提交的话前端在整个摄取期间只会看到 pending，然后突然变 ready 或 failed，
    设计文档第 10 节要求的「解析中 / 切片中 / 嵌入中」就无从谈起。

    progress 不传时按 `_STAGE_PROGRESS` 取阶段值；显式传则用传进来的
    （嵌入阶段逐批推进用得上）。
    """
    document.status = status.value
    if progress is not None:
        document.progress = progress
    elif _STAGE_PROGRESS.get(status) is not None:
        document.progress = _STAGE_PROGRESS[status]
    await session.commit()


async def _mark_failed(session: AsyncSession, document: Document, exc: Exception) -> None:
    message = (
        str(exc) if isinstance(exc, _USER_FACING_ERRORS) and str(exc) else _UNKNOWN_ERROR_MESSAGE
    )
    log_event(
        "ingest_failed",
        level=logging.ERROR,
        document_id=str(document.id),
        kb_id=str(document.kb_id),
        error_type=type(exc).__name__,
        error=str(exc),
    )
    try:
        document.status = DocumentStatus.FAILED.value
        document.error_message = message
        await session.commit()
    except Exception:  # noqa: BLE001
        # 连标记失败都做不到（比如库断了）。此时抛出去让 arq 记一笔，
        # 总比静默把文档永远留在中间态强
        await session.rollback()
        raise


async def requeue_stale_documents(session_factory: async_sessionmaker[AsyncSession]) -> list[uuid.UUID]:
    """找出卡在中间态超过阈值的文档，返回它们的 id。

    场景：worker 在 parsing 时被 kill，文档永远停在 parsing，前端一直转圈。
    设计文档 11 节要求启动时扫描并重新投递。
    """
    from datetime import datetime, timedelta, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.stale_task_minutes)
    async with session_factory() as session:
        rows = await session.scalars(
            select(Document.id).where(
                Document.status.in_(IN_FLIGHT_STATUSES),
                Document.updated_at < cutoff,
            )
        )
        return list(rows)
