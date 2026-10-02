"""剥离 MiniMax-M3 内联的 <think> 思考过程。

实测（设计文档 7.3）：MiniMax-M3 把思考过程**内联在 content 字段里**，
不是独立的 reasoning_content；thinking={"type":"disabled"} 也关不掉它。

    content: '<think>用户问的是…</think>\n\n2'

所以后端必须在流式转发时剥掉，否则用户会在回答框里看到模型的内心独白。

**不能等全文拼完再正则**：SSE 的 token 事件是增量的，`<think>` 和 `</think>`
会被切在任意两个事件之间（极端情况 `<thi` 一个事件、`nk>` 下一个）。
所以这里是一个跨事件的增量状态机。

三种状态：
    PASSTHROUGH  尚未见到任何 think 迹象，原样转发
    MAYBE_TAG    尾巴上挂着可能是标签前缀的字符，先扣住不发
    IN_THINK     在 think 块内，全部扣住

**最危险的失败模式是没有 think 时不退出**——那会把所有正常回答都吞掉、
用户看到一片空白。PASSTHROUGH 状态因此在第一个非空白字符出现时就确定下来，
测试里有专门一条守着它。

上游换成不带 think 标签的模型（如 qwen-plus）时，这个状态机自然退化为直通，
不需要改代码。
"""

_OPEN_TAG = "<think>"
_CLOSE_TAG = "</think>"
# 标签可能被切成任意片段，扣住的尾巴最长不超过标签长度减一。
# 取两个标签里更长的那个，保证任何前缀都被扣住
_MAX_HOLD = max(len(_OPEN_TAG), len(_CLOSE_TAG)) - 1


class ThinkStripper:
    """跨事件保留状态的增量剥离器。

    典型用法：

        stripper = ThinkStripper()
        async for delta in stream:
            visible = stripper.feed(delta)
            if visible:
                yield visible
        tail = stripper.flush()
        if tail:
            yield tail
    """

    def __init__(self) -> None:
        self._in_think = False
        self._buffer = ""
        self._stripped_any = False
        # 还没输出过任何可见字符——用于判断「刚退出 think 块」要不要吃掉前导空白
        self._emitted = False

    @property
    def stripped_any(self) -> bool:
        return self._stripped_any

    def feed(self, delta: str) -> str:
        """吃进一个增量，返回可以立刻转发给前端的部分（可能为空）。"""
        if not delta:
            return ""
        self._buffer += delta
        return self._drain(final=False)

    def flush(self) -> str:
        """流结束时调用，吐出还扣在缓冲区里的尾巴。可重复调用。"""
        return self._drain(final=True)

    def _drain(self, *, final: bool) -> str:
        out: list[str] = []

        while self._buffer:
            if self._in_think:
                close_at = self._buffer.find(_CLOSE_TAG)
                if close_at >= 0:
                    self._buffer = self._buffer[close_at + len(_CLOSE_TAG) :]
                    self._in_think = False
                    continue
                # 还没见到收尾标签：保留可能构成标签前缀的尾巴，其余丢弃
                if final:
                    self._buffer = ""
                else:
                    self._buffer = self._buffer[-_MAX_HOLD:] if len(self._buffer) > _MAX_HOLD else self._buffer
                break

            open_at = self._buffer.find(_OPEN_TAG)
            if open_at >= 0:
                out.append(self._buffer[:open_at])
                self._buffer = self._buffer[open_at + len(_OPEN_TAG) :]
                self._in_think = True
                self._stripped_any = True
                continue

            # 没有完整的开标签。检查尾巴是不是它的前缀。
            # final 时不再扣住——流已经结束，没有下一个事件来证明它是什么，
            # 那它就是正文。扣下去会永远丢字（flush() 的契约就是吐出扣住的尾巴）
            hold = 0 if final else self._partial_prefix_len(self._buffer, _OPEN_TAG)
            if hold:
                out.append(self._buffer[:-hold])
                self._buffer = self._buffer[-hold:]
                break

            out.append(self._buffer)
            self._buffer = ""
            break

        text = "".join(out)
        if self._stripped_any and not self._emitted:
            # 刚剥掉思考、正文开始——吃掉紧跟其后的空行
            text = text.lstrip()
        if text:
            self._emitted = True
        return text

    @staticmethod
    def _partial_prefix_len(text: str, tag: str) -> int:
        """返回 text 末尾有多长一段是 tag 的前缀（0 表示不是）。

        例：text 以 "<thi" 结尾、tag 是 "<think>"，返回 4。
        这样 "<thi" 会被扣住等下一个事件；若下一个事件证明它不是 think，
        它会在下一次 _drain 里原样吐出（测试
        test_partial_opening_tag_is_held_then_released_when_it_is_not_think 守这条）。
        """
        max_len = min(len(text), len(tag) - 1)
        for length in range(max_len, 0, -1):
            if text.endswith(tag[:length]):
                return length
        return 0


def strip_think(text: str) -> str:
    """一次性剥离。非流式场景（日志、落库）用它，行为与流式版本一致。"""
    stripper = ThinkStripper()
    return (stripper.feed(text) + stripper.flush()).strip()
