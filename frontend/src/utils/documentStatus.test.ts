import { describe, expect, it } from 'vitest'

import type { DocumentItem, DocumentStatus } from '@/types'
import {
  formatSize,
  hasInFlight,
  isInFlight,
  statusLabel,
  statusTagType,
} from './documentStatus'

function item(status: DocumentStatus): DocumentItem {
  return {
    id: '1',
    kb_id: 'k',
    name: 'a.pdf',
    source_type: 'file',
    source_uri: 'x',
    mime_type: null,
    size_bytes: 1,
    status,
    error_message: null,
    chunk_count: 0,
    token_count: 0,
    created_at: '',
    updated_at: '',
  }
}

describe('documentStatus', () => {
  it('中间态有中文文案', () => {
    expect(statusLabel('parsing')).toBe('解析中')
    expect(statusLabel('embedding')).toBe('嵌入中')
    expect(statusLabel('ready')).toBe('已完成')
  })

  it('unknown 状态原样返回，不显示 undefined', () => {
    expect(statusLabel('whatever' as DocumentStatus)).toBe('whatever')
  })

  it('只有中间态算在跑', () => {
    expect(isInFlight('pending')).toBe(true)
    expect(isInFlight('embedding')).toBe(true)
    expect(isInFlight('ready')).toBe(false)
    // failed 是终态，轮询必须停下来，否则失败文档会让人一直等
    expect(isInFlight('failed')).toBe(false)
  })

  it('任一文档在跑就要继续轮询', () => {
    expect(hasInFlight([item('ready'), item('chunking')])).toBe(true)
    expect(hasInFlight([item('ready'), item('failed')])).toBe(false)
    expect(hasInFlight([])).toBe(false)
  })

  it('失败用红色标签', () => {
    expect(statusTagType('failed')).toBe('danger')
    expect(statusTagType('ready')).toBe('success')
  })

  it('格式化文件大小', () => {
    expect(formatSize(512)).toBe('512 B')
    expect(formatSize(2048)).toBe('2.0 KB')
    expect(formatSize(5 * 1024 * 1024)).toBe('5.0 MB')
  })
})
