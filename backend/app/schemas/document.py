import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentUrlCreate(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    # 不填就用 URL 本身当展示名
    name: str | None = Field(default=None, max_length=255)


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kb_id: uuid.UUID
    name: str
    source_type: str
    source_uri: str
    mime_type: str | None
    size_bytes: int
    status: str
    progress: int
    error_message: str | None
    chunk_count: int
    token_count: int
    created_at: datetime
    updated_at: datetime
