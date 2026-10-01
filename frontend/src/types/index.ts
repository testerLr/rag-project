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
