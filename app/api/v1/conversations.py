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
    TrashedItemSummary,
    UnansweredQuestionItem,
)
from app.memory.service import format_remaining_retention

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
    """Owner-only: browse all active logged conversations across roles."""
    return conv_service.list_conversations(db, role=role, limit=limit)


@router.get("/unanswered", response_model=list[UnansweredQuestionItem])
def list_unanswered_questions(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[UnansweredQuestionItem]:
    """Owner-only: inspect every question Harvish could not answer from knowledge yet."""
    return conv_service.list_unanswered_questions(db, limit=limit)


@router.get("/trash", response_model=list[TrashedItemSummary])
def list_trashed_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[TrashedItemSummary]:
    """Owner-only: inspect conversations inside the 3-day Recycle Bin."""
    items = conv_service.list_trashed_conversations(db, limit=limit)
    results: list[TrashedItemSummary] = []
    for conv in items:
        if conv.deleted_at is None:
            continue
        expires_at, remaining = format_remaining_retention(conv.deleted_at)
        results.append(
            TrashedItemSummary(
                id=conv.id,
                kind="conversation",
                title=conv.title,
                meta=f"{conv.role.lower()} · {len(conv.messages)} msgs",
                deleted_at=conv.deleted_at,
                expires_at=expires_at,
                remaining_label=remaining,
            )
        )
    return results


@router.delete("/trash", status_code=204)
def empty_conversation_trash(db: Session = Depends(get_db)) -> Response:
    """Owner-only: permanently empty all trashed conversations."""
    conv_service.empty_conversation_trash(db)
    return Response(status_code=204)


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ConversationDetail:
    """Owner-only: read the full message log of an active conversation."""
    return conv_service.get_conversation_detail(db, conversation_id)


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Response:
    """Owner-only: move a conversation into the 3-day Recycle Bin."""
    conv_service.delete_conversation(db, conversation_id)
    return Response(status_code=204)


@router.post("/{conversation_id}/restore", response_model=ConversationDetail)
def restore_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ConversationDetail:
    """Owner-only: restore a conversation from the 3-day Recycle Bin."""
    conv_service.restore_conversation(db, conversation_id)
    return conv_service.get_conversation_detail(db, conversation_id)


@router.delete("/{conversation_id}/permanent", status_code=204)
def permanently_delete_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Response:
    """Owner-only: permanently erase a conversation and all its messages immediately."""
    conv_service.permanently_delete_conversation(db, conversation_id)
    return Response(status_code=204)
