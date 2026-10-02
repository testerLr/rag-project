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

/**
 * 进度条百分比。**不做平滑、不编造中间值**——后端只在嵌入阶段逐批推进，
 * 其余阶段是台阶式跳动，如实透出即可。
 */
export function progressPercent(item: DocumentItem): number {
  // 完成即 100：迁移前建的文档 progress 是 0，不能因此显示成「已完成 0%」
  if (item.status === 'ready') return 100
  return Math.min(100, Math.max(0, item.progress))
}

/**
 * 从勾选的行里挑出**可以操作**的那些。
 *
 * 正在处理的文档不能重新摄取（后端 409），所以批量操作前必须过滤。
 * 放在这里而不是组件里，是为了让「哪些能操作」这条规则可测——
 * 它是批量功能的核心语义。
 */
export function selectableDocuments(rows: DocumentItem[]): DocumentItem[] {
  return rows.filter((row) => !isInFlight(row.status))
}

export interface BatchOutcome {
  ok: boolean
  message: string
}

/**
 * 批量操作的结果 → 一句给用户看的话。
 *
 * **部分成功必须点名失败的那几条**：一把 `Promise.all` 炸掉之后只说「操作失败」，
 * 用户不知道是哪几个没成，只能一个个重试。
 *
 * 返回 `ok` 让调用方决定用 ElMessage.success 还是 .warning——
 * 全成功是绿色、有失败是黄色，这个区分本身就是信息。
 */
export function summarizeBatchResult(
  action: string,
  total: number,
  failures: string[],
): BatchOutcome {
  const succeeded = total - failures.length
  if (failures.length === 0) {
    return { ok: true, message: `${action} ${succeeded} 个文档` }
  }
  return {
    ok: false,
    message: `${succeeded} 个成功，${failures.length} 个失败：${failures.join('；')}`,
  }
}
