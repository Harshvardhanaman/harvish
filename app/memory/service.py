import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.core.errors import AppError
from app.db.models import MemoryItem, MemoryType, Visibility
from app.knowledge.text import clean_text
from app.memory.schemas import MemoryCreateRequest, MemoryResponse, MemoryUpdateRequest
from app.rag.search import cosine_similarity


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
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _embed_memory(provider: AIProvider, title: str, content: str) -> list[float]:
    combined = f"{title}\n\n{content}"
    return provider.embed([combined], task_type="RETRIEVAL_DOCUMENT")[0]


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
    stmt = select(MemoryItem).order_by(MemoryItem.updated_at.desc())
    if not include_inactive:
        stmt = stmt.where(MemoryItem.is_active.is_(True))
    if memory_type is not None:
        stmt = stmt.where(MemoryItem.memory_type == memory_type.value)
    if visibility is not None:
        stmt = stmt.where(MemoryItem.visibility == visibility.value)
    return list(db.scalars(stmt).all())


def get_memory(db: Session, memory_id: uuid.UUID) -> MemoryItem:
    item = db.get(MemoryItem, memory_id)
    if item is None:
        raise AppError("MEMORY_NOT_FOUND", "Memory item not found.", status_code=404)
    return item


def update_memory(
    db: Session,
    provider: AIProvider,
    memory_id: uuid.UUID,
    payload: MemoryUpdateRequest,
) -> MemoryItem:
    """Update a memory and automatically re-embed if its title or text changed."""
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


def delete_memory(db: Session, memory_id: uuid.UUID) -> None:
    """Permanently forget a memory item."""
    item = get_memory(db, memory_id)
    db.delete(item)
    db.commit()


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
    """Retrieve relevant active memories with visibility enforced inside SQL."""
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
            .where(MemoryItem.is_active.is_(True), MemoryItem.visibility.in_(allowed))
            .order_by(distance.asc())
            .limit(top_k)
        )
        hits: list[MemoryHit] = []
        for item, dist in db.execute(stmt).all():
            similarity = 1.0 - float(dist)
            if similarity >= min_similarity:
                hits.append(_to_memory_hit(item, similarity))
        return hits

    # Fallback for offline SQLite unit tests (same SQL active + visibility filter).
    stmt = select(MemoryItem).where(
        MemoryItem.is_active.is_(True),
        MemoryItem.visibility.in_(allowed),
    )
    hits = []
    for item in db.scalars(stmt).all():
        similarity = cosine_similarity(query_vec, list(item.embedding))
        if similarity >= min_similarity:
            hits.append(_to_memory_hit(item, similarity))

    hits.sort(key=lambda hit: hit.similarity, reverse=True)
    return hits[:top_k]
