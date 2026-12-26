import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.auth.dependencies import require_owner
from app.db.models import StyleProfileType, Visibility
from app.db.session import get_db
from app.profiles import service
from app.profiles.schemas import (
    StyleProfileCreateRequest,
    StyleProfileResponse,
    StyleProfileUpdateRequest,
)

router = APIRouter(
    prefix="/profiles",
    tags=["profiles"],
    dependencies=[Depends(require_owner)],
)


@router.post("", response_model=StyleProfileResponse)
def create_profile(
    payload: StyleProfileCreateRequest,
    db: Session = Depends(get_db),
) -> StyleProfileResponse:
    """Owner-only: create a Thinking or Writing Style profile (defaults to PRIVATE)."""
    profile = service.create_profile(db, payload)
    return service.to_profile_response(profile)


@router.get("", response_model=list[StyleProfileResponse])
def list_profiles(
    profile_type: StyleProfileType | None = None,
    visibility: Visibility | None = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
) -> list[StyleProfileResponse]:
    """Owner-only: inspect stored Thinking and Writing Style profiles."""
    items = service.list_profiles(
        db,
        profile_type=profile_type,
        visibility=visibility,
        include_inactive=include_inactive,
    )
    return [service.to_profile_response(item) for item in items]


@router.get("/{profile_id}", response_model=StyleProfileResponse)
def get_profile(
    profile_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> StyleProfileResponse:
    """Owner-only: retrieve one Thinking or Writing Style profile."""
    return service.to_profile_response(service.get_profile(db, profile_id))


@router.patch("/{profile_id}", response_model=StyleProfileResponse)
def update_profile(
    profile_id: uuid.UUID,
    payload: StyleProfileUpdateRequest,
    db: Session = Depends(get_db),
) -> StyleProfileResponse:
    """Owner-only: refine principles, samples, visibility, or active state."""
    profile = service.update_profile(db, profile_id, payload)
    return service.to_profile_response(profile)


@router.delete("/{profile_id}", status_code=204)
def delete_profile(
    profile_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Response:
    """Owner-only: permanently delete a style profile."""
    service.delete_profile(db, profile_id)
    return Response(status_code=204)
