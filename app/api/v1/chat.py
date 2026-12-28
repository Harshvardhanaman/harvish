import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.dependencies import AuthContext, get_current_auth
from app.core.config import get_settings
from app.db.session import get_db
from app.memory.conversations import (
    get_or_create_conversation,
    get_recent_history,
    log_chat_turn,
)
from app.rag.pipeline import ChatMode, ModelTier, answer_question

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    """Incoming user message with optional conversation_id, mode, and speed tier."""

    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None
    mode: ChatMode = ChatMode.FACTUAL
    model_tier: ModelTier = ModelTier.FAST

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
    conversation_id: uuid.UUID
    reply: str
    sources: list[SourceItem]
    grounded: bool
    role: str
    mode: str
    model_tier: str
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
    """Answer using role-filtered docs, memories, and style profiles, and log every turn."""
    settings = get_settings()
    conversation = get_or_create_conversation(
        db=db,
        auth=auth,
        conversation_id=payload.conversation_id,
        first_message=payload.message,
    )
    history = get_recent_history(db=db, conversation_id=conversation.id, limit=6)

    result = answer_question(
        db=db,
        provider=provider,
        question=payload.message,
        allowed_visibilities=auth.allowed_visibilities,
        top_k=settings.rag_top_k,
        min_similarity=settings.rag_min_similarity,
        prompt_version=settings.harvish_prompt_version,
        history=history,
        mode=payload.mode,
        model_tier=payload.model_tier,
    )
    log_chat_turn(db=db, conversation=conversation, question=payload.message, result=result)

    return ChatResponse(
        conversation_id=conversation.id,
        reply=result.reply,
        sources=[SourceItem(**src.__dict__) for src in result.sources],
        grounded=result.grounded,
        role=auth.role.value,
        mode=result.mode,
        model_tier=result.model_tier,
        provider=result.provider,
        model=result.model,
        prompt_version=result.prompt_version,
    )
