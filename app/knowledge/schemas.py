import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.db.models import KnowledgeCategory, Visibility


class DocumentIngestRequest(BaseModel):
    """Payload for creating or updating a knowledge document."""

    title: str = Field(..., min_length=1, max_length=255)
    category: KnowledgeCategory
    visibility: Visibility = Visibility.PRIVATE
    content: str = Field(..., min_length=1, max_length=200_000)
    source_type: str = Field(default="manual", min_length=1, max_length=32)
    source_ref: str | None = Field(default=None, max_length=512)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title", "content")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("source_ref")
    @classmethod
    def normalize_source_ref(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class DocumentSummary(BaseModel):
    """Lightweight document view used for listings and ingestion replies."""

    id: uuid.UUID
    title: str
    category: str
    visibility: str
    source_type: str
    source_ref: str | None
    version: int
    content_length: int
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class DocumentDetail(DocumentSummary):
    """Full document view including stored text and hash."""

    content: str
    content_hash: str | None


class DocumentIngestResponse(BaseModel):
    status: Literal["created", "updated", "unchanged"]
    document: DocumentSummary
