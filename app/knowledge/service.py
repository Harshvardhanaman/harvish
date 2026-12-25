import uuid
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.models import Document, KnowledgeCategory, Visibility
from app.knowledge.schemas import DocumentDetail, DocumentIngestRequest, DocumentSummary
from app.knowledge.text import clean_text, hash_content


def to_summary(doc: Document) -> DocumentSummary:
    return DocumentSummary(
        id=doc.id,
        title=doc.title,
        category=doc.category,
        visibility=doc.visibility,
        source_type=doc.source_type,
        source_ref=doc.source_ref,
        version=doc.version,
        content_length=len(doc.content),
        metadata=doc.metadata_json,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def to_detail(doc: Document) -> DocumentDetail:
    return DocumentDetail(
        **to_summary(doc).model_dump(),
        content=doc.content,
        content_hash=doc.content_hash,
    )


def upsert_document(
    db: Session,
    payload: DocumentIngestRequest,
) -> tuple[Document, Literal["created", "updated", "unchanged"]]:
    """Create a document, or update it only if its content or metadata changed."""
    cleaned = clean_text(payload.content)
    digest = hash_content(cleaned)

    existing: Document | None = None
    if payload.source_ref:
        stmt = select(Document).where(Document.source_ref == payload.source_ref)
        existing = db.scalar(stmt)

    if existing is None:
        doc = Document(
            title=payload.title,
            category=payload.category.value,
            visibility=payload.visibility.value,
            source_type=payload.source_type,
            source_ref=payload.source_ref,
            content=cleaned,
            content_hash=digest,
            version=1,
            metadata_json=payload.metadata,
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        return doc, "created"

    content_changed = existing.content_hash != digest
    meta_changed = (
        existing.title != payload.title
        or existing.category != payload.category.value
        or existing.visibility != payload.visibility.value
        or existing.source_type != payload.source_type
        or existing.metadata_json != payload.metadata
    )

    if not content_changed and not meta_changed:
        return existing, "unchanged"

    existing.title = payload.title
    existing.category = payload.category.value
    existing.visibility = payload.visibility.value
    existing.source_type = payload.source_type
    existing.metadata_json = payload.metadata
    if content_changed:
        existing.content = cleaned
        existing.content_hash = digest
        existing.version += 1

    db.commit()
    db.refresh(existing)
    return existing, "updated"


def list_documents(
    db: Session,
    category: KnowledgeCategory | None = None,
    visibility: Visibility | None = None,
) -> list[Document]:
    stmt = select(Document).order_by(Document.updated_at.desc())
    if category is not None:
        stmt = stmt.where(Document.category == category.value)
    if visibility is not None:
        stmt = stmt.where(Document.visibility == visibility.value)
    return list(db.scalars(stmt).all())


def get_document(db: Session, doc_id: uuid.UUID) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise AppError("DOCUMENT_NOT_FOUND", "Document not found.", status_code=404)
    return doc


def delete_document(db: Session, doc_id: uuid.UUID) -> None:
    doc = get_document(db, doc_id)
    db.delete(doc)
    db.commit()
