import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.dependencies import require_owner
from app.db.models import MemoryType, Visibility
from app.db.session import get_db
from app.memory import service
from app.memory.schemas import MemoryCreateRequest, MemoryResponse, MemoryUpdateRequest

router = APIRouter(
    prefix="/memory",
    tags=["memory"],
    dependencies=[Depends(require_owner)],
)


@router.post("", response_model=MemoryResponse)
def create_memory(
    payload: MemoryCreateRequest,
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> MemoryResponse:
    """Owner-only: add and embed a verified long-term memory (defaults to PRIVATE)."""
    item = service.create_memory(db, provider, payload)
    return service.to_memory_response(item)


@router.get("", response_model=list[MemoryResponse])
def list_memories(
    memory_type: MemoryType | None = None,
    visibility: Visibility | None = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
) -> list[MemoryResponse]:
    """Owner-only: inspect stored long-term memories."""
    items = service.list_memories(
        db,
        memory_type=memory_type,
        visibility=visibility,
        include_inactive=include_inactive,
    )
    return [service.to_memory_response(item) for item in items]


@router.patch("/{memory_id}", response_model=MemoryResponse)
def update_memory(
    memory_id: uuid.UUID,
    payload: MemoryUpdateRequest,
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> MemoryResponse:
    """Owner-only: edit, pause, or reclassify a stored memory."""
    item = service.update_memory(db, provider, memory_id, payload)
    return service.to_memory_response(item)


@router.delete("/{memory_id}", status_code=204)
def delete_memory(
    memory_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Response:
    """Owner-only: permanently forget a stored memory."""
    service.delete_memory(db, memory_id)
    return Response(status_code=204)
