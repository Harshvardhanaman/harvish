from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.db.models import Document, DocumentChunk
from app.rag.chunker import chunk_text


def count_document_chunks(db: Session, doc: Document) -> int:
    """Return how many indexed chunks currently exist for a document."""
    stmt = select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == doc.id)
    return int(db.scalar(stmt) or 0)


def index_document(
    db: Session,
    doc: Document,
    provider: AIProvider,
    chunk_size: int = 800,
    chunk_overlap: int = 120,
) -> int:
    """Chunk a document, embed all chunks, and atomically replace its stored vectors."""
    chunks = chunk_text(doc.content, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    embeddings = provider.embed(chunks, task_type="RETRIEVAL_DOCUMENT") if chunks else []

    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    for idx, (text, vector) in enumerate(zip(chunks, embeddings, strict=True)):
        db.add(
            DocumentChunk(
                document_id=doc.id,
                chunk_index=idx,
                content=text,
                token_estimate=max(1, len(text) // 4),
                embedding=vector,
            )
        )

    db.commit()
    return len(chunks)
