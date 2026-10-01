"""解析层与切片层之间的契约。

只要解析器吐出 `list[Block]`，下游（切片、嵌入、入库）一行都不用改。
换 PDF 解析器（比如日后加回 Docling）只需要新增一个模块。
"""

from dataclasses import dataclass


class ParseError(Exception):
    """解析失败。

    message **必须是中文人话**——它会原样写进 `documents.error_message`
    并由前端直接展示给用户。"unsupported codec" 这种对用户毫无意义。
    """


@dataclass(frozen=True)
class Block:
    """一段有序的正文。

    text: 正文
    page_no: PDF 页码，从 1 开始；其它格式为 None
    heading_path: 当前所处的标题路径，如 "部署手册 / 3.2 配置说明"；
                  空字符串表示不在任何标题下
    """

    text: str
    page_no: int | None = None
    heading_path: str = ""
