"""标题感知切片。

先按「标题路径 + 页码」把 block 聚合成小节，小节内部再按长度切。
这样每个 chunk 都带着它所属的标题，引用能显示「来自《部署手册》3.2 节」，
而不是干巴巴一个文件名（设计文档 6.3）。
"""

import re
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.parsers.base import Block

# 中文标点必须显式加进去：LangChain 的默认分隔符表里没有中文标点，
# 缺了它们，一段中文会被硬切在句子中间（设计文档 6.3）。
# 顺序即优先级，从「最像段落边界」到「实在没辙」。
SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""]

_LATIN_WORD = re.compile(r"[A-Za-z0-9]+")


@dataclass(frozen=True)
class ChunkDraft:
    """切片产物。chunk_index 在整篇文档范围内连续，由 chunk_blocks 统一编号。"""

    content: str
    chunk_index: int
    page_no: int | None
    heading_path: str | None
    token_count: int


@dataclass(frozen=True)
class _Section:
    """合并后的小节。这是切片的实际输入单元。"""

    text: str
    page_no: int | None
    heading_path: str


def count_tokens(text: str) -> int:
    """粗估 token 数。

    中文一字约 1 token，英文一词约 1.3 token。不求精确——它只用于列表展示和
    上下文预算；要精确就得引 tokenizer，为这两个用途不值得。
    """
    cjk = sum(1 for ch in text if "一" <= ch <= "鿿")
    words = len(_LATIN_WORD.findall(text))
    return cjk + int(words * 1.3) + 1


def chunk_blocks(
    blocks: list[Block], *, chunk_size: int, chunk_overlap: int
) -> list[ChunkDraft]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=SEPARATORS,
        # keep_separator="end" 让句号留在上一片的末尾，引用片段读起来才是完整的
        # （langchain 0.3 里 `True` 实际等价于 "start"，会把分隔符放到下一片开头）
        keep_separator="end",
    )

    drafts: list[ChunkDraft] = []
    index = 0
    for section in _merge_sections(blocks):
        for piece in splitter.split_text(section.text):
            content = piece.strip()
            if not content:
                continue
            drafts.append(
                ChunkDraft(
                    content=content,
                    chunk_index=index,
                    page_no=section.page_no,
                    heading_path=section.heading_path or None,
                    token_count=count_tokens(content),
                )
            )
            index += 1
    return drafts


def _merge_sections(blocks: list[Block]) -> list[_Section]:
    """把相邻且「标题路径 + 页码」都相同的 block 合成一个小节。

    合并的意义：原文里被空行拆成多个 block 的同一段，不该各切各的。

    **不跨页码合并是刻意的。** 一个跨页的小节合并后只能挂一个页码，
    引用就会指到错误的页上——而页码准确正是选 PyMuPDF 的主要收益。
    overlap 也因此只在同一页码内生效。
    """
    sections: list[_Section] = []
    for block in blocks:
        text = block.text.strip()
        if not text:
            continue

        if (
            sections
            and sections[-1].heading_path == block.heading_path
            and sections[-1].page_no == block.page_no
        ):
            previous = sections[-1]
            sections[-1] = _Section(
                text=f"{previous.text}\n\n{text}",
                page_no=previous.page_no,
                heading_path=previous.heading_path,
            )
            continue

        sections.append(
            _Section(text=text, page_no=block.page_no, heading_path=block.heading_path)
        )
    return sections
