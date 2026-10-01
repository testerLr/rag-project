import os

import fitz
import pytest

from app.parsers.base import ParseError
from app.parsers.pdf import MIN_CHARS_PER_PAGE, parse_pdf

# PyMuPDF 的默认字体是 Helvetica/WinAnsiEncoding，无法渲染 CJK，
# 测试断言依赖中文提取出来，因此 helper 必须显式指定一个 CJK 字体。
# Noto Sans SC 在 win/mac/linux 主流发行版都有同名文件；找不到时跳过字体参数，
# 此时只有 ASCII 能正确提取（不影响断言"该 PDF 没有提取到任何文字内容"等场景）。
#
# **CI 缓解（不在本任务做）：** pgvector testcontainer 默认不带 CJK 字体，
# CI 上 helper 会退化到 helv，"中文子串"断言可能挂。后续 Task 应二选一：
#   (a) test 镜像装 fonts-noto-cjk
#   (b) helper 打包一份 Noto Sans CJK OTF 到 backend/tests/fixtures/
_CJK_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/NotoSansSC-VF.ttf", "notosanssc"),
    ("C:/Windows/Fonts/msyh.ttc", "microsoftyahei"),  # Windows 11 默认
    ("/System/Library/Fonts/PingFang.ttc", "pingfang"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "notosanscjk"),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", "notosanscjk"),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", "notosanscjk"),
]
_CJK_FONT = next(
    ((path, name) for path, name in _CJK_FONT_CANDIDATES if os.path.exists(path)),
    None,
)


def _make_pdf(pages: list[str]) -> bytes:
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        if text:
            kwargs = {"fontsize": 12}
            if _CJK_FONT is not None:
                kwargs["fontname"] = _CJK_FONT[1]
                kwargs["fontfile"] = _CJK_FONT[0]
            page.insert_text((72, 72), text, **kwargs)
    data = document.tobytes()
    document.close()
    return data


def test_page_numbers_start_at_one_and_follow_order():
    data = _make_pdf(
        [
            "第一页的内容足够长，用以确保通过文字量阈值的检测。",
            "第二页的内容也足够长，用以确保通过文字量阈值的检测。",
        ]
    )
    blocks = parse_pdf(data)

    assert [b.page_no for b in blocks] == [1, 2]
    assert "第一页" in blocks[0].text
    assert "第二页" in blocks[1].text


def test_pdf_has_no_heading_path():
    blocks = parse_pdf(_make_pdf(["正文内容足够长，用以确保不会因为字符数过低而被当成扫描件处理。"]))
    assert blocks[0].heading_path == ""


def test_blank_pages_are_skipped_but_do_not_shift_numbering():
    data = _make_pdf(
        [
            "第一页内容足够长足够长，用以确保通过文字量阈值的检测，请确认。",
            "",
            "第三页内容足够长足够长，用以确保通过文字量阈值的检测，请确认。",
        ]
    )
    blocks = parse_pdf(data)
    # 空页不产出 block，但页码仍是它在 PDF 里的真实页码
    assert [b.page_no for b in blocks] == [1, 3]


def test_scanned_pdf_is_rejected_with_a_human_message():
    # 没有文字层：页面为空白，提取出的字符数远低于阈值
    data = _make_pdf(["", "", ""])
    with pytest.raises(ParseError) as excinfo:
        parse_pdf(data)
    message = str(excinfo.value)
    assert "扫描件" in message or "文字层" in message


def test_short_but_real_page_still_raises_the_scanned_error():
    # 一页只有几个字符，平均低于阈值，仍然算扫描件
    data = _make_pdf(["短"])
    assert len("短") < MIN_CHARS_PER_PAGE
    with pytest.raises(ParseError, match="扫描件|文字层"):
        parse_pdf(data)


def test_corrupt_bytes_raise_a_human_readable_error():
    with pytest.raises(ParseError) as excinfo:
        parse_pdf(b"not a pdf at all")
    assert "PDF" in str(excinfo.value)
