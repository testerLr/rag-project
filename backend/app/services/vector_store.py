"""pgvector 封装。

**一个知识库 = 一个 collection**，命名 `kb_{kb_id}`。删除知识库时整块 drop，
级联删干净；检索不需要额外过滤条件，索引效率也更高（设计文档 5 节）。

引用渲染所需的 document_id / chunk_id / page_no / heading_path / document_name
全部冗余写进 cmetadata，一次检索就能拿到渲染引用的全部数据，不再回查 chunks 表。

两处刻意的实现选择写在对应方法上，改之前先读它们的理由。
"""

import uuid

from langchain_core.documents import Document as LCDocument
from langchain_core.embeddings import Embeddings
from langchain_postgres import PGVector
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.services.embedding import Embedder


def collection_name(kb_id: uuid.UUID) -> str:
    return f"kb_{kb_id}"


class EmbeddingBridge(Embeddings):
    """把我们的 Embedder 接到 LangChain 的 Embeddings 接口上。

    不直接用 langchain-openai 的 OpenAIEmbeddings：那样批大小、重试、错误话术
    就有两套实现，而错误话术是用户直接看到的东西（设计文档 11 节要求它明确
    区分「配置问题」和「文档问题」）。

    只实现 async 方法。项目全链路 async，同步方法调用即抛错——留一个能跑的
    同步实现，才会有人在 async 上下文里误用它把事件循环卡死。
    """

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embedder.embed(texts)

    async def aembed_query(self, text: str) -> list[float]:
        return (await self._embedder.embed([text]))[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError("只支持异步调用：请使用 aembed_documents")

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError("只支持异步调用：请使用 aembed_query")


# pgvector 的两张表由 langchain-postgres 自己建，表名固定。
# 删除走裸 SQL 而不是 PGVector 的 Python 接口：它的 delete 只接受 ids、不支持
# 按 metadata 过滤，而「按 document_id 清干净」正是重复摄取幂等所必需的。
_DELETE_DOCUMENT_VECTORS = text(
    """
    DELETE FROM langchain_pg_embedding
    WHERE collection_id = (SELECT uuid FROM langchain_pg_collection WHERE name = :name)
      AND cmetadata ->> 'document_id' = :document_id
    """
)

_DELETE_COLLECTION_VECTORS = text(
    """
    DELETE FROM langchain_pg_embedding
    WHERE collection_id = (SELECT uuid FROM langchain_pg_collection WHERE name = :name)
    """
)

_DELETE_COLLECTION_ROW = text("DELETE FROM langchain_pg_collection WHERE name = :name")


class VectorStore:
    def __init__(self, engine: AsyncEngine, embeddings: Embeddings) -> None:
        self._engine = engine
        self._embeddings = embeddings

    def _store(self, kb_id: uuid.UUID) -> PGVector:
        return PGVector(
            embeddings=self._embeddings,
            collection_name=collection_name(kb_id),
            connection=self._engine,
            use_jsonb=True,
            async_mode=True,
            create_extension=False,
        )

    async def add_chunks(
        self,
        kb_id: uuid.UUID,
        documents: list[LCDocument],
        vectors: list[list[float]],
        ids: list[str],
    ) -> None:
        """写向量。**自己传向量，不调厂商 API**——这里已经拿到算好的结果了。

        调用方负责保证同一文档的旧向量已被清掉（见 delete_document），
        否则重复摄取会产生重复切片。
        """
        if not documents:
            return
        await self._store(kb_id).aadd_embeddings(
            texts=[document.page_content for document in documents],
            embeddings=vectors,
            metadatas=[document.metadata for document in documents],
            ids=ids,
        )

    async def delete_document(self, kb_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """删掉某文档在本知识库里的全部向量。重复摄取的幂等性靠它。"""
        async with self._engine.begin() as conn:
            try:
                await conn.execute(
                    _DELETE_DOCUMENT_VECTORS,
                    {"name": collection_name(kb_id), "document_id": str(document_id)},
                )
            except ProgrammingError:
                # langchain 的两张表还没建（该库一份文档都没成功摄取过），
                # `relation "langchain_pg_embedding" does not exist` 包成 ProgrammingError，
                # 视为空操作。连接断开等 OperationalError 不在这里——继续传播
                return

    async def drop_collection(self, kb_id: uuid.UUID) -> None:
        """整块删掉知识库的 collection。知识库里没有任何文档时是空操作。"""
        name = collection_name(kb_id)
        async with self._engine.begin() as conn:
            try:
                await conn.execute(_DELETE_COLLECTION_VECTORS, {"name": name})
                await conn.execute(_DELETE_COLLECTION_ROW, {"name": name})
            except ProgrammingError:
                return

    async def search(
        self,
        kb_id: uuid.UUID,
        query: str,
        *,
        k: int,
        min_score: float | None = None,
    ) -> list[tuple[LCDocument, float]]:
        """按向量召回，返回 `(doc, 余弦距离)`，**距离越小越相关**。

        M3 的检索链路会用它。分数语义见设计文档 7.1：这里是距离，
        重排那边是相关度，方向相反，混用会把最不相关的结果排到最前面。

        `min_score` 是余弦距离的上限（`<=`），默认 None 不过滤——threshold
        选择取决于重排模型和召回质量，由调用方决定（M3 接入时评估）。
        """
        try:
            hits = await self._store(kb_id).asimilarity_search_with_score(query, k=k)
        except ProgrammingError:
            # collection 还不存在（该库一份文档都没成功摄取过）时表里查不到，
            # 对调用方来说就是「没有命中」，不是错误。
            #
            # **只吞这一种。** 曾经这里是 `except Exception`，结果是数据库连不上、
            # 认证失败之类的故障全被渲染成 `[]`，一路走到问答层的「知识库中没有找到
            # 相关内容」——用户以为是内容问题（换个问法），实际是运维问题，
            # 而且日志里连一行错误都没有。OperationalError 等必须继续往上抛。
            return []
        if min_score is None:
            return hits
        return [(document, score) for document, score in hits if score <= min_score]
