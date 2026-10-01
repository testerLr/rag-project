"""纯文本与 Markdown。

两者共用一个实现：纯文本没有标题语法，解析结果自然退化成整篇一个 block，
不会猜错。
"""

import re

from app.parsers.base import Block

# ATX 标题：行首 1~6 个 # 加空格
_ATX_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def parse_text(data: bytes) -> list[Block]:
    # errors="replace" 而不是抛异常：用户传一个 GBK 编码的 txt 是常事，
    # 出几个乱码远好过整个任务失败
    text = data.decode("utf-8", errors="replace")

    blocks: list[Block] = []
    headings: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        joined = "\n".join(buffer).strip()
        if joined:
            blocks.append(Block(text=joined, heading_path=" / ".join(headings)))
        buffer.clear()

    for line in text.splitlines():
        match = _ATX_HEADING.match(line.strip())
        if match is None:
            buffer.append(line)
            continue

        # 标题之前的内容属于上一个标题，先结掉
        flush()
        level = len(match.group(1))
        # 同级或更深的标题一律弹掉，否则 "## A" 后面的 "## B" 会变成 "A / B"
        del headings[level - 1 :]
        headings.append(match.group(2).strip())

    flush()
    return blocks
