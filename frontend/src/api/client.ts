import axios from 'axios'

export const TOKEN_KEY = 'rag_access_token'

/** 401 时的回调。由 main.ts 注入，避免 client 直接依赖 router 造成循环导入。 */
let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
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
    const detail = error.response?.data?.detail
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
    if (!error.response) {
      return '无法连接到服务器，请检查网络'
    }
  }
  return '请求失败，请稍后重试'
}

export default client
