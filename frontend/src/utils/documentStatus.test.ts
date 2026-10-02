import { describe, expect, it } from 'vitest'

import type { DocumentItem, DocumentStatus } from '@/types'
import {
  formatSize,
  hasInFlight,
  isInFlight,
  progressPercent,
  selectableDocuments,
  statusLabel,
  summarizeBatchResult,
  statusTagType,
} from './documentStatus'

function item(status: DocumentStatus, progress = 0): DocumentItem {
  return {
    id: '1',
    kb_id: 'k',
    name: 'a.pdf',
    source_type: 'file',
    source_uri: 'x',
    mime_type: null,
    size_bytes: 1,
    status,
    progress,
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

describe('progressPercent', () => {
  it('原样透传后端的百分比', () => {
    expect(progressPercent(item('embedding', 62))).toBe(62)
  })

  it('已完成一律是 100，哪怕后端字段是 0', () => {
    // 迁移前建的文档 progress 是 0，靠 status 兜底
    expect(progressPercent(item('ready', 0))).toBe(100)
  })

  it('越界值被夹到 0–100', () => {
    expect(progressPercent(item('parsing', 130))).toBe(100)
    expect(progressPercent(item('parsing', -5))).toBe(0)
  })

  it('失败的文档保留它失败时的进度', () => {
    // 用户要看出它卡在哪一步，而不是被清零
    expect(progressPercent(item('failed', 45))).toBe(45)
  })
})

describe('selectableDocuments', () => {
  it('过滤掉正在处理的文档，其余原样保留', () => {
    const rows = [
      item('ready'),
      item('parsing'),
      item('failed'),
      item('embedding'),
      item('pending'),
    ]
    // pending 也是中间态（排队中），一样不能重试
    expect(selectableDocuments(rows).map((r) => r.status)).toEqual(['ready', 'failed'])
  })

  it('全部在处理中时返回空——调用方据此置灰按钮', () => {
    expect(selectableDocuments([item('parsing'), item('chunking')])).toEqual([])
  })
})

describe('summarizeBatchResult', () => {
  it('全成功时只说成功数', () => {
    expect(summarizeBatchResult('已重新提交', 3, [])).toEqual({
      ok: true,
      message: '已重新提交 3 个文档',
    })
  })

  it('部分失败时把失败的那几条点名', () => {
    const result = summarizeBatchResult('已删除', 3, ['a.pdf：文件不存在', 'b.pdf：权限不足'])
    expect(result.ok).toBe(false)
    expect(result.message).toContain('1 个成功')
    expect(result.message).toContain('2 个失败')
    expect(result.message).toContain('a.pdf')
    expect(result.message).toContain('b.pdf')
  })

  it('全部失败时成功数是 0，且仍然列出原因', () => {
    const result = summarizeBatchResult('已删除', 1, ['a.pdf：权限不足'])
    expect(result.message).toContain('0 个成功')
    expect(result.message).toContain('权限不足')
  })
})
