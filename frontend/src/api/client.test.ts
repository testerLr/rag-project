import { beforeEach, describe, expect, it, vi } from 'vitest'

import client, { TOKEN_KEY, extractErrorMessage, setUnauthorizedHandler } from './client'

describe('客户端 token 拦截器', () => {
  beforeEach(() => {
    localStorage.clear()
    setUnauthorizedHandler(null)
  })

  it('localStorage 里有 token 时自动带上 Authorization 头', async () => {
    localStorage.setItem(TOKEN_KEY, 'fake-token')

    const config = await (client.interceptors.request as any).handlers[0].fulfilled({
      headers: {},
    })

    expect(config.headers.Authorization).toBe('Bearer fake-token')
  })

  it('没有 token 时不带 Authorization 头', async () => {
    const config = await (client.interceptors.request as any).handlers[0].fulfilled({
      headers: {},
    })

    expect(config.headers.Authorization).toBeUndefined()
  })

  it('响应 401 时清除 token 并调用注入的回调', async () => {
    localStorage.setItem(TOKEN_KEY, 'fake-token')
    const handler = vi.fn()
    setUnauthorizedHandler(handler)

    const rejected = (client.interceptors.response as any).handlers[0].rejected
    await expect(rejected({ response: { status: 401 } })).rejects.toBeDefined()

    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
    expect(handler).toHaveBeenCalledOnce()
  })
})

describe('extractErrorMessage', () => {
  it('优先使用后端返回的 detail', () => {
    const error = { isAxiosError: true, response: { data: { detail: '知识库不存在' } } }

    expect(extractErrorMessage(error)).toBe('知识库不存在')
  })

  it('没有响应时提示连不上服务器', () => {
    const error = { isAxiosError: true, response: undefined }

    expect(extractErrorMessage(error)).toBe('无法连接到服务器，请检查网络')
  })

  it('detail 为数组（FastAPI 422）时取第一项的 msg', () => {
    const error = {
      isAxiosError: true,
      response: {
        status: 422,
        data: {
          detail: [
            { msg: '名称长度不能少于 1', type: 'value_error', loc: ['body', 'name'] },
            { msg: '其他错误', type: 'value_error', loc: ['body', 'x'] },
          ],
        },
      },
    }

    expect(extractErrorMessage(error)).toBe('名称长度不能少于 1')
  })

  it('detail 为数组但首项没有 msg 时退回兜底文案', () => {
    const error = {
      isAxiosError: true,
      response: { status: 422, data: { detail: [{ loc: ['body', 'x'] }] } },
    }

    expect(extractErrorMessage(error)).toBe('请求失败，请稍后重试')
  })

  it('detail 为数组且没有响应体时仍不抛异常', () => {
    const error = { isAxiosError: true, response: { status: 500, data: {} } }

    expect(extractErrorMessage(error)).toBe('请求失败，请稍后重试')
  })
})
