from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.dependencies import AuthContext, get_current_auth
from app.core.config import get_settings
from app.db.session import get_db
from app.rag.pipeline import answer_question

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    """Incoming user message with a hard length cap to protect API quota."""

    message: str = Field(..., min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def strip_and_validate(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be blank.")
        return cleaned


class SourceItem(BaseModel):
    """User-friendly citation label (never exposes internal database IDs)."""

    label: str
    category: str
    title: str


class ChatResponse(BaseModel):
    reply: str
    sources: list[SourceItem]
    grounded: bool
    role: str
    provider: str
    model: str
    prompt_version: str


@router.post("/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> ChatResponse:
    """Answer questions using role-filtered SQL RAG and Harvish's versioned persona."""
    settings = get_settings()
    result = answer_question(
        db=db,
        provider=provider,
        question=payload.message,
        # Enforced inside PostgreSQL BEFORE any chunk ever reaches the LLM.
        allowed_visibilities=auth.allowed_visibilities,
        top_k=settings.rag_top_k,
        min_similarity=settings.rag_min_similarity,
        prompt_version=settings.harvish_prompt_version,
    )
    return ChatResponse(
        reply=result.reply,
        sources=[SourceItem(**src.__dict__) for src in result.sources],
        grounded=result.grounded,
        role=auth.role.value,
        provider=result.provider,
        model=result.model,
        prompt_version=result.prompt_version,
    )
