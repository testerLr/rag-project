from app.services.prompt import SYSTEM_PROMPT, build_messages, format_citation_label
from app.services.retrieval import RetrievedChunk


def _chunk(
    content: str = "正文",
    *,
    chunk_id: str = "c1",
    document_name: str = "部署手册.pdf",
    page_no: int | None = 12,
    heading_path: str | None = "部署手册 / 3.2 配置",
    similarity: float = 0.9,
    rerank_score: float | None = 0.99,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        content=content,
        document_id="d1",
        document_name=document_name,
        page_no=page_no,
        heading_path=heading_path,
        similarity=similarity,
        rerank_score=rerank_score,
    )


def test_system_prompt_states_the_guardrails():
    # 四条规则是设计文档 7.2 定的，缺一条模型就更容易编答案
    assert "资料" in SYSTEM_PROMPT
    assert "不要引入" in SYSTEM_PROMPT or "只使用" in SYSTEM_PROMPT
    assert "没有" in SYSTEM_PROMPT
    assert "中文" in SYSTEM_PROMPT


def test_returns_system_then_user_message():
    messages = build_messages("怎么做", [_chunk()])
    assert [m["role"] for m in messages] == ["system", "user"]


def test_numbers_the_sources_starting_at_one():
    messages = build_messages(
        "怎么做", [_chunk("第一段", chunk_id="a"), _chunk("第二段", chunk_id="b")]
    )
    user = messages[-1]["content"]
    assert "[1]" in user
    assert "[2]" in user
    assert user.index("[1]") < user.index("[2]")


def test_includes_the_source_label_with_page_and_heading():
    user = build_messages("怎么做", [_chunk()])[-1]["content"]
    # 引用要能定位到章节和页码，不能只给文件名
    assert "部署手册.pdf" in user
    assert "第12页" in user or "第 12 页" in user
    assert "3.2 配置" in user


def test_includes_the_question_at_the_end():
    user = build_messages("怎么配置", [_chunk()])[-1]["content"]
    assert "怎么配置" in user
    assert user.rstrip().endswith("怎么配置") or "怎么配置" in user[-200:]


def test_handles_missing_page_and_heading():
    user = build_messages("问", [_chunk(page_no=None, heading_path=None)])[-1]["content"]
    # 缺页码/标题时不能渲染出 "第None页"
    assert "None" not in user


def test_drops_lowest_scoring_chunks_when_over_the_budget():
    chunks = [
        _chunk(f"第{i}段" + "内容" * 400, chunk_id=f"c{i}", rerank_score=1.0 - i * 0.1)
        for i in range(5)
    ]
    messages = build_messages("问", chunks, max_tokens=600)
    user = messages[-1]["content"]

    # 按相关度从低到高截断——最不相关的先走
    assert "第0段" in user
    assert "第4段" not in user


def test_always_keeps_at_least_the_top_chunk():
    # 单条就超预算时也不能拼出空上下文——那会让模型没有依据
    chunks = [_chunk("很长的内容" * 5000, chunk_id="c0")]
    user = build_messages("问", chunks, max_tokens=100)[-1]["content"]
    assert "很长的内容" in user


def test_no_chunks_still_produces_a_valid_message_list():
    messages = build_messages("问", [])
    assert messages[-1]["role"] == "user"
    assert "问" in messages[-1]["content"]


def test_format_citation_label_omits_missing_parts():
    assert format_citation_label(_chunk(page_no=None, heading_path=None)) == "部署手册.pdf"
    assert format_citation_label(_chunk(heading_path=None)) == "部署手册.pdf / 第12页"
    assert format_citation_label(_chunk(page_no=None)) == "部署手册.pdf / 部署手册 / 3.2 配置"
