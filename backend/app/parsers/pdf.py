"""PDF 解析（PyMuPDF / fitz）。

**逐页一个 block**，页码天然准确——这正是选它而不选 Docling 的收益之一。
代价是版面还原度：多栏排版和表格会按 PyMuPDF 的阅读顺序直觉打乱，
复杂版面的解析质量明显低于 Docling（设计文档 6.2 的取舍说明）。
真证明质量不够时，加一个 parsers/pdf_docling.py 实现同一个 Block 契约即可，
下游一行都不用改。
"""

import fitz  # PyMuPDF

from app.parsers.base import Block, ParseError

# 平均每页正文低于这个字符数，判定为没有文字层。
# 定这个阈值是为了不静默产出空知识库——那比直接报错更糟（设计文档 6.2）
MIN_CHARS_PER_PAGE = 20


def parse_pdf(data: bytes) -> list[Block]:
    try:
        document = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ParseError("该文件可能是加密或损坏的 PDF，无法解析") from exc

    try:
        if document.needs_pass:
            raise ParseError("该 PDF 有密码保护，无法解析。请先解除密码再上传")

        blocks: list[Block] = []
        total_chars = 0
        for page_index in range(document.page_count):
            text = document.load_page(page_index).get_text("text").strip()
            total_chars += len(text)
            if text:
                blocks.append(Block(text=text, page_no=page_index + 1))

        page_count = document.page_count
    finally:
        document.close()

    if page_count and total_chars / page_count < MIN_CHARS_PER_PAGE:
        raise ParseError(
            "该 PDF 没有文字层（疑似扫描件），暂不支持。"
            "请上传带文字层的 PDF，或先用 OCR 工具处理后重新上传"
        )
    if not blocks:
        raise ParseError("该 PDF 没有提取到任何文字内容")
    return blocks
