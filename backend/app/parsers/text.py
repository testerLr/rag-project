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
    # 栈里同时记层级，否则「首段就是 ## A → ## B」无法判断「A」该不该弹。
    # 原版 `headings: list[str]` 加上 `del headings[level - 1:]` 在缺 level-1 锚点时
    # 会留下 "A / B" 错误结果。
    headings: list[tuple[int, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        joined = "\n".join(buffer).strip()
        if joined:
            path = " / ".join(text for _, text in headings)
            blocks.append(Block(text=joined, heading_path=path))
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
        while headings and headings[-1][0] >= level:
            headings.pop()
        headings.append((level, match.group(2).strip()))

    flush()
    return blocks
