import math
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.db.models import Document, DocumentChunk, KnowledgeCategory, Visibility


@dataclass
class SearchHit:
    document_id: uuid.UUID
    document_title: str
    category: str
    visibility: str
    chunk_index: int
    content: str
    similarity: float


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _to_hit(chunk: DocumentChunk, doc: Document, similarity: float) -> SearchHit:
    return SearchHit(
        document_id=doc.id,
        document_title=doc.title,
        category=doc.category,
        visibility=doc.visibility,
        chunk_index=chunk.chunk_index,
        content=chunk.content,
        similarity=round(similarity, 4),
    )


def search_chunks(
    db: Session,
    provider: AIProvider,
    query: str,
    allowed_visibilities: list[Visibility] | None = None,
    category: KnowledgeCategory | None = None,
    top_k: int = 5,
    min_similarity: float = 0.0,
    query_vector: list[float] | None = None,
) -> list[SearchHit]:
    """Retrieve top matching chunks with visibility enforced inside SQL."""
    # Fail-closed: default to PUBLIC only; an empty list returns nothing.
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
        distance = DocumentChunk.embedding.cosine_distance(query_vec).label("distance")
        stmt = (
            select(DocumentChunk, Document, distance)
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(Document.visibility.in_(allowed))
        )
        if category is not None:
            stmt = stmt.where(Document.category == category.value)
        stmt = stmt.order_by(distance.asc()).limit(top_k)

        hits: list[SearchHit] = []
        for chunk, doc, dist in db.execute(stmt).all():
            similarity = 1.0 - float(dist)
            if similarity >= min_similarity:
                hits.append(_to_hit(chunk, doc, similarity))
        return hits

    # Fallback for offline SQLite unit tests (same SQL visibility filter).
    stmt = (
        select(DocumentChunk, Document)
        .join(Document, DocumentChunk.document_id == Document.id)
        .where(Document.visibility.in_(allowed))
    )
    if category is not None:
        stmt = stmt.where(Document.category == category.value)

    hits = []
    for chunk, doc in db.execute(stmt).all():
        similarity = cosine_similarity(query_vec, list(chunk.embedding))
        if similarity >= min_similarity:
            hits.append(_to_hit(chunk, doc, similarity))

    hits.sort(key=lambda item: item.similarity, reverse=True)
    return hits[:top_k]
