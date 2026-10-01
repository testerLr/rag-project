import client from './client'
import type {
  KnowledgeBase,
  KnowledgeBaseCreatePayload,
  KnowledgeBaseUpdatePayload,
} from '@/types'

export async function listKnowledgeBases(): Promise<KnowledgeBase[]> {
  const { data } = await client.get<KnowledgeBase[]>('/kbs')
  return data
}

export async function createKnowledgeBase(
  payload: KnowledgeBaseCreatePayload,
): Promise<KnowledgeBase> {
  const { data } = await client.post<KnowledgeBase>('/kbs', payload)
  return data
}

export async function updateKnowledgeBase(
  id: string,
  payload: KnowledgeBaseUpdatePayload,
): Promise<KnowledgeBase> {
  const { data } = await client.patch<KnowledgeBase>(`/kbs/${id}`, payload)
  return data
}

export async function deleteKnowledgeBase(id: string): Promise<void> {
  await client.delete(`/kbs/${id}`)
}
