import client from './client'
import type { UserCreatePayload, UserInfo, UserUpdatePayload } from '@/types'

export async function listUsers(): Promise<UserInfo[]> {
  const { data } = await client.get<UserInfo[]>('/users')
  return data
}

export async function createUser(payload: UserCreatePayload): Promise<UserInfo> {
  const { data } = await client.post<UserInfo>('/users', payload)
  return data
}

export async function updateUser(id: string, payload: UserUpdatePayload): Promise<UserInfo> {
  const { data } = await client.patch<UserInfo>(`/users/${id}`, payload)
  return data
}
