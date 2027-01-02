import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.dependencies import AuthContext, require_owner
from app.db.session import get_db
from app.portfolio import service
from app.portfolio.schemas import (
    MediaMetaPayload,
    MediaMetaResponse,
    MilestonePayload,
    MilestoneResponse,
    PostPayload,
    PostResponse,
    ProjectPayload,
    ProjectResponse,
    SiteSettingsPayload,
    SiteSettingsResponse,
)

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


# --- Public Read Endpoints (consumed by harshvardhan-portfolio frontend) ---


@router.get("/settings", response_model=SiteSettingsResponse)
def public_get_settings(db: Session = Depends(get_db)) -> SiteSettingsResponse:
    return SiteSettingsResponse.model_validate(service.get_site_settings(db))


@router.get("/projects", response_model=list[ProjectResponse])
def public_list_projects(db: Session = Depends(get_db)) -> list[ProjectResponse]:
    return [ProjectResponse.model_validate(item) for item in service.list_projects(db)]


@router.get("/projects/{slug}", response_model=ProjectResponse)
def public_get_project(slug: str, db: Session = Depends(get_db)) -> ProjectResponse:
    return ProjectResponse.model_validate(service.get_project_by_slug(db, slug))


@router.get("/media", response_model=list[MediaMetaResponse])
def public_list_media(
    folder: str | None = None, db: Session = Depends(get_db)
) -> list[MediaMetaResponse]:
    items = service.list_media_meta(db, folder=folder, include_hidden=False)
    return [MediaMetaResponse.model_validate(item) for item in items]


@router.get("/posts", response_model=list[PostResponse])
def public_list_posts(db: Session = Depends(get_db)) -> list[PostResponse]:
    return [PostResponse.model_validate(item) for item in service.list_posts(db)]


@router.get("/posts/{slug}", response_model=PostResponse)
def public_get_post(slug: str, db: Session = Depends(get_db)) -> PostResponse:
    return PostResponse.model_validate(service.get_post_by_slug(db, slug))


@router.get("/milestones", response_model=list[MilestoneResponse])
def public_list_milestones(db: Session = Depends(get_db)) -> list[MilestoneResponse]:
    return [MilestoneResponse.model_validate(item) for item in service.list_milestones(db)]


# --- Owner-Only Write Endpoints ---


@router.patch("/settings", response_model=SiteSettingsResponse)
def owner_update_settings(
    payload: SiteSettingsPayload,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> SiteSettingsResponse:
    return SiteSettingsResponse.model_validate(service.save_site_settings(db, payload))


@router.post("/projects", response_model=ProjectResponse, status_code=201)
def owner_create_project(
    payload: ProjectPayload,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> ProjectResponse:
    return ProjectResponse.model_validate(service.save_project(db, payload))


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
def owner_update_project(
    project_id: uuid.UUID,
    payload: ProjectPayload,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> ProjectResponse:
    return ProjectResponse.model_validate(service.save_project(db, payload, project_id))


@router.delete("/projects/{project_id}", status_code=204)
def owner_delete_project(
    project_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_project(db, project_id)
    return Response(status_code=204)


@router.post("/projects/{project_id}/sync", response_model=ProjectResponse)
def owner_sync_project(
    project_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> ProjectResponse:
    return ProjectResponse.model_validate(service.sync_project_to_rag(db, provider, project_id))


@router.post("/media", response_model=MediaMetaResponse, status_code=201)
def owner_upsert_media(
    payload: MediaMetaPayload,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> MediaMetaResponse:
    return MediaMetaResponse.model_validate(service.upsert_media_meta(db, payload))


@router.delete("/media/{media_id}", status_code=204)
def owner_delete_media(
    media_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_media_meta(db, media_id)
    return Response(status_code=204)


@router.post("/posts", response_model=PostResponse, status_code=201)
def owner_create_post(
    payload: PostPayload,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> PostResponse:
    return PostResponse.model_validate(service.save_post(db, payload))


@router.patch("/posts/{post_id}", response_model=PostResponse)
def owner_update_post(
    post_id: uuid.UUID,
    payload: PostPayload,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> PostResponse:
    return PostResponse.model_validate(service.save_post(db, payload, post_id))


@router.delete("/posts/{post_id}", status_code=204)
def owner_delete_post(
    post_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_post(db, post_id)
    return Response(status_code=204)


@router.post("/posts/{post_id}/sync", response_model=PostResponse)
def owner_sync_post(
    post_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> PostResponse:
    return PostResponse.model_validate(service.sync_post_to_rag(db, provider, post_id))


@router.post("/milestones", response_model=MilestoneResponse, status_code=201)
def owner_create_milestone(
    payload: MilestonePayload,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> MilestoneResponse:
    return MilestoneResponse.model_validate(service.save_milestone(db, payload))


@router.patch("/milestones/{milestone_id}", response_model=MilestoneResponse)
def owner_update_milestone(
    milestone_id: uuid.UUID,
    payload: MilestonePayload,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> MilestoneResponse:
    return MilestoneResponse.model_validate(service.save_milestone(db, payload, milestone_id))


@router.delete("/milestones/{milestone_id}", status_code=204)
def owner_delete_milestone(
    milestone_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> Response:
    service.delete_milestone(db, milestone_id)
    return Response(status_code=204)
