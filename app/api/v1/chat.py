from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider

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


class ChatResponse(BaseModel):
    reply: str
    provider: str
    model: str


@router.post("/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    provider: AIProvider = Depends(get_ai_provider),
) -> ChatResponse:
    """Basic AI chat endpoint (RAG and Harvish persona come in Phases 6-9)."""
    reply = provider.generate(payload.message)
    return ChatResponse(
        reply=reply,
        provider=provider.provider_name,
        model=provider.model_name,
    )
