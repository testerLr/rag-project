import uuid

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    kb_id: uuid.UUID
    # min_length=1 让空问题在 422 就被拦下，不进入检索
    question: str = Field(min_length=1, max_length=2000)
