import { beforeEach, describe, expect, it, vi } from 'vitest'

import client from './client'
import {
  createUrlDocument,
  deleteDocument,
  getDocument,
  listDocuments,
  reingestDocument,
  uploadDocument,
} from './documents'

vi.mock('./client', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))

const mocked = vi.mocked(client)

beforeEach(() => {
  vi.clearAllMocks()
})

describe('documents api', () => {
  it('列表走知识库子路径', async () => {
    mocked.get.mockResolvedValue({ data: [] })
    await listDocuments('kb-1')
    expect(mocked.get).toHaveBeenCalledWith('/kbs/kb-1/documents')
  })

  it('单文档走顶层路径', async () => {
    mocked.get.mockResolvedValue({ data: { id: 'd1' } })
    await getDocument('d1')
    expect(mocked.get).toHaveBeenCalledWith('/documents/d1')
  })

  it('上传用 FormData 且不手动设 Content-Type', async () => {
    mocked.post.mockResolvedValue({ data: { id: 'd1' } })
    const file = new File(['内容'], '手册.pdf', { type: 'application/pdf' })

    await uploadDocument('kb-1', file)

    const [url, body] = mocked.post.mock.calls[0]
    expect(url).toBe('/kbs/kb-1/documents')
    expect(body).toBeInstanceOf(FormData)
    // 手动设死 multipart/form-data 会丢掉 boundary，后端解析不出文件
    expect(mocked.post.mock.calls[0]).toHaveLength(2)
    expect((body as FormData).get('file')).toBe(file)
  })

  it('URL 登记把 payload 原样发出去', async () => {
    mocked.post.mockResolvedValue({ data: { id: 'd1' } })
    await createUrlDocument('kb-1', { url: 'https://example.com', name: '示例' })
    expect(mocked.post).toHaveBeenCalledWith('/kbs/kb-1/documents/url', {
      url: 'https://example.com',
      name: '示例',
    })
  })

  it('重新摄取走 POST', async () => {
    mocked.post.mockResolvedValue({ data: { id: 'd1' } })
    await reingestDocument('d1')
    expect(mocked.post).toHaveBeenCalledWith('/documents/d1/reingest')
  })

  it('删除走 DELETE', async () => {
    mocked.delete.mockResolvedValue({ data: undefined })
    await deleteDocument('d1')
    expect(mocked.delete).toHaveBeenCalledWith('/documents/d1')
  })
})
