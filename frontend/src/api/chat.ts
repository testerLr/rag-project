import { TOKEN_KEY, extractDetail, handleUnauthorized } from './client'
import type { SourceItem } from '@/types'
import { SseParser } from '@/utils/sse'

/** done 事件的载荷。字段与后端 app/services/qa.py 的 QaEvent("done", {...}) 一一对应；
 *  除 request_id 外全部可选，因为后端将来加字段时前端不该跟着崩。 */
export interface ChatDoneData {
  request_id: string
  answer: string
  hit_count: number
  top_score?: number | null
  retrieve_ms?: number
  generate_ms?: number
  rerank_degraded?: boolean
  prompt_tokens?: number | null
  completion_tokens?: number | null
  rerank_tokens?: number | null
}

export interface StreamChatHandlers {
  onSources: (sources: SourceItem[], degraded: boolean) => void
  onToken: (text: string) => void
  onDone: (data: ChatDoneData) => void
  onError: (detail: string) => void
}

/**
 * 流式提问。用 fetch + ReadableStream 而不是 EventSource：
 * EventSource 只支持 GET、不能带请求体，而 kb_id 和 question 都得在体里。
 */
export async function streamChat(
  kbId: string,
  question: string,
  handlers: StreamChatHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const token = localStorage.getItem(TOKEN_KEY)
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token !== null ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ kb_id: kbId, question }),
    signal,
  })

  if (!response.ok) {
    if (response.status === 401) {
      // fetch 不经过 axios 拦截器，得手动走同一套过期登录处理，
      // 否则只有问答页在 token 过期后卡在原地，别的页面都跳登录了
      handleUnauthorized()
      handlers.onError('登录已过期，请重新登录')
      return
    }
    // 非 2xx 时后端返回的是普通 JSON 错误，不是事件流
    const body = await response.json().catch(() => null)
    handlers.onError(
      extractDetail(body?.detail, `请求失败（HTTP ${response.status}）`),
    )
    return
  }

  const reader = response.body?.getReader()
  if (reader === undefined) {
    handlers.onError('浏览器不支持流式响应')
    return
  }

  const decoder = new TextDecoder()
  const parser = new SseParser()

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break

    for (const parsed of parser.feed(decoder.decode(value, { stream: true }))) {
      switch (parsed.event) {
        case 'sources':
          handlers.onSources(parsed.data.sources ?? [], parsed.data.degraded === true)
          break
        case 'token':
          handlers.onToken(parsed.data.text ?? '')
          break
        case 'done':
          handlers.onDone(parsed.data)
          break
        case 'error':
          handlers.onError(parsed.data.detail ?? '问答失败')
          break
      }
    }
  }
}
