"""对话客户端（MiniMax，OpenAI 兼容协议）。

和嵌入是**两家厂商**（设计文档 13 节）：对话走 MiniMax，嵌入和重排走阿里云百炼。
所以 base_url 和 key 必须来自 `LLM_*` 那一套，复用 `EMBEDDING_*` 会直接 401。

**SDK 级重试必须关掉**：流式请求重试会让已经吐给前端的 token 重复出现，
用户看到半句话被说两遍。重试发生在更高的层次（问答编排决定要不要整条重来），
不在这一层。

`last_usage` 从最后一个 chunk 里取——OpenAI 兼容协议要求
`stream_options={"include_usage": True}` 才会在末尾带一个 usage-only 事件。
厂商不支持时它是 None，不能因此让问答失败。
"""

import logging
from collections.abc import AsyncIterator

from openai import AsyncOpenAI

from app.config import settings
from app.logging_setup import log_event


class ChatError(Exception):
    """对话失败。message 必须是中文人话，会随 SSE 的 error 事件发给前端。"""


class ChatClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 300.0,
    ) -> None:
        self._api_key = api_key if api_key is not None else settings.llm_api_key
        self._model = model or settings.llm_model
        self._client = AsyncOpenAI(
            base_url=base_url or settings.llm_base_url,
            api_key=self._api_key or "not-configured",
            # 见模块文档：流式重试会让 token 重复
            max_retries=0,
            timeout=timeout,
        )
        self.last_usage: dict[str, int] | None = None

    @property
    def model(self) -> str:
        """当前模型名。问答编排要把它记进日志——写死 string 会让换模型后日志撒谎。"""
        return self._model

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        """逐段产出正文增量。**不在这里剥 <think>**——那是调用方的事
        （app/services/think_filter.py），这样这个客户端对模型无感知。"""
        if not self._api_key:
            raise ChatError("对话模型 API Key 未配置。这是服务端配置问题，请联系管理员")

        kwargs: dict = {
            "model": self._model,
            "messages": messages,
            "stream": True,
        }
        if temperature is not None:
            kwargs["temperature"] = temperature

        self.last_usage = None

        try:
            stream = await self._client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001  SDK 异常层级不稳定
            raise ChatError(f"对话模型调用失败：{exc}") from exc

        try:
            async for chunk in stream:
                usage = getattr(chunk, "usage", None)
                if usage is not None:
                    self.last_usage = {
                        "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                        "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
                    }

                if not getattr(chunk, "choices", None):
                    # usage-only 事件没有 choices
                    continue
                content = chunk.choices[0].delta.content
                if content:
                    yield content
        except Exception as exc:  # noqa: BLE001
            # 中途断流：已经吐出去的 token 前端已经渲染了，
            # 这里只能把错误报上去，让前端保留已收到的文本并提示
            log_event("chat_stream_failed", level=logging.ERROR, error=str(exc))
            raise ChatError(f"生成回答时连接中断：{exc}") from exc


def build_chat_client() -> ChatClient:
    return ChatClient()
