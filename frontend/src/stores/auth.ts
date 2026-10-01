import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import * as authApi from '@/api/auth'
import { TOKEN_KEY } from '@/api/client'
import type { UserInfo } from '@/types'

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem(TOKEN_KEY))
  const user = ref<UserInfo | null>(null)

  const isLoggedIn = computed(() => token.value !== null)
  const isAdmin = computed(() => user.value?.role === 'admin')

  function setToken(value: string | null): void {
    token.value = value
    if (value === null) {
      localStorage.removeItem(TOKEN_KEY)
    } else {
      localStorage.setItem(TOKEN_KEY, value)
    }
  }

  async function login(username: string, password: string): Promise<void> {
    const response = await authApi.login(username, password)
    setToken(response.access_token)
    user.value = await authApi.fetchMe()
  }

  async function fetchMe(): Promise<UserInfo> {
    user.value = await authApi.fetchMe()
    return user.value
  }

  function logout(): void {
    setToken(null)
    user.value = null
  }

  return { token, user, isLoggedIn, isAdmin, login, fetchMe, logout }
})
