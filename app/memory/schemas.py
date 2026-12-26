import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.db.models import MemoryType, Visibility


class MemoryCreateRequest(BaseModel):
    """Owner payload for creating a verified long-term memory."""

    title: str = Field(..., min_length=1, max_length=200)
    memory_type: MemoryType = MemoryType.FACT
    visibility: Visibility = Visibility.PRIVATE
    content: str = Field(..., min_length=1, max_length=5000)

    @field_validator("title", "content")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned


class MemoryUpdateRequest(BaseModel):
    """Partial update payload for editing or pausing a stored memory."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    memory_type: MemoryType | None = None
    visibility: Visibility | None = None
    content: str | None = Field(default=None, min_length=1, max_length=5000)
    is_active: bool | None = None

    @field_validator("title", "content")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned


class MemoryResponse(BaseModel):
    id: uuid.UUID
    title: str
    memory_type: str
    visibility: str
    content: str
    is_active: bool
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ConversationMessageItem(BaseModel):
    id: uuid.UUID
    sequence_number: int
    sender: str
    content: str
    grounded: bool | None
    prompt_version: str | None
    sources: list[dict[str, Any]]
    created_at: datetime


class ConversationSummary(BaseModel):
    id: uuid.UUID
    role: str
    subject: str
    title: str
    message_count: int
    unanswered_count: int
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ConversationDetail(BaseModel):
    id: uuid.UUID
    role: str
    subject: str
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[ConversationMessageItem]


class UnansweredQuestionItem(BaseModel):
    """Knowledge gap entry showing a question Harvish could not ground yet."""

    conversation_id: uuid.UUID
    role: str
    subject: str
    question: str
    reply: str
    asked_at: datetime


class TrashedItemSummary(BaseModel):
    """Unified 3-day Recycle Bin entry for either a chat or a memory."""

    id: uuid.UUID
    kind: Literal["conversation", "memory"]
    title: str
    meta: str
    deleted_at: datetime
    expires_at: datetime
    remaining_label: str
