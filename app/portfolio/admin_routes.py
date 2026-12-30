import uuid
from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.dependencies import AuthContext, get_current_auth, require_owner
from app.core.errors import AppError
from app.db.models import UserRole
from app.db.session import get_db
from app.portfolio import service
from app.portfolio.schemas import (
    MediaMetaPayload,
    MilestonePayload,
    PostPayload,
    ProjectPayload,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "web" / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
router = APIRouter(prefix="/admin/portfolio", include_in_schema=False)

VALID_TABS = {"projects", "media", "posts", "milestones"}


def _bool(val: str | None) -> bool:
    return val is not None and val.strip().lower() in {"on", "true", "1", "yes"}


def _int(val: str | None, default: int = 0) -> int:
    try:
        return int((val or "").strip())
    except ValueError:
        return default


def _opt_int(val: str | None) -> int | None:
    cleaned = (val or "").strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def _opt_str(val: str | None) -> str | None:
    cleaned = (val or "").strip()
    return cleaned or None


def _opt_uuid(val: str | None) -> uuid.UUID | None:
    cleaned = (val or "").strip()
    if not cleaned:
        return None
    try:
        return uuid.UUID(cleaned)
    except ValueError:
        return None


def _redirect(tab: str, notice: str | None = None, error: str | None = None) -> RedirectResponse:
    url = f"/admin/portfolio?tab={quote_plus(tab)}"
    if notice:
        url += f"&notice={quote_plus(notice)}"
    if error:
        url += f"&error={quote_plus(error)}"
    return RedirectResponse(url=url, status_code=303)


def _format_error(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.message
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        return f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}"
    return str(exc)[:220]


@router.get("", response_class=HTMLResponse)
def portfolio_admin_page(
    request: Request,
    tab: str = "projects",
    edit_id: str = "",
    notice: str = "",
    error: str = "",
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> Response:
    if auth.role == UserRole.PUBLIC:
        return RedirectResponse(
            url="/api/v1/auth/google/login?next=/admin/portfolio",
            status_code=302,
        )
    if auth.role != UserRole.OWNER:
        raise AppError("OWNER_ACCESS_DENIED", "Owner access required.", status_code=403)

    active_tab = tab if tab in VALID_TABS else "projects"
    projects = service.list_projects(db, include_unpublished=True)
    media_items = service.list_media_meta(db, include_hidden=True)
    posts = service.list_posts(db, include_unpublished=True)
    milestones = service.list_milestones(db, include_unpublished=True)

    edit_uuid = _opt_uuid(edit_id)
    editing = None
    if edit_uuid:
        pool = {
            "projects": projects,
            "media": media_items,
            "posts": posts,
            "milestones": milestones,
        }[active_tab]
        editing = next((entry for entry in pool if entry.id == edit_uuid), None)

    return templates.TemplateResponse(
        request=request,
        name="admin_portfolio.html",
        context={
            "active_tab": active_tab,
            "editing": editing,
            "notice": notice,
            "error": error,
            "projects": projects,
            "media_items": media_items,
            "posts": posts,
            "milestones": milestones,
        },
    )


@router.post("/projects/save")
def admin_save_project(
    project_id: str = Form(default=""),
    roman: str = Form(default="I"),
    title: str = Form(default=""),
    slug: str = Form(default=""),
    role: str = Form(default=""),
    stack: str = Form(default=""),
    status: str = Form(default="Live"),
    is_flagship: str | None = Form(default=None),
    cover_url: str = Form(default=""),
    live_url: str = Form(default=""),
    github_url: str = Form(default=""),
    summary: str = Form(default=""),
    case_study_md: str = Form(default=""),
    sort_order: str = Form(default="0"),
    is_published: str | None = Form(default=None),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        payload = ProjectPayload(
            roman=roman,
            slug=_opt_str(slug),
            title=title,
            role=role,
            stack=stack,
            status=status,
            is_flagship=_bool(is_flagship),
            cover_url=_opt_str(cover_url),
            live_url=_opt_str(live_url),
            github_url=_opt_str(github_url),
            summary=summary,
            case_study_md=case_study_md,
            sort_order=_int(sort_order, 0),
            is_published=_bool(is_published),
        )
        saved = service.save_project(db, payload, project_id=_opt_uuid(project_id))
        return _redirect("projects", notice=f"Saved project: {saved.title}")
    except (ValidationError, AppError, ValueError) as exc:
        return _redirect("projects", error=_format_error(exc))


@router.post("/projects/{project_id}/delete")
def admin_delete_project(
    project_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        service.delete_project(db, project_id)
        return _redirect("projects", notice="Project removed.")
    except AppError as exc:
        return _redirect("projects", error=exc.message)


@router.post("/projects/{project_id}/sync")
def admin_sync_project(
    project_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> RedirectResponse:
    try:
        proj = service.sync_project_to_rag(db, provider, project_id)
        return _redirect("projects", notice=f"Synced '{proj.title}' to Harvish RAG.")
    except AppError as exc:
        return _redirect("projects", error=exc.message)


@router.post("/media/save")
def admin_save_media(
    media_id: str = Form(default=""),
    imagekit_file_id: str = Form(default=""),
    folder: str = Form(default="campus"),
    image_url: str = Form(default=""),
    title: str = Form(default=""),
    caption: str = Form(default=""),
    location_name: str = Form(default=""),
    coordinates: str = Form(default=""),
    taken_date: str = Form(default=""),
    album_name: str = Form(default=""),
    width: str = Form(default=""),
    height: str = Form(default=""),
    is_video: str | None = Form(default=None),
    is_featured: str | None = Form(default=None),
    is_hidden: str | None = Form(default=None),
    sort_order: str = Form(default="0"),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        payload = MediaMetaPayload(
            imagekit_file_id=imagekit_file_id,
            folder=folder,
            image_url=image_url,
            title=title,
            caption=caption,
            location_name=_opt_str(location_name),
            coordinates=_opt_str(coordinates),
            taken_date=_opt_str(taken_date),
            album_name=_opt_str(album_name),
            width=_opt_int(width),
            height=_opt_int(height),
            is_video=_bool(is_video),
            is_featured=_bool(is_featured),
            is_hidden=_bool(is_hidden),
            sort_order=_int(sort_order, 0),
        )
        saved = service.upsert_media_meta(db, payload, media_id=_opt_uuid(media_id))
        return _redirect("media", notice=f"Saved media details: {saved.title}")
    except (ValidationError, AppError, ValueError) as exc:
        return _redirect("media", error=_format_error(exc))


@router.post("/media/{media_id}/delete")
def admin_delete_media(
    media_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        service.delete_media_meta(db, media_id)
        return _redirect("media", notice="Media metadata removed.")
    except AppError as exc:
        return _redirect("media", error=exc.message)


@router.post("/posts/save")
def admin_save_post(
    post_id: str = Form(default=""),
    title: str = Form(default=""),
    slug: str = Form(default=""),
    excerpt: str = Form(default=""),
    content_md: str = Form(default=""),
    cover_url: str = Form(default=""),
    tags: str = Form(default=""),
    seo_description: str = Form(default=""),
    is_published: str | None = Form(default=None),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        payload = PostPayload(
            title=title,
            slug=_opt_str(slug),
            excerpt=excerpt,
            content_md=content_md,
            cover_url=_opt_str(cover_url),
            tags=tags,
            seo_description=_opt_str(seo_description),
            is_published=_bool(is_published),
        )
        saved = service.save_post(db, payload, post_id=_opt_uuid(post_id))
        return _redirect("posts", notice=f"Saved post: {saved.title}")
    except (ValidationError, AppError, ValueError) as exc:
        return _redirect("posts", error=_format_error(exc))


@router.post("/posts/{post_id}/delete")
def admin_delete_post(
    post_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        service.delete_post(db, post_id)
        return _redirect("posts", notice="Post removed.")
    except AppError as exc:
        return _redirect("posts", error=exc.message)


@router.post("/posts/{post_id}/sync")
def admin_sync_post(
    post_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> RedirectResponse:
    try:
        post = service.sync_post_to_rag(db, provider, post_id)
        return _redirect("posts", notice=f"Synced '{post.title}' to Harvish RAG.")
    except AppError as exc:
        return _redirect("posts", error=exc.message)


@router.post("/milestones/save")
def admin_save_milestone(
    milestone_id: str = Form(default=""),
    roman: str = Form(default="I"),
    phase: str = Form(default=""),
    title: str = Form(default=""),
    date_label: str = Form(default=""),
    location: str = Form(default=""),
    description: str = Form(default=""),
    image_url: str = Form(default=""),
    sort_order: str = Form(default="0"),
    is_published: str | None = Form(default=None),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        payload = MilestonePayload(
            roman=roman,
            phase=phase,
            title=title,
            date_label=date_label,
            location=_opt_str(location),
            description=description,
            image_url=_opt_str(image_url),
            sort_order=_int(sort_order, 0),
            is_published=_bool(is_published),
        )
        saved = service.save_milestone(db, payload, milestone_id=_opt_uuid(milestone_id))
        return _redirect("milestones", notice=f"Saved milestone: {saved.title}")
    except (ValidationError, AppError, ValueError) as exc:
        return _redirect("milestones", error=_format_error(exc))


@router.post("/milestones/{milestone_id}/delete")
def admin_delete_milestone(
    milestone_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        service.delete_milestone(db, milestone_id)
        return _redirect("milestones", notice="Milestone removed.")
    except AppError as exc:
        return _redirect("milestones", error=exc.message)
