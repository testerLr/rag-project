"""把检索结果拼成 prompt。

设计文档 7.2。四条规则是这套 prompt 的骨架，删任何一条都会让模型更容易
在没有依据时编造答案——那是 RAG 最常见的失败模式。

上下文超预算时按**相关度从低到高**截断（最不相关的先走），
且无论如何保留至少一条——拼出空上下文会退化成让模型凭空回答。
"""

from app.config import settings
from app.services.chunking import count_tokens
from app.services.retrieval import RetrievedChunk

SYSTEM_PROMPT = """你是知识库问答助手。请严格依据下面提供的资料回答问题。

规则：
1. 只使用资料中的信息，不要引入资料之外的任何知识
2. 资料不足以回答时，明确说"资料中没有相关信息"，不要猜测
3. 引用资料时用 [1] [2] 标注编号
4. 用简洁的中文回答"""


def format_citation_label(chunk: RetrievedChunk) -> str:
    """渲染「文档名 / 标题路径 / 第 N 页」，缺什么省什么。

    页码和标题路径可能为 None（txt 没有页码、标题前的裸文本没有标题），
    直接 f-string 会渲染出「第None页」这种给用户看的东西。
    """
    parts = [chunk.document_name]
    if chunk.heading_path:
        parts.append(chunk.heading_path)
    if chunk.page_no is not None:
        parts.append(f"第{chunk.page_no}页")
    return " / ".join(parts)


def build_messages(
    question: str,
    chunks: list[RetrievedChunk],
    *,
    max_tokens: int | None = None,
) -> list[dict[str, str]]:
    max_tokens = max_tokens if max_tokens is not None else settings.context_max_tokens

    # 输入已按相关度降序。从后往前丢，直到装得下——最后一条永远保留
    kept = list(chunks)
    while len(kept) > 1 and _render_tokens(question, kept) > max_tokens:
        kept.pop()

    blocks: list[str] = []
    for index, chunk in enumerate(kept, start=1):
        blocks.append(
            f"[{index}] （来源：{format_citation_label(chunk)}）\n{chunk.content}"
        )

    if blocks:
        user_content = "资料：\n\n" + "\n\n".join(blocks) + f"\n\n问题：{question}"
    else:
        user_content = f"资料：（无）\n\n问题：{question}"

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def _render_tokens(question: str, chunks: list[RetrievedChunk]) -> int:
    total = count_tokens(question) + count_tokens(SYSTEM_PROMPT)
    for chunk in chunks:
        total += count_tokens(chunk.content) + count_tokens(format_citation_label(chunk))
    return total
