import uuid

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import KnowledgeCategory, Visibility
from app.db.session import get_db
from app.ingestion.drive_client import DriveClient, get_drive_client
from app.ingestion.drive_sync import sync_drive_folder
from app.knowledge import service
from app.knowledge.schemas import (
    DocumentDetail,
    DocumentIngestRequest,
    DocumentIngestResponse,
    DocumentSummary,
)
from app.rag.indexer import index_document
from app.rag.search import search_chunks


def require_dev_admin() -> None:
    """Fail-closed guard for knowledge management until Phase 11 adds Owner OAuth."""
    if not get_settings().app_debug:
        raise AppError(
            "ADMIN_AUTH_REQUIRED",
            "Knowledge management is disabled in production until auth is configured.",
            status_code=403,
        )


router = APIRouter(
    prefix="/knowledge",
    tags=["knowledge"],
    dependencies=[Depends(require_dev_admin)],
)


class IndexResponse(BaseModel):
    document_id: uuid.UUID
    chunks_indexed: int


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    category: KnowledgeCategory | None = None
    allowed_visibilities: list[Visibility] = Field(default_factory=lambda: [Visibility.PUBLIC])
    top_k: int = Field(default=5, ge=1, le=20)
    min_similarity: float = Field(default=0.0, ge=0.0, le=1.0)


class SearchResultItem(BaseModel):
    document_id: uuid.UUID
    document_title: str
    category: str
    visibility: str
    chunk_index: int
    content: str
    similarity: float


class DriveSyncItemResponse(BaseModel):
    drive_path: str
    title: str
    category: str
    visibility: str
    status: str
    chunks_indexed: int
    detail: str


class DriveSyncResponse(BaseModel):
    scanned: int
    created: int
    updated: int
    unchanged: int
    skipped: int
    errors: int
    items: list[DriveSyncItemResponse]


@router.post("/documents", response_model=DocumentIngestResponse)
def ingest_document(
    payload: DocumentIngestRequest,
    db: Session = Depends(get_db),
) -> DocumentIngestResponse:
    """Create or update a knowledge document with automatic deduplication."""
    doc, status = service.upsert_document(db, payload)
    return DocumentIngestResponse(status=status, document=service.to_summary(doc))


@router.get("/documents", response_model=list[DocumentSummary])
def list_documents(
    category: KnowledgeCategory | None = None,
    visibility: Visibility | None = None,
    db: Session = Depends(get_db),
) -> list[DocumentSummary]:
    """List stored knowledge documents with optional category/visibility filters."""
    docs = service.list_documents(db, category=category, visibility=visibility)
    return [service.to_summary(doc) for doc in docs]


@router.get("/documents/{doc_id}", response_model=DocumentDetail)
def get_document(doc_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentDetail:
    """Retrieve one full document by its ID."""
    return service.to_detail(service.get_document(db, doc_id))


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    """Delete a document (and cascade-delete its chunks) from the knowledge base."""
    service.delete_document(db, doc_id)
    return Response(status_code=204)


@router.post("/documents/{doc_id}/index", response_model=IndexResponse)
def index_document_endpoint(
    doc_id: uuid.UUID,
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> IndexResponse:
    """Chunk and embed a stored document into pgvector."""
    doc = service.get_document(db, doc_id)
    count = index_document(db, doc, provider)
    return IndexResponse(document_id=doc.id, chunks_indexed=count)


@router.post("/search", response_model=list[SearchResultItem])
def search_knowledge(
    payload: SearchRequest,
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> list[SearchResultItem]:
    """Run permission-filtered vector similarity search across indexed chunks."""
    hits = search_chunks(
        db=db,
        provider=provider,
        query=payload.query.strip(),
        allowed_visibilities=payload.allowed_visibilities,
        category=payload.category,
        top_k=payload.top_k,
        min_similarity=payload.min_similarity,
    )
    return [SearchResultItem(**hit.__dict__) for hit in hits]


@router.post("/sync/drive", response_model=DriveSyncResponse)
def sync_google_drive(
    db: Session = Depends(get_db),
    drive_client: DriveClient = Depends(get_drive_client),
    provider: AIProvider = Depends(get_ai_provider),
) -> DriveSyncResponse:
    """Sync and embed documents from the pinned Harvish/ Google Drive folder."""
    settings = get_settings()
    summary = sync_drive_folder(
        db=db,
        drive_client=drive_client,
        provider=provider,
        root_folder_id=settings.harvish_drive_folder_id,
        index_chunks=True,
    )
    return DriveSyncResponse(
        scanned=summary.scanned,
        created=summary.created,
        updated=summary.updated,
        unchanged=summary.unchanged,
        skipped=summary.skipped,
        errors=summary.errors,
        items=[DriveSyncItemResponse(**item.__dict__) for item in summary.items],
    )
