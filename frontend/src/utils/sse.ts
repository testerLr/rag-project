export interface SseEvent {
  event: string
  data: any
}

/** 解析单个 SSE 帧（两个换行之间的一段）。空心跳或非 JSON 返回 null。 */
export function parseSseBlock(block: string): SseEvent | null {
  const lines = block.split('\n')
  let event: string | null = null
  let dataLine: string | null = null

  for (const line of lines) {
    // 以 ':' 开头是注释（心跳），跳过
    if (line.startsWith(':')) continue
    if (line.startsWith('event: ')) event = line.slice('event: '.length)
    else if (line.startsWith('data: ')) dataLine = line.slice('data: '.length)
  }

  if (event === null || dataLine === null) return null

  try {
    return { event, data: JSON.parse(dataLine) }
  } catch {
    // 半截 JSON 不该让整个流挂掉
    return null
  }
}

/**
 * 增量 SSE 解析器。
 *
 * 网络分块与 SSE 帧边界无关：一帧可能被切在任意字节上，一次 read
 * 也可能带回好几帧。所以必须缓冲，只在见到空行时才产出。
 */
export class SseParser {
  private buffer = ''

  feed(chunk: string): SseEvent[] {
    this.buffer += chunk
    const events: SseEvent[] = []

    let separator = this.buffer.indexOf('\n\n')
    while (separator !== -1) {
      const block = this.buffer.slice(0, separator)
      this.buffer = this.buffer.slice(separator + 2)

      const parsed = parseSseBlock(block)
      if (parsed !== null) events.push(parsed)

      separator = this.buffer.indexOf('\n\n')
    }

    return events
  }
}
