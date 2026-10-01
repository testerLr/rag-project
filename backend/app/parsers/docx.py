"""DOCX 解析。Task 6 实现。"""

from app.parsers.base import Block, ParseError


def parse_docx(data: bytes) -> list[Block]:
    raise ParseError("DOCX 解析尚未实现")
