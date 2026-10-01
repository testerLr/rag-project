import type { DocumentItem, DocumentStatus } from '@/types'

// 后端的状态机见设计文档 6.6
const LABELS: Record<DocumentStatus, string> = {
  pending: '排队中',
  parsing: '解析中',
  chunking: '切片中',
  embedding: '嵌入中',
  ready: '已完成',
  failed: '失败',
}

const TAG_TYPES: Record<DocumentStatus, 'info' | 'primary' | 'success' | 'danger'> = {
  pending: 'info',
  parsing: 'primary',
  chunking: 'primary',
  embedding: 'primary',
  ready: 'success',
  failed: 'danger',
}

export function statusLabel(status: DocumentStatus): string {
  // 后端加了新状态而前端还没跟上时，原样显示，别渲染出 undefined
  return LABELS[status] ?? status
}

export function statusTagType(status: DocumentStatus) {
  return TAG_TYPES[status] ?? 'info'
}

export function isInFlight(status: DocumentStatus): boolean {
  return status in LABELS && status !== 'ready' && status !== 'failed'
}

export function hasInFlight(items: DocumentItem[]): boolean {
  return items.some((item) => isInFlight(item.status))
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
