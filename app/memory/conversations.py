import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.auth.dependencies import AuthContext
from app.core.errors import AppError
from app.db.models import Conversation, ConversationMessage, UserRole
from app.memory.schemas import (
    ConversationDetail,
    ConversationMessageItem,
    ConversationSummary,
    UnansweredQuestionItem,
)
from app.memory.service import TRASH_RETENTION_DAYS, as_utc
from app.rag.pipeline import RAGResult

MAX_TITLE_LENGTH = 80


def _make_title(first_message: str) -> str:
    single_line = " ".join(first_message.split())
    if len(single_line) <= MAX_TITLE_LENGTH:
        return single_line
    return f"{single_line[: MAX_TITLE_LENGTH - 3].rstrip()}..."


def _to_summary(conv: Conversation) -> ConversationSummary:
    unanswered = sum(
        1 for msg in conv.messages if msg.sender == "assistant" and msg.grounded is False
    )
    return ConversationSummary(
        id=conv.id,
        role=conv.role,
        subject=conv.subject,
        title=conv.title,
        message_count=len(conv.messages),
        unanswered_count=unanswered,
        deleted_at=conv.deleted_at,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


def _to_detail(conv: Conversation) -> ConversationDetail:
    return ConversationDetail(
        id=conv.id,
        role=conv.role,
        subject=conv.subject,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[
            ConversationMessageItem(
                id=msg.id,
                sequence_number=msg.sequence_number,
                sender=msg.sender,
                content=msg.content,
                grounded=msg.grounded,
                prompt_version=msg.prompt_version,
                sources=list(msg.sources_json),
                created_at=msg.created_at,
            )
            for msg in conv.messages
        ],
    )


def _ensure_caller_can_manage(conv: Conversation, auth: AuthContext) -> None:
    """Enforce strict ownership for viewing/deleting/restoring a conversation in UI."""
    denied = AppError(
        "CONVERSATION_ACCESS_DENIED",
        "You are not authorized to access this conversation.",
        status_code=403,
    )
    if auth.role == UserRole.OWNER:
        return
    if auth.role == UserRole.FRIEND:
        if conv.role == UserRole.FRIEND.value and conv.session_id == auth.session_id:
            return
    raise denied


def purge_expired_conversations(db: Session) -> int:
    """Permanently delete trashed conversations older than 3 days (and their messages)."""
    cutoff = datetime.now(UTC) - timedelta(days=TRASH_RETENTION_DAYS)
    stmt = select(Conversation).where(Conversation.deleted_at.is_not(None))
    expired = [
        conv
        for conv in db.scalars(stmt).all()
        if conv.deleted_at is not None and as_utc(conv.deleted_at) <= cutoff
    ]
    if not expired:
        return 0
    for conv in expired:
        db.delete(conv)
    db.commit()
    return len(expired)


def get_or_create_conversation(
    db: Session,
    auth: AuthContext,
    conversation_id: uuid.UUID | None,
    first_message: str,
) -> Conversation:
    """Create a new conversation or verify caller ownership of an existing active one."""
    if conversation_id is None:
        conv = Conversation(
            role=auth.role.value,
            subject=auth.subject,
            title=_make_title(first_message),
            session_id=auth.session_id,
            deleted_at=None,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        return conv

    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.deleted_at is not None:
        raise AppError("CONVERSATION_NOT_FOUND", "Conversation not found.", status_code=404)

    # Strict role & session isolation: callers cannot attach to another role's thread.
    denied = AppError(
        "CONVERSATION_ACCESS_DENIED",
        "You are not authorized to continue this conversation.",
        status_code=403,
    )
    if conv.role != auth.role.value:
        raise denied
    if auth.role == UserRole.OWNER and conv.subject != auth.subject:
        raise denied
    if auth.role == UserRole.FRIEND and conv.session_id != auth.session_id:
        raise denied
    return conv


def get_recent_history(
    db: Session,
    conversation_id: uuid.UUID,
    limit: int = 6,
) -> list[tuple[str, str]]:
    """Return the latest N messages in chronological (sender, content) order."""
    stmt = (
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.sequence_number.desc())
        .limit(limit)
    )
    recent = list(db.scalars(stmt).all())
    recent.reverse()
    return [(msg.sender, msg.content) for msg in recent]


def log_chat_turn(
    db: Session,
    conversation: Conversation,
    question: str,
    result: RAGResult,
) -> None:
    """Persist both the user question and Harvish's reply atomically."""
    max_seq = db.scalar(
        select(func.coalesce(func.max(ConversationMessage.sequence_number), 0)).where(
            ConversationMessage.conversation_id == conversation.id
        )
    )
    base_seq = int(max_seq or 0)

    db.add(
        ConversationMessage(
            conversation_id=conversation.id,
            sequence_number=base_seq + 1,
            sender="user",
            content=question,
            grounded=None,
            prompt_version=None,
            sources_json=[],
        )
    )
    db.add(
        ConversationMessage(
            conversation_id=conversation.id,
            sequence_number=base_seq + 2,
            sender="assistant",
            content=result.reply,
            grounded=result.grounded,
            prompt_version=result.prompt_version,
            sources_json=[src.__dict__ for src in result.sources],
        )
    )
    conversation.updated_at = datetime.now(UTC)
    db.commit()


def list_conversations(
    db: Session,
    role: UserRole | None = None,
    limit: int = 50,
) -> list[ConversationSummary]:
    """Owner view: list all active (non-trashed) logged conversations."""
    stmt = (
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.deleted_at.is_(None))
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
    )
    if role is not None:
        stmt = stmt.where(Conversation.role == role.value)
    return [_to_summary(conv) for conv in db.scalars(stmt).all()]


def list_sidebar_conversations(
    db: Session,
    auth: AuthContext,
    limit: int = 30,
) -> list[ConversationSummary]:
    """List conversations visible to the caller in the left sidebar (never leaks across users)."""
    if auth.role == UserRole.PUBLIC:
        return []

    stmt = (
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.deleted_at.is_(None))
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
    )
    if auth.role == UserRole.FRIEND:
        stmt = stmt.where(
            Conversation.role == UserRole.FRIEND.value,
            Conversation.session_id == auth.session_id,
        )
    return [_to_summary(conv) for conv in db.scalars(stmt).all()]


def list_trashed_conversations(
    db: Session,
    auth: AuthContext | None = None,
    limit: int = 50,
) -> list[Conversation]:
    """Purge expired chats (>3d) first, then return trashed chats scoped to the caller."""
    purge_expired_conversations(db)
    if auth is not None and auth.role == UserRole.PUBLIC:
        return []

    stmt = (
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.deleted_at.is_not(None))
        .order_by(Conversation.deleted_at.desc())
        .limit(limit)
    )
    if auth is not None and auth.role == UserRole.FRIEND:
        stmt = stmt.where(
            Conversation.role == UserRole.FRIEND.value,
            Conversation.session_id == auth.session_id,
        )
    return list(db.scalars(stmt).all())


def get_conversation_detail(
    db: Session,
    conversation_id: uuid.UUID,
    auth: AuthContext | None = None,
) -> ConversationDetail:
    """Fetch full messages for an active conversation (enforcing ownership when auth is given)."""
    stmt = (
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id, Conversation.deleted_at.is_(None))
    )
    conv = db.scalar(stmt)
    if conv is None:
        raise AppError("CONVERSATION_NOT_FOUND", "Conversation not found.", status_code=404)
    if auth is not None:
        _ensure_caller_can_manage(conv, auth)
    return _to_detail(conv)


def delete_conversation(
    db: Session,
    conversation_id: uuid.UUID,
    auth: AuthContext | None = None,
) -> Conversation:
    """Soft-delete a conversation into the 3-day Recycle Bin."""
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.deleted_at is not None:
        raise AppError("CONVERSATION_NOT_FOUND", "Conversation not found.", status_code=404)
    if auth is not None:
        _ensure_caller_can_manage(conv, auth)
    conv.deleted_at = datetime.now(UTC)
    db.commit()
    db.refresh(conv)
    return conv


def restore_conversation(
    db: Session,
    conversation_id: uuid.UUID,
    auth: AuthContext | None = None,
) -> Conversation:
    """Restore a trashed conversation within the 3-day retention window."""
    purge_expired_conversations(db)
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise AppError("CONVERSATION_NOT_FOUND", "Conversation not found.", status_code=404)
    if auth is not None:
        _ensure_caller_can_manage(conv, auth)
    if conv.deleted_at is None:
        return conv
    conv.deleted_at = None
    conv.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(conv)
    return conv


def permanently_delete_conversation(
    db: Session,
    conversation_id: uuid.UUID,
    auth: AuthContext | None = None,
) -> None:
    """Permanently delete a conversation and all its messages immediately."""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise AppError("CONVERSATION_NOT_FOUND", "Conversation not found.", status_code=404)
    if auth is not None:
        _ensure_caller_can_manage(conv, auth)
    db.delete(conv)
    db.commit()


def empty_conversation_trash(db: Session, auth: AuthContext | None = None) -> int:
    """Permanently erase all trashed conversations belonging to the caller."""
    trashed = list_trashed_conversations(db, auth=auth, limit=200)
    if not trashed:
        return 0
    for conv in trashed:
        db.delete(conv)
    db.commit()
    return len(trashed)


def list_unanswered_questions(
    db: Session,
    limit: int = 50,
) -> list[UnansweredQuestionItem]:
    """Return questions where Harvish had no grounded match (active conversations only)."""
    stmt = (
        select(ConversationMessage, Conversation)
        .join(Conversation, ConversationMessage.conversation_id == Conversation.id)
        .where(
            Conversation.deleted_at.is_(None),
            ConversationMessage.sender == "assistant",
            ConversationMessage.grounded.is_(False),
        )
        .order_by(ConversationMessage.created_at.desc())
        .limit(limit)
    )
    rows = db.execute(stmt).all()
    if not rows:
        return []

    items: list[UnansweredQuestionItem] = []
    for assistant_msg, conv in rows:
        user_msg = db.scalar(
            select(ConversationMessage).where(
                ConversationMessage.conversation_id == conv.id,
                ConversationMessage.sequence_number == assistant_msg.sequence_number - 1,
                ConversationMessage.sender == "user",
            )
        )
        if user_msg is None:
            continue
        items.append(
            UnansweredQuestionItem(
                conversation_id=conv.id,
                role=conv.role,
                subject=conv.subject,
                question=user_msg.content,
                reply=assistant_msg.content,
                asked_at=user_msg.created_at,
            )
        )
    return items
