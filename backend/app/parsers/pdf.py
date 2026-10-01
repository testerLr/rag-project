"""PDF 解析。Task 7 实现。"""

from app.parsers.base import Block, ParseError


def parse_pdf(data: bytes) -> list[Block]:
    raise ParseError("PDF 解析尚未实现")
