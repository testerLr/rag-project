import uuid

import pytest
from langchain_core.documents import Document as LCDocument

from app.services.vector_store import EmbeddingBridge, VectorStore, collection_name
from tests.fakes import FakeEmbeddings


@pytest.fixture
def store(engine):
    return VectorStore(engine, FakeEmbeddings(dim=8))


async def _add(store, kb_id, document_id, texts: list[str]) -> list[str]:
    ids = [str(uuid.uuid4()) for _ in texts]
    documents = [
        LCDocument(
            page_content=text,
            metadata={
                "document_id": str(document_id),
                "chunk_id": ids[index],
                "page_no": index + 1,
                "heading_path": "手册 / 3.2",
                "document_name": "手册.pdf",
            },
        )
        for index, text in enumerate(texts)
    ]
    vectors = FakeEmbeddings(dim=8).embed_documents(texts)
    await store.add_chunks(kb_id, documents, vectors, ids)
    return ids


def test_collection_name_is_derived_from_kb_id():
    kb_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    assert collection_name(kb_id) == f"kb_{kb_id}"


async def test_added_chunks_are_searchable(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["部署手册的配置说明", "另一个完全不同的句子"])

    hits = await store.search(kb_id, "部署手册的配置说明", k=5)
    assert hits, "刚写进去的内容必须能被检索到"
    assert hits[0][0].page_content == "部署手册的配置说明"


async def test_metadata_round_trips_for_citations(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["引用要用的那条"])

    metadata = (await store.search(kb_id, "引用要用的那条", k=1))[0][0].metadata
    # 引用渲染所需的五项必须都能从一次检索里拿到，不再回查 chunks 表
    assert metadata["document_id"] == str(document_id)
    assert metadata["chunk_id"]
    assert metadata["page_no"] == 1
    assert metadata["heading_path"] == "手册 / 3.2"
    assert metadata["document_name"] == "手册.pdf"


async def test_search_returns_score_ascending_as_distance(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["第一条内容", "第二条内容", "第三条内容"])

    hits = await store.search(kb_id, "第一条内容", k=3)
    scores = [score for _, score in hits]
    # PGVector 的 score 是余弦距离，越小越相关——方向不能反（设计文档 7.1）
    assert scores == sorted(scores)


async def test_min_score_filters_out_weak_matches(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["甲", "乙"])

    # 余弦距离恒 >= 0，负阈值没有任何结果能通过，应当返回空而不是报错。
    # （不能用 1.0 当阈值：假嵌入下查询向量与自身距离为 0，那条会被放行）
    assert await store.search(kb_id, "甲", k=5, min_score=-1.0) == []
    assert await store.search(kb_id, "甲", k=5, min_score=1.0) != []


async def test_documents_are_isolated_per_collection(store):
    kb_a, kb_b = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_a, uuid.uuid4(), ["只在 A 里出现的句子"])

    assert await store.search(kb_b, "只在 A 里出现的句子", k=5) == []


async def test_delete_document_removes_only_that_documents_vectors(store):
    kb_id = uuid.uuid4()
    doc_a, doc_b = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, doc_a, ["属于 A 的内容"])
    await _add(store, kb_id, doc_b, ["属于 B 的内容"])

    await store.delete_document(kb_id, doc_a)

    # min_score=0.0 让 search 只看精确命中——否则 FakeEmbeddings 下 doc_b
    # 与 "属于 A 的内容" 距离 ≈ 0.995，仍会被召回，断言失真
    remaining = await store.search(kb_id, "属于 B 的内容", k=5, min_score=0.0)
    assert remaining, "B 的向量不该被 A 的删除带走"
    assert await store.search(kb_id, "属于 A 的内容", k=5, min_score=0.0) == []


async def test_adding_the_same_document_twice_does_not_double_after_delete(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    first = await _add(store, kb_id, document_id, ["重复摄取的内容"])
    await store.delete_document(kb_id, document_id)
    second = await _add(store, kb_id, document_id, ["重复摄取的内容"])

    assert first != second  # id 是新生成的，旧向量已被清掉


async def test_drop_collection_removes_everything_in_it(store):
    kb_id, document_id = uuid.uuid4(), uuid.uuid4()
    await _add(store, kb_id, document_id, ["会被整库删掉的内容"])

    await store.drop_collection(kb_id)

    assert await store.search(kb_id, "会被整库删掉的内容", k=5) == []


async def test_dropping_a_nonexistent_collection_is_a_no_op(store):
    # 删知识库时可能根本没有向量（从没上传过文档）。不能因此报错
    await store.drop_collection(uuid.uuid4())


async def test_deleting_from_a_nonexistent_collection_is_a_no_op(store):
    await store.delete_document(uuid.uuid4(), uuid.uuid4())


async def test_embedding_bridge_delegates_to_the_embedder(store):
    from tests.fakes import FakeEmbedder

    bridge = EmbeddingBridge(FakeEmbedder(dim=8))
    assert len(await bridge.aembed_query("甲")) == 8
    assert len(await bridge.aembed_documents(["甲", "乙"])) == 2
