export type UserRole = 'admin' | 'user'

export interface UserInfo {
  id: string
  username: string
  role: UserRole
  is_active: boolean
  created_at: string
}

export interface TokenResponse {
  access_token: string
  token_type: string
}

export interface KnowledgeBase {
  id: string
  name: string
  description: string | null
  embedding_model: string
  embedding_dim: number
  created_by: string
  created_at: string
}

export interface KnowledgeBaseCreatePayload {
  name: string
  description?: string | null
}

export interface KnowledgeBaseUpdatePayload {
  name?: string
  description?: string | null
}

export type DocumentStatus =
  | 'pending'
  | 'parsing'
  | 'chunking'
  | 'embedding'
  | 'ready'
  | 'failed'

export type DocumentSourceType = 'file' | 'url'

export interface DocumentItem {
  id: string
  kb_id: string
  name: string
  source_type: DocumentSourceType
  source_uri: string
  mime_type: string | null
  size_bytes: number
  status: DocumentStatus
  progress: number
  error_message: string | null
  chunk_count: number
  token_count: number
  created_at: string
  updated_at: string
}

export interface DocumentUrlPayload {
  url: string
  name?: string | null
}

export interface SourceItem {
  index: number
  chunk_id: string
  document_id: string
  document_name: string
  page_no: number | null
  heading_path: string | null
  content: string
  similarity: number
  rerank_score: number | null
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  sources: SourceItem[]
  streaming: boolean
  error: string | null
  requestId: string | null
}

export interface UserCreatePayload {
  username: string
  password: string
  role: UserRole
}

/** 全部可选，只发要改的字段。后端按「键是否存在」判断意图，
 *  显式的 null 对 role / is_active 这类 NOT NULL 列无意义，别发。 */
export interface UserUpdatePayload {
  password?: string
  role?: UserRole
  is_active?: boolean
}
