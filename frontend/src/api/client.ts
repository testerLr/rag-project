import axios from 'axios'

export const TOKEN_KEY = 'rag_access_token'

/** 401 时的回调。由 main.ts 注入，避免 client 直接依赖 router 造成循环导入。 */
let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

/**
 * 清 token 并通知跳登录。
 *
 * 走 fetch 的请求（SSE 那条，见 api/chat.ts）不经过下面的 axios 拦截器，
 * 需要自己调这个——否则登录过期后只有问答页卡在原地，别的页面都跳登录。
 */
export function handleUnauthorized(): void {
  localStorage.removeItem(TOKEN_KEY)
  unauthorizedHandler?.()
}

/**
 * 后端错误体里的 `detail` → 中文提示。
 *
 * `extractErrorMessage` 的底层实现，单独导出是给不走 axios 的 fetch 调用方复用
 * ——错误文案的规则（含 FastAPI 422 的数组形状）只应该有一份。
 */
export function extractDetail(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail.length > 0) {
    return detail
  }
  // FastAPI 的 422 校验错误把 detail 返回成数组：[{ msg, type, loc }, ...]。
  // 取第一项的 msg 作为提示，否则会丢掉具体原因、退化成兜底文案。
  if (Array.isArray(detail)) {
    const first = detail[0]
    if (first && typeof first.msg === 'string' && first.msg.length > 0) {
      return first.msg
    }
  }
  return fallback
}

const client = axios.create({
  baseURL: '/api',
  timeout: 30000,
})

client.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_KEY)
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

client.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem(TOKEN_KEY)
      unauthorizedHandler?.()
    }
    return Promise.reject(error)
  },
)

/** 从 axios 错误里取出后端返回的中文提示，取不到时给一个兜底文案。 */
export function extractErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const message = extractDetail(error.response?.data?.detail, '')
    if (message.length > 0) {
      return message
    }
    if (!error.response) {
      return '无法连接到服务器，请检查网络'
    }
  }
  return '请求失败，请稍后重试'
}

export default client
