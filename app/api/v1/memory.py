import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.dependencies import require_owner
from app.db.models import MemoryType, Visibility
from app.db.session import get_db
from app.memory import service
from app.memory.schemas import (
    MemoryCreateRequest,
    MemoryResponse,
    MemoryUpdateRequest,
    TrashedItemSummary,
)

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
    """Owner-only: inspect active (non-trashed) long-term memories."""
    items = service.list_memories(
        db,
        memory_type=memory_type,
        visibility=visibility,
        include_inactive=include_inactive,
    )
    return [service.to_memory_response(item) for item in items]


@router.get("/trash", response_model=list[TrashedItemSummary])
def list_trashed_memories(db: Session = Depends(get_db)) -> list[TrashedItemSummary]:
    """Owner-only: inspect memories inside the 3-day Recycle Bin."""
    items = service.list_trashed_memories(db)
    results: list[TrashedItemSummary] = []
    for item in items:
        if item.deleted_at is None:
            continue
        expires_at, remaining = service.format_remaining_retention(item.deleted_at)
        results.append(
            TrashedItemSummary(
                id=item.id,
                kind="memory",
                title=item.title,
                meta=f"{item.memory_type} · {item.visibility.lower()}",
                deleted_at=item.deleted_at,
                expires_at=expires_at,
                remaining_label=remaining,
            )
        )
    return results


@router.delete("/trash", status_code=204)
def empty_memory_trash(db: Session = Depends(get_db)) -> Response:
    """Owner-only: permanently empty all trashed memories."""
    service.empty_memory_trash(db)
    return Response(status_code=204)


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
    """Owner-only: move a memory into the 3-day Recycle Bin."""
    service.delete_memory(db, memory_id)
    return Response(status_code=204)


@router.post("/{memory_id}/restore", response_model=MemoryResponse)
def restore_memory(
    memory_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> MemoryResponse:
    """Owner-only: restore a memory from the 3-day Recycle Bin."""
    item = service.restore_memory(db, memory_id)
    return service.to_memory_response(item)


@router.delete("/{memory_id}/permanent", status_code=204)
def permanently_delete_memory(
    memory_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Response:
    """Owner-only: permanently erase a memory immediately."""
    service.permanently_delete_memory(db, memory_id)
    return Response(status_code=204)
