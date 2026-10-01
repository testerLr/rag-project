"""扩展名 → 解析器的注册表。

设计文档 6.2：统一输出有序的 Block 列表。新增格式只要在这里注册一行。
"""

from collections.abc import Callable
from pathlib import PurePosixPath

from app.parsers.base import Block, ParseError
from app.parsers.docx import parse_docx
from app.parsers.pdf import parse_pdf
from app.parsers.text import parse_text

Parser = Callable[[bytes], list[Block]]

_BY_EXTENSION: dict[str, Parser] = {
    ".txt": parse_text,
    ".md": parse_text,
    ".markdown": parse_text,
    ".docx": parse_docx,
    ".pdf": parse_pdf,
}


def parser_for(filename: str) -> Parser:
    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    parser = _BY_EXTENSION.get(extension)
    if parser is not None:
        return parser

    # .doc 在上传白名单里，但 python-docx 读不了它，也没有别的纯 Python 方案。
    # 与其在 worker 里报一句看不懂的错，不如直接告诉用户怎么办
    if extension == ".doc":
        raise ParseError("不支持 .doc 旧格式，请用 Word 另存为 .docx 后重新上传")
    raise ParseError(f"不支持的文件格式：{extension or '未知'}")
