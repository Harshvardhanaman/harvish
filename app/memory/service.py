import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.core.errors import AppError
from app.db.models import MemoryItem, MemoryType, Visibility
from app.knowledge.text import clean_text
from app.memory.schemas import MemoryCreateRequest, MemoryResponse, MemoryUpdateRequest
from app.rag.search import cosine_similarity

TRASH_RETENTION_DAYS = 3


def as_utc(value: datetime) -> datetime:
    """Normalize DB timestamps (SQLite strips tzinfo during offline tests)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def format_remaining_retention(deleted_at: datetime) -> tuple[datetime, str]:
    """Return (expires_at, human countdown label) for a 3-day Recycle Bin item."""
    deleted_utc = as_utc(deleted_at)
    expires_at = deleted_utc + timedelta(days=TRASH_RETENTION_DAYS)
    seconds_left = max(0, int((expires_at - datetime.now(UTC)).total_seconds()))
    days, rem = divmod(seconds_left, 86400)
    hours = rem // 3600
    if days > 0:
        return expires_at, f"{days}d {hours}h left"
    if hours > 0:
        return expires_at, f"{hours}h left"
    minutes = max(1, (rem % 3600) // 60)
    return expires_at, f"{minutes}m left"


@dataclass
class MemoryHit:
    memory_id: uuid.UUID
    title: str
    memory_type: str
    visibility: str
    content: str
    similarity: float


def to_memory_response(item: MemoryItem) -> MemoryResponse:
    return MemoryResponse(
        id=item.id,
        title=item.title,
        memory_type=item.memory_type,
        visibility=item.visibility,
        content=item.content,
        is_active=item.is_active,
        deleted_at=item.deleted_at,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _embed_memory(provider: AIProvider, title: str, content: str) -> list[float]:
    combined = f"{title}\n\n{content}"
    return provider.embed([combined], task_type="RETRIEVAL_DOCUMENT")[0]


def purge_expired_memories(db: Session) -> int:
    """Permanently delete trashed memories older than the 3-day retention window."""
    cutoff = datetime.now(UTC) - timedelta(days=TRASH_RETENTION_DAYS)
    stmt = select(MemoryItem).where(MemoryItem.deleted_at.is_not(None))
    expired_ids = [
        item.id
        for item in db.scalars(stmt).all()
        if item.deleted_at is not None and as_utc(item.deleted_at) <= cutoff
    ]
    if not expired_ids:
        return 0
    db.execute(delete(MemoryItem).where(MemoryItem.id.in_(expired_ids)))
    db.commit()
    return len(expired_ids)


def create_memory(
    db: Session,
    provider: AIProvider,
    payload: MemoryCreateRequest,
) -> MemoryItem:
    """Create and embed an Owner-curated memory item."""
    title = clean_text(payload.title)
    content = clean_text(payload.content)
    vector = _embed_memory(provider, title, content)

    item = MemoryItem(
        title=title,
        memory_type=payload.memory_type.value,
        visibility=payload.visibility.value,
        content=content,
        is_active=True,
        deleted_at=None,
        embedding=vector,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def list_memories(
    db: Session,
    memory_type: MemoryType | None = None,
    visibility: Visibility | None = None,
    include_inactive: bool = False,
) -> list[MemoryItem]:
    """List non-deleted memories ordered by latest update."""
    stmt = (
        select(MemoryItem)
        .where(MemoryItem.deleted_at.is_(None))
        .order_by(MemoryItem.updated_at.desc())
    )
    if not include_inactive:
        stmt = stmt.where(MemoryItem.is_active.is_(True))
    if memory_type is not None:
        stmt = stmt.where(MemoryItem.memory_type == memory_type.value)
    if visibility is not None:
        stmt = stmt.where(MemoryItem.visibility == visibility.value)
    return list(db.scalars(stmt).all())


def list_trashed_memories(db: Session) -> list[MemoryItem]:
    """Purge expired items first, then return memories currently in the 3-day bin."""
    purge_expired_memories(db)
    stmt = (
        select(MemoryItem)
        .where(MemoryItem.deleted_at.is_not(None))
        .order_by(MemoryItem.deleted_at.desc())
    )
    return list(db.scalars(stmt).all())


def get_memory(db: Session, memory_id: uuid.UUID, include_deleted: bool = False) -> MemoryItem:
    item = db.get(MemoryItem, memory_id)
    if item is None or (not include_deleted and item.deleted_at is not None):
        raise AppError("MEMORY_NOT_FOUND", "Memory item not found.", status_code=404)
    return item


def update_memory(
    db: Session,
    provider: AIProvider,
    memory_id: uuid.UUID,
    payload: MemoryUpdateRequest,
) -> MemoryItem:
    """Update an active memory and automatically re-embed if title or text changed."""
    item = get_memory(db, memory_id)
    text_changed = False

    if payload.title is not None:
        cleaned_title = clean_text(payload.title)
        if cleaned_title != item.title:
            item.title = cleaned_title
            text_changed = True

    if payload.content is not None:
        cleaned_content = clean_text(payload.content)
        if cleaned_content != item.content:
            item.content = cleaned_content
            text_changed = True

    if payload.memory_type is not None:
        item.memory_type = payload.memory_type.value
    if payload.visibility is not None:
        item.visibility = payload.visibility.value
    if payload.is_active is not None:
        item.is_active = payload.is_active

    if text_changed:
        item.embedding = _embed_memory(provider, item.title, item.content)

    db.commit()
    db.refresh(item)
    return item


def delete_memory(db: Session, memory_id: uuid.UUID) -> MemoryItem:
    """Soft-delete a memory into the 3-day Recycle Bin (removed from RAG immediately)."""
    item = get_memory(db, memory_id)
    item.deleted_at = datetime.now(UTC)
    db.commit()
    db.refresh(item)
    return item


def restore_memory(db: Session, memory_id: uuid.UUID) -> MemoryItem:
    """Restore a soft-deleted memory before its 3-day bin window expires."""
    purge_expired_memories(db)
    item = get_memory(db, memory_id, include_deleted=True)
    if item.deleted_at is None:
        return item
    item.deleted_at = None
    db.commit()
    db.refresh(item)
    return item


def permanently_delete_memory(db: Session, memory_id: uuid.UUID) -> None:
    """Permanently erase a memory item from PostgreSQL."""
    item = get_memory(db, memory_id, include_deleted=True)
    db.delete(item)
    db.commit()


def empty_memory_trash(db: Session) -> int:
    """Permanently delete every memory currently sitting in the Recycle Bin."""
    trashed = list_trashed_memories(db)
    if not trashed:
        return 0
    ids = [item.id for item in trashed]
    db.execute(delete(MemoryItem).where(MemoryItem.id.in_(ids)))
    db.commit()
    return len(ids)


def _to_memory_hit(item: MemoryItem, similarity: float) -> MemoryHit:
    return MemoryHit(
        memory_id=item.id,
        title=item.title,
        memory_type=item.memory_type,
        visibility=item.visibility,
        content=item.content,
        similarity=round(similarity, 4),
    )


def search_memories(
    db: Session,
    provider: AIProvider,
    query: str,
    allowed_visibilities: list[Visibility] | None = None,
    top_k: int = 3,
    min_similarity: float = 0.68,
    query_vector: list[float] | None = None,
) -> list[MemoryHit]:
    """Retrieve active, non-deleted memories with visibility enforced inside SQL."""
    if allowed_visibilities is None:
        allowed_visibilities = [Visibility.PUBLIC]
    allowed = [v.value for v in allowed_visibilities]
    if not allowed:
        return []

    query_vec = (
        query_vector
        if query_vector is not None
        else provider.embed([query], task_type="RETRIEVAL_QUERY")[0]
    )
    dialect = db.get_bind().dialect.name

    if dialect == "postgresql":
        distance = MemoryItem.embedding.cosine_distance(query_vec).label("distance")
        stmt = (
            select(MemoryItem, distance)
            .where(
                MemoryItem.is_active.is_(True),
                MemoryItem.deleted_at.is_(None),
                MemoryItem.visibility.in_(allowed),
            )
            .order_by(distance.asc())
            .limit(top_k)
        )
        hits: list[MemoryHit] = []
        for item, dist in db.execute(stmt).all():
            similarity = 1.0 - float(dist)
            if similarity >= min_similarity:
                hits.append(_to_memory_hit(item, similarity))
        return hits

    # Fallback for offline SQLite unit tests (same SQL active + non-deleted + visibility filter).
    stmt = select(MemoryItem).where(
        MemoryItem.is_active.is_(True),
        MemoryItem.deleted_at.is_(None),
        MemoryItem.visibility.in_(allowed),
    )
    hits = []
    for item in db.scalars(stmt).all():
        similarity = cosine_similarity(query_vec, list(item.embedding))
        if similarity >= min_similarity:
            hits.append(_to_memory_hit(item, similarity))

    hits.sort(key=lambda hit: hit.similarity, reverse=True)
    return hits[:top_k]
