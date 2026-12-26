import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.auth.dependencies import require_owner
from app.db.models import UserRole
from app.db.session import get_db
from app.memory import conversations as conv_service
from app.memory.schemas import (
    ConversationDetail,
    ConversationSummary,
    UnansweredQuestionItem,
)

router = APIRouter(
    prefix="/conversations",
    tags=["conversations"],
    dependencies=[Depends(require_owner)],
)


@router.get("", response_model=list[ConversationSummary])
def list_conversations(
    role: UserRole | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[ConversationSummary]:
    """Owner-only: browse all logged conversations across PUBLIC, FRIEND, and OWNER."""
    return conv_service.list_conversations(db, role=role, limit=limit)


@router.get("/unanswered", response_model=list[UnansweredQuestionItem])
def list_unanswered_questions(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[UnansweredQuestionItem]:
    """Owner-only: inspect every question Harvish could not answer from knowledge yet."""
    return conv_service.list_unanswered_questions(db, limit=limit)


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ConversationDetail:
    """Owner-only: read the full message log of a single conversation."""
    return conv_service.get_conversation_detail(db, conversation_id)


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Response:
    """Owner-only: delete a logged conversation and all of its messages."""
    conv_service.delete_conversation(db, conversation_id)
    return Response(status_code=204)
