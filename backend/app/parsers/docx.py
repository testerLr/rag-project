"""DOCX 解析。

python-docx 能给出段落和它的样式，标题层级就藏在样式里。
按标题切段，与 parse_text 的行为对齐——下游不需要知道文档来自哪种格式。
"""

from io import BytesIO
import zipfile

from docx import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.text.paragraph import Paragraph

from app.parsers.base import Block, ParseError

MAX_HEADING_LEVEL = 6


def parse_docx(data: bytes) -> list[Block]:
    try:
        document = DocxDocument(BytesIO(data))
    except (PackageNotFoundError, zipfile.BadZipFile, ValueError, KeyError) as exc:
        raise ParseError("该文件不是有效的 .docx 文档，可能已损坏或其实是 .doc 旧格式") from exc

    blocks: list[Block] = []
    # 栈里同时记层级；与 parse_text 同样的修复（见 Task 5 commit `78dced9`）。
    # 单存字符串 + `del headings[level - 1:]` 在首段就是 Heading 2 时会留残留
    headings: list[tuple[int, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        joined = "\n".join(buffer).strip()
        if joined:
            path = " / ".join(text for _, text in headings)
            blocks.append(Block(text=joined, heading_path=path))
        buffer.clear()

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue

        level = _heading_level(paragraph)
        if level is None:
            buffer.append(text)
            continue

        flush()
        while headings and headings[-1][0] >= level:
            headings.pop()
        headings.append((level, text))

    flush()
    return blocks


def _heading_level(paragraph: Paragraph) -> int | None:
    """把 Word 的标题样式映射成 1~6 的层级，非标题返回 None。

    走 OOXML 里的规范名而不是界面上的显示名：Word 把内置样式名统一存成
    英文的 "heading 1"，中文版界面显示「标题 1」但 w:name 仍是 heading 1。
    两个都判一遍，是为了兜住第三方模板把样式名改写成中文的情况。
    """
    style = paragraph.style
    if style is None:
        return None

    for candidate in ((style.style_id or "").lower(), (style.name or "").lower()):
        for prefix in ("heading", "标题"):
            if not candidate.startswith(prefix):
                continue
            suffix = candidate.removeprefix(prefix).strip()
            if suffix.isdigit():
                return max(1, min(MAX_HEADING_LEVEL, int(suffix)))
    return None
