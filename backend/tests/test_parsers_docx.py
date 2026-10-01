import io

import pytest
from docx import Document as DocxDocument

from app.parsers.base import ParseError
from app.parsers.docx import parse_docx


def _make_docx(paragraphs: list[tuple[str, str | None]]) -> bytes:
    """paragraphs 是 (文本, 样式名) 的列表；样式名 None 表示正文。"""
    document = DocxDocument()
    for text, style in paragraphs:
        if style is None:
            document.add_paragraph(text)
        else:
            document.add_paragraph(text, style=style)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_paragraphs_without_headings_become_one_block():
    blocks = parse_docx(_make_docx([("第一段", None), ("第二段", None)]))
    assert len(blocks) == 1
    assert blocks[0].heading_path == ""
    assert "第一段" in blocks[0].text and "第二段" in blocks[0].text


def test_heading_styles_build_a_path():
    data = _make_docx(
        [
            ("部署手册", "Heading 1"),
            ("这是开头", None),
            ("配置说明", "Heading 2"),
            ("正文 A", None),
        ]
    )
    blocks = parse_docx(data)

    assert len(blocks) == 2
    assert blocks[0].heading_path == "部署手册"
    assert blocks[1].heading_path == "部署手册 / 配置说明"
    assert blocks[1].text == "正文 A"


def test_sibling_headings_do_not_nest():
    data = _make_docx([("甲", "Heading 2"), ("一", None), ("乙", "Heading 2"), ("二", None)])
    blocks = parse_docx(data)
    assert blocks[1].heading_path == "乙"


def test_empty_paragraphs_are_dropped():
    blocks = parse_docx(_make_docx([("正文", None), ("   ", None), ("", None)]))
    assert len(blocks) == 1
    assert blocks[0].text == "正文"


def test_corrupt_file_raises_a_human_readable_error():
    with pytest.raises(ParseError) as excinfo:
        # plan 里写的是 b"这不是一个 docx"——bytes literal 不能含非 ASCII，
        # 那是 SyntaxError。把中文字符串编码后传进去，等价。
        parse_docx("这不是一个 docx".encode())
    # 前端会原样展示，必须是中文人话
    assert "docx" in str(excinfo.value)


def test_page_number_is_absent_for_docx():
    blocks = parse_docx(_make_docx([("正文", None)]))
    assert blocks[0].page_no is None
