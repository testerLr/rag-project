import client from './client'
import type { DocumentItem, DocumentUrlPayload } from '@/types'

export async function listDocuments(kbId: string): Promise<DocumentItem[]> {
  const { data } = await client.get<DocumentItem[]>(`/kbs/${kbId}/documents`)
  return data
}

export async function getDocument(id: string): Promise<DocumentItem> {
  const { data } = await client.get<DocumentItem>(`/documents/${id}`)
  return data
}

export async function uploadDocument(kbId: string, file: File): Promise<DocumentItem> {
  const form = new FormData()
  form.append('file', file)
  // 不手动设 Content-Type：axios 需要自己补 multipart 的 boundary
  const { data } = await client.post<DocumentItem>(`/kbs/${kbId}/documents`, form)
  return data
}

export async function createUrlDocument(
  kbId: string,
  payload: DocumentUrlPayload,
): Promise<DocumentItem> {
  const { data } = await client.post<DocumentItem>(`/kbs/${kbId}/documents/url`, payload)
  return data
}

export async function reingestDocument(id: string): Promise<DocumentItem> {
  const { data } = await client.post<DocumentItem>(`/documents/${id}/reingest`)
  return data
}

export async function deleteDocument(id: string): Promise<void> {
  await client.delete(`/documents/${id}`)
}
