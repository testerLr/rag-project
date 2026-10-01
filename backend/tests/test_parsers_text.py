import pytest

from app.parsers import parser_for
from app.parsers.base import ParseError
from app.parsers.text import parse_text


def test_plain_text_becomes_one_block_without_heading():
    blocks = parse_text("第一段\n\n第二段".encode())
    assert len(blocks) == 1
    assert blocks[0].heading_path == ""
    assert blocks[0].page_no is None
    assert "第一段" in blocks[0].text


def test_markdown_headings_build_a_path():
    md = "# 部署手册\n\n开头\n\n## 3.2 配置说明\n\n正文 A\n"
    blocks = parse_text(md.encode())

    assert len(blocks) == 2
    assert blocks[0].heading_path == "部署手册"
    assert blocks[0].text == "开头"
    assert blocks[1].heading_path == "部署手册 / 3.2 配置说明"
    assert blocks[1].text == "正文 A"


def test_sibling_heading_pops_the_stack():
    md = "## A\n\n甲\n\n## B\n\n乙\n"
    blocks = parse_text(md.encode())
    # B 与 A 同级，路径不该变成 "A / B"
    assert blocks[1].heading_path == "B"


def test_deeper_heading_after_shallower_one():
    md = "# 一\n\n## 二\n\n### 三\n\n正文\n"
    blocks = parse_text(md.encode())
    assert blocks[0].heading_path == "一 / 二 / 三"


def test_heading_with_no_body_produces_no_block():
    blocks = parse_text("# 只有标题\n".encode())
    assert blocks == []


def test_invalid_utf8_does_not_raise():
    # 用户可能传一个 GBK 编码的 txt。宁可乱码也不要整个任务失败
    blocks = parse_text(b"\xff\xfe\x00bad bytes")
    assert isinstance(blocks, list)


def test_registry_picks_the_right_parser():
    assert parser_for("readme.md") is parse_text
    assert parser_for("notes.TXT") is parse_text
    assert parser_for("a.markdown") is parse_text


def test_registry_rejects_unknown_extension():
    with pytest.raises(ParseError, match="不支持"):
        parser_for("photo.png")


def test_registry_explains_legacy_doc():
    # .doc 在上传白名单里（设计文档 5 节的配置样例），但没有任何解析器能读它。
    # 明确给出「另存为 docx」的指引，比抛一句「不支持」有用
    with pytest.raises(ParseError, match="docx"):
        parser_for("old.doc")
