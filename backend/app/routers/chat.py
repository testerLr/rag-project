"""流式问答接口。

SSE 而不是 WebSocket：问答是单向流（服务端推、客户端听完），
SSE 更简单、能复用现有的 JWT 鉴权头、断线由浏览器自己重连。

**用 POST 而非 EventSource**：浏览器的 EventSource 只支持 GET、
不能带请求体，而 kb_id 和 question 都得在体里。前端因此用
fetch + ReadableStream 手工消费（见 frontend/src/utils/sse.ts）。
"""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import CurrentUser
from app.logging_setup import log_event
from app.models import KnowledgeBase
from app.providers import get_chat_client, get_reranker, get_vector_store
from app.schemas.chat import ChatRequest
from app.services.chat import ChatClient
from app.services.qa import QaDeps, answer_stream
from app.services.rerank import Reranker
from app.services.vector_store import VectorStore

router = APIRouter()


def _sse(event: str, data: dict) -> str:
    """一条 SSE 帧。

    `ensure_ascii=False` 让中文原样出现在帧里，不转成 \\uXXXX——
    链路两端都是 UTF-8，转义只会让抓包排查时读不懂。
    """
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    vectors: Annotated[VectorStore, Depends(get_vector_store)],
    reranker: Annotated[Reranker, Depends(get_reranker)],
    chat_client: Annotated[ChatClient, Depends(get_chat_client)],
) -> StreamingResponse:
    # 知识库不存在要在开始流之前就报 404——一旦开始推 SSE，
    # HTTP 状态码已经发出去了，只能靠 error 事件补救
    kb = await session.get(KnowledgeBase, payload.kb_id)
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")
    # 这个 session 是 yield 依赖，而 FastAPI 要等**整个响应体**发完才 teardown——
    # 对这个流来说就是等几分钟（ChatClient 的 timeout 是 300s）。`session.get()`
    # 顺带开了事务，会一直攥着池连接不放：问 15 次就把默认池（5 + 10 溢出）耗干，
    # 登录、知识库列表这些接口跟着一起卡死。
    # 查询已经做完、且没有未提交的写，立刻还回去。
    await session.close()

    deps = QaDeps(vectors=vectors, reranker=reranker, chat=chat_client)

    async def _generate() -> AsyncIterator[str]:
        try:
            async for event in answer_stream(
                kb_id=payload.kb_id, question=payload.question, user_id=user.id, deps=deps
            ):
                yield _sse(event.type, event.data)
        except asyncio.CancelledError:
            # 客户端断开（关页面 / 点「停止」）：Starlette 会取消这个生成器，
            # 取消会一路传播进 answer_stream 里那个 `async for ... in chat.stream()`，
            # OpenAI 客户端的流式连接随之关闭，上游停止生成——不会一直烧 token。
            # 记一笔是为了能确认它真的发生了，而不是只能靠推理
            log_event(
                "chat_client_disconnected",
                kb_id=str(payload.kb_id),
                user_id=str(user.id),
                note="客户端断开，已停止生成",
            )
            raise
        except Exception as exc:  # noqa: BLE001  流已经开了，只能报 error 事件
            log_event("chat_stream_crashed", level=logging.ERROR, error=str(exc))
            yield _sse("error", {"detail": "问答服务暂时不可用，请稍后重试"})

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={
            # 这三条禁掉中间层缓冲，否则流式会被攒成一坨一次性吐出
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
