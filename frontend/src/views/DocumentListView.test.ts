import { mount } from '@vue/test-utils'
import ElementPlus, { ElTable } from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { DocumentItem } from '@/types'
import DocumentListView from './DocumentListView.vue'

vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { kbId: 'kb-1' } }),
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/api/documents', () => ({
  listDocuments: vi.fn(),
  uploadDocument: vi.fn(),
  reingestDocument: vi.fn(),
  deleteDocument: vi.fn(),
  createUrlDocument: vi.fn(),
}))

// jsdom 没有 ResizeObserver，el-table 需要它
class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
vi.stubGlobal('ResizeObserver', ResizeObserverStub)

import { listDocuments, uploadDocument } from '@/api/documents'

function doc(id: string, status: DocumentItem['status'] = 'ready'): DocumentItem {
  return {
    id,
    kb_id: 'kb-1',
    name: `${id}.pdf`,
    source_type: 'file',
    source_uri: 'x',
    mime_type: null,
    size_bytes: 10,
    status,
    progress: status === 'ready' ? 100 : 0,
    error_message: null,
    chunk_count: 1,
    token_count: 1,
    created_at: '',
    updated_at: '',
  }
}

async function mountPage(items: DocumentItem[]) {
  vi.mocked(listDocuments).mockResolvedValue(items)
  const wrapper = mount(DocumentListView, { global: { plugins: [ElementPlus] } })
  await vi.waitFor(() => expect(listDocuments).toHaveBeenCalled())
  return wrapper
}

function drop(wrapper: Awaited<ReturnType<typeof mountPage>>, files: File[]) {
  return wrapper.find('.doc-dropzone').trigger('drop', { dataTransfer: { files } })
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('DocumentListView', () => {
  it('拖入多个文件时逐个上传，顺序与拖入一致', async () => {
    vi.mocked(uploadDocument).mockResolvedValue(doc('d'))
    const wrapper = await mountPage([])

    await drop(wrapper, [new File(['a'], 'a.pdf'), new File(['b'], 'b.md')])
    await vi.waitFor(() => expect(uploadDocument).toHaveBeenCalledTimes(2))

    expect(vi.mocked(uploadDocument).mock.calls[0][1].name).toBe('a.pdf')
    expect(vi.mocked(uploadDocument).mock.calls[1][1].name).toBe('b.md')
  })

  it('上传中再拖一批会被拒绝，不会并发两批', async () => {
    // 并发两批会让 uploadEntries 被整体替换，两边的进度互相覆盖、
    // uploading 也会被前一批提前置回 false
    let resolveFirst: (value: DocumentItem) => void = () => {}
    vi.mocked(uploadDocument).mockImplementation(
      () => new Promise<DocumentItem>((resolve) => (resolveFirst = resolve)),
    )
    const wrapper = await mountPage([])

    await drop(wrapper, [new File(['a'], 'a.pdf')])
    await vi.waitFor(() => expect(uploadDocument).toHaveBeenCalledTimes(1))

    await drop(wrapper, [new File(['b'], 'b.pdf')])
    expect(uploadDocument).toHaveBeenCalledTimes(1)

    resolveFirst(doc('a'))
    await vi.waitFor(() => expect(wrapper.find('.doc-dropzone--busy').exists()).toBe(false))
  })

  it('失败的上传把原因逐条显示出来', async () => {
    vi.mocked(uploadDocument).mockRejectedValue(new Error('boom'))
    const wrapper = await mountPage([])

    await drop(wrapper, [new File(['a'], 'a.pdf')])

    await vi.waitFor(() => expect(wrapper.find('.doc-upload-row').exists()).toBe(true))
    // 失败原因来自后端的中文 detail，经 extractErrorMessage 取兜底文案
    expect(wrapper.find('.doc-upload-row .el-tag--danger').text()).toBe('失败')
  })

  it('轮询换掉 items 之后，用户的勾选还在', async () => {
    // 这条守的是 M4 复查抓到的那条 Important：每 2 秒轮询会整体替换 items，
    // Element Plus 在数据数组换引用时默认 clearSelection()，勾选会被清空——
    // 而「刚上传完还在处理时批量操作」正是这个功能存在的理由。
    // 靠的是表格上的 row-key + 选择列的 reserve-selection，删掉任一个这条就红。
    vi.useFakeTimers()
    try {
      const first = [doc('a', 'embedding'), doc('b', 'embedding')]
      const second = [doc('a', 'embedding'), doc('b', 'embedding')]
      vi.mocked(listDocuments).mockResolvedValueOnce(first).mockResolvedValue(second)

      const wrapper = mount(DocumentListView, { global: { plugins: [ElementPlus] } })
      await vi.advanceTimersByTimeAsync(0)

      // el-table 的方法没挂在泛型实例的类型上，按结构收窄一次，
      // 不用 any 也不为测试去动生产代码的接口
      const table = wrapper.findComponent(ElTable).vm as unknown as {
        toggleRowSelection: (row: unknown, selected: boolean) => void
      }
      table.toggleRowSelection(first[0], true)
      await vi.advanceTimersByTimeAsync(0)
      expect(wrapper.find('.doc-batch').exists()).toBe(true)

      // 推进到下一次轮询，服务端返回的是**全新对象**
      await vi.advanceTimersByTimeAsync(2000)
      expect(vi.mocked(listDocuments).mock.calls.length).toBeGreaterThan(1)

      expect(wrapper.find('.doc-batch').exists()).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  it('没有勾选时不显示批量操作栏', async () => {
    const wrapper = await mountPage([doc('a')])
    expect(wrapper.find('.doc-batch').exists()).toBe(false)
  })

  it('列表为空时给出空状态而不是空白表格', async () => {
    const wrapper = await mountPage([])
    await vi.waitFor(() => expect(wrapper.find('.el-table__empty-block').exists()).toBe(true))
  })
})
