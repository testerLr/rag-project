import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { TOKEN_KEY } from '@/api/client'
import { useAuthStore } from './auth'

vi.mock('@/api/auth', () => ({
  login: vi.fn(),
  fetchMe: vi.fn(),
}))

import * as authApi from '@/api/auth'

const mockedLogin = vi.mocked(authApi.login)
const mockedFetchMe = vi.mocked(authApi.fetchMe)

describe('认证 store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    vi.clearAllMocks()
  })

  it('初始状态未登录', () => {
    const store = useAuthStore()

    expect(store.isLoggedIn).toBe(false)
    expect(store.isAdmin).toBe(false)
  })

  it('登录成功后写入 token 和用户信息', async () => {
    mockedLogin.mockResolvedValue({ access_token: 'tok-1', token_type: 'bearer' })
    mockedFetchMe.mockResolvedValue({
      id: 'u1',
      username: 'admin',
      role: 'admin',
      is_active: true,
      created_at: '2026-01-01T00:00:00Z',
    })

    const store = useAuthStore()
    await store.login('admin', 'pw')

    expect(store.isLoggedIn).toBe(true)
    expect(store.isAdmin).toBe(true)
    expect(localStorage.getItem(TOKEN_KEY)).toBe('tok-1')
  })

  it('登出清空 token 和用户信息', async () => {
    mockedLogin.mockResolvedValue({ access_token: 'tok-1', token_type: 'bearer' })
    mockedFetchMe.mockResolvedValue({
      id: 'u1',
      username: 'admin',
      role: 'admin',
      is_active: true,
      created_at: '2026-01-01T00:00:00Z',
    })

    const store = useAuthStore()
    await store.login('admin', 'pw')
    store.logout()

    expect(store.isLoggedIn).toBe(false)
    expect(store.user).toBeNull()
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })

  it('普通用户 isAdmin 为 false', async () => {
    mockedLogin.mockResolvedValue({ access_token: 'tok-2', token_type: 'bearer' })
    mockedFetchMe.mockResolvedValue({
      id: 'u2',
      username: 'normal',
      role: 'user',
      is_active: true,
      created_at: '2026-01-01T00:00:00Z',
    })

    const store = useAuthStore()
    await store.login('normal', 'pw')

    expect(store.isLoggedIn).toBe(true)
    expect(store.isAdmin).toBe(false)
  })
})
