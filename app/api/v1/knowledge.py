import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import KnowledgeCategory, Visibility
from app.db.session import get_db
from app.knowledge import service
from app.knowledge.schemas import (
    DocumentDetail,
    DocumentIngestRequest,
    DocumentIngestResponse,
    DocumentSummary,
)


def require_dev_admin() -> None:
    """Fail-closed guard for knowledge management until Phase 11 adds Owner OAuth."""
    if not get_settings().app_debug:
        raise AppError(
            "ADMIN_AUTH_REQUIRED",
            "Knowledge management is disabled in production until auth is configured.",
            status_code=403,
        )


router = APIRouter(
    prefix="/knowledge/documents",
    tags=["knowledge"],
    dependencies=[Depends(require_dev_admin)],
)


@router.post("", response_model=DocumentIngestResponse)
def ingest_document(
    payload: DocumentIngestRequest,
    db: Session = Depends(get_db),
) -> DocumentIngestResponse:
    """Create or update a knowledge document with automatic deduplication."""
    doc, status = service.upsert_document(db, payload)
    return DocumentIngestResponse(status=status, document=service.to_summary(doc))


@router.get("", response_model=list[DocumentSummary])
def list_documents(
    category: KnowledgeCategory | None = None,
    visibility: Visibility | None = None,
    db: Session = Depends(get_db),
) -> list[DocumentSummary]:
    """List stored knowledge documents with optional category/visibility filters."""
    docs = service.list_documents(db, category=category, visibility=visibility)
    return [service.to_summary(doc) for doc in docs]


@router.get("/{doc_id}", response_model=DocumentDetail)
def get_document(doc_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentDetail:
    """Retrieve one full document by its ID."""
    return service.to_detail(service.get_document(db, doc_id))


@router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    """Delete a document from the knowledge base."""
    service.delete_document(db, doc_id)
    return Response(status_code=204)
