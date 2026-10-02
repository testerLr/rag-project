import { describe, expect, it } from 'vitest'

import { SseParser, parseSseBlock } from './sse'

describe('parseSseBlock', () => {
  it('解析 event 与 data', () => {
    expect(parseSseBlock('event: token\ndata: {"text":"甲"}')).toEqual({
      event: 'token',
      data: { text: '甲' },
    })
  })

  it('保留中文，不做 \\u 转义', () => {
    const parsed = parseSseBlock('event: token\ndata: {"text":"你好，世界"}')
    expect(parsed?.data.text).toBe('你好，世界')
  })

  it('非 JSON 的 data 返回 null 而不是抛错', () => {
    expect(parseSseBlock('event: token\ndata: 不是json')).toBeNull()
  })

  it('缺少 event 名返回 null', () => {
    expect(parseSseBlock('data: {"a":1}')).toBeNull()
  })

  it('空块返回 null', () => {
    expect(parseSseBlock('   ')).toBeNull()
  })
})

describe('SseParser', () => {
  it('按空行切分完整帧', () => {
    const parser = new SseParser()
    const events = parser.feed('event: sources\ndata: {"sources":[]}\n\nevent: done\ndata: {}\n\n')
    expect(events.map((e) => e.event)).toEqual(['sources', 'done'])
  })

  it('半截帧留在缓冲区，等下一块补齐', () => {
    const parser = new SseParser()
    expect(parser.feed('event: tok')).toEqual([])
    expect(parser.feed('en\ndata: {"text":"甲"}\n')).toEqual([])
    expect(parser.feed('\n')).toEqual([{ event: 'token', data: { text: '甲' } }])
  })

  it('一次 feed 里跨多个帧', () => {
    const parser = new SseParser()
    const events = parser.feed(
      'event: token\ndata: {"text":"甲"}\n\nevent: token\ndata: {"text":"乙"}\n\n',
    )
    expect(events.map((e) => e.data.text)).toEqual(['甲', '乙'])
  })

  it('过滤心跳注释帧', () => {
    const parser = new SseParser()
    const events = parser.feed(': keepalive\n\nevent: done\ndata: {}\n\n')
    expect(events.map((e) => e.event)).toEqual(['done'])
  })
})
