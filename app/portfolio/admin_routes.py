import json
import uuid
from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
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
from app.portfolio.imagekit import (
    MediaStorage,
    get_optional_media_storage,
    read_and_validate_upload,
)
from app.portfolio.schemas import (
    MediaMetaPayload,
    MilestonePayload,
    PostPayload,
    ProjectLayerItem,
    ProjectPayload,
    SiteSettingsPayload,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "web" / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
router = APIRouter(prefix="/admin/portfolio", include_in_schema=False)

VALID_TABS = {"projects", "media", "posts", "milestones", "settings"}


def _bool(val: str | None) -> bool:
    return val is not None and val.strip().lower() in {"on", "true", "1", "yes"}


def _int(val: str | None, default: int = 0) -> int:
    try:
        return int((val or "").strip())
    except ValueError:
        return default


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


def _has_file(upload: UploadFile | None) -> bool:
    return upload is not None and bool((upload.filename or "").strip())


def _require_storage(storage: MediaStorage | None) -> MediaStorage:
    if storage is None:
        raise AppError(
            "MEDIA_NOT_CONFIGURED",
            "Add IMAGEKIT_PRIVATE_KEY to Render Environment (and restart local uvicorn).",
            status_code=503,
        )
    return storage


def _parse_layers_json(raw_json: str) -> list[ProjectLayerItem]:
    cleaned = (raw_json or "").strip()
    if not cleaned:
        return []
    try:
        data = json.loads(cleaned)
    except ValueError:
        raise AppError(
            "INVALID_LAYERS",
            "Could not parse layer cards. Please refresh and try again.",
            status_code=400,
        ) from None
    if not isinstance(data, list):
        raise AppError("INVALID_LAYERS", "Layers must be a list.", status_code=400)

    items: list[ProjectLayerItem] = []
    for idx, entry in enumerate(data):
        if not isinstance(entry, dict):
            continue
        stage = str(entry.get("stage") or "").strip()
        title = str(entry.get("title") or "").strip()
        detail = str(entry.get("detail") or "").strip()
        if not title and not detail:
            continue
        if not title or not detail:
            raise AppError(
                "INVALID_LAYERS",
                f"Layer {idx + 1} needs both a heading and a description.",
                status_code=400,
            )
        items.append(
            ProjectLayerItem(
                stage=stage or f"Layer {idx + 1}",
                title=title,
                detail=detail,
            )
        )
    return items[:20]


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
    storage: MediaStorage | None = Depends(get_optional_media_storage),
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
    site_settings = service.get_site_settings(db)

    edit_uuid = _opt_uuid(edit_id)
    editing = None
    if edit_uuid and active_tab in {"projects", "media", "posts", "milestones"}:
        pool = {
            "projects": projects,
            "media": media_items,
            "posts": posts,
            "milestones": milestones,
        }[active_tab]
        editing = next((entry for entry in pool if entry.id == edit_uuid), None)

    editing_layers: list[dict[str, str]] = (
        editing.layers if (active_tab == "projects" and editing is not None) else []
    )

    return templates.TemplateResponse(
        request=request,
        name="admin_portfolio.html",
        context={
            "active_tab": active_tab,
            "editing": editing,
            "editing_layers": editing_layers,
            "notice": notice,
            "error": error,
            "upload_ready": storage is not None,
            "projects": projects,
            "media_items": media_items,
            "posts": posts,
            "milestones": milestones,
            "site_settings": site_settings,
        },
    )


@router.post("/projects/save")
def admin_save_project(
    project_id: str = Form(default=""),
    roman: str = Form(default="I"),
    title: str = Form(default=""),
    role: str = Form(default=""),
    stack: str = Form(default=""),
    status: str = Form(default="Live"),
    is_flagship: str | None = Form(default=None),
    cover_file: UploadFile | None = File(default=None),
    remove_cover: str | None = Form(default=None),
    live_url: str = Form(default=""),
    github_url: str = Form(default=""),
    linkedin_url: str = Form(default=""),
    social_label: str = Form(default=""),
    social_url: str = Form(default=""),
    summary: str = Form(default=""),
    case_study_md: str = Form(default=""),
    layers_json: str = Form(default="[]"),
    sort_order: str = Form(default="0"),
    is_published: str | None = Form(default=None),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    storage: MediaStorage | None = Depends(get_optional_media_storage),
) -> RedirectResponse:
    try:
        existing_id = _opt_uuid(project_id)
        existing = service.get_project_by_id(db, existing_id) if existing_id else None
        cover_url = None if _bool(remove_cover) else (existing.cover_url if existing else None)

        if _has_file(cover_file) and cover_file is not None:
            data, fname, mime, is_video = read_and_validate_upload(cover_file, allow_video=False)
            uploaded = _require_storage(storage).upload_file(
                data=data,
                filename=fname,
                content_type=mime,
                folder="projects",
                is_video=is_video,
            )
            cover_url = uploaded.url

        parsed_layers = _parse_layers_json(layers_json)

        payload = ProjectPayload(
            roman=roman,
            slug=existing.slug if existing else None,
            title=title,
            role=role,
            stack=stack,
            status=status,
            is_flagship=_bool(is_flagship),
            cover_url=cover_url,
            live_url=_opt_str(live_url),
            github_url=_opt_str(github_url),
            linkedin_url=_opt_str(linkedin_url),
            social_label=_opt_str(social_label),
            social_url=_opt_str(social_url),
            summary=summary,
            case_study_md=case_study_md,
            layers=parsed_layers,
            sort_order=_int(sort_order, 0),
            is_published=_bool(is_published),
        )
        saved = service.save_project(db, payload, project_id=existing_id)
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
    media_files: list[UploadFile] = File(default=[]),
    folder: str = Form(default="campus"),
    title: str = Form(default=""),
    taken_date: str = Form(default=""),
    is_hidden: str | None = Form(default=None),
    sort_order: str = Form(default="0"),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    storage: MediaStorage | None = Depends(get_optional_media_storage),
) -> RedirectResponse:
    try:
        existing_id = _opt_uuid(media_id)
        existing = service.get_media_meta_by_id(db, existing_id) if existing_id else None
        selected = [f for f in media_files if _has_file(f)]
        base_title = title.strip()
        base_order = _int(sort_order, 0)
        clean_date = taken_date.strip() or None
        hidden_flag = _bool(is_hidden)
        clean_folder = folder.strip().lower()

        if existing is not None:
            file_id = existing.imagekit_file_id
            image_url = existing.image_url
            width = existing.width
            height = existing.height
            is_video = existing.is_video

            if selected:
                upload = selected[0]
                data, fname, mime, is_video = read_and_validate_upload(upload, allow_video=True)
                uploaded = _require_storage(storage).upload_file(
                    data=data,
                    filename=fname,
                    content_type=mime,
                    folder=clean_folder,
                    is_video=is_video,
                )
                file_id = uploaded.file_id
                image_url = uploaded.url
                width = uploaded.width
                height = uploaded.height

            payload = MediaMetaPayload(
                imagekit_file_id=file_id,
                folder=clean_folder,
                image_url=image_url,
                title=base_title,
                caption=existing.caption,
                location_name=existing.location_name,
                coordinates=existing.coordinates,
                taken_date=clean_date,
                album_name=existing.album_name,
                width=width,
                height=height,
                is_video=is_video,
                is_featured=existing.is_featured,
                is_hidden=hidden_flag,
                sort_order=base_order,
            )
            saved = service.upsert_media_meta(db, payload, media_id=existing.id)
            label = saved.title or "untitled item"
            return _redirect("media", notice=f"Updated: {label}")

        if not selected:
            raise AppError(
                "EMPTY_UPLOAD",
                "Pick at least one photo or video from your device.",
                status_code=400,
            )

        uploader = _require_storage(storage)
        count = 0
        for idx, upload in enumerate(selected):
            data, fname, mime, is_video = read_and_validate_upload(upload, allow_video=True)
            uploaded = uploader.upload_file(
                data=data,
                filename=fname,
                content_type=mime,
                folder=clean_folder,
                is_video=is_video,
            )
            if base_title:
                item_title = base_title if len(selected) == 1 else f"{base_title} {idx + 1}"
            else:
                item_title = ""

            payload = MediaMetaPayload(
                imagekit_file_id=uploaded.file_id,
                folder=clean_folder,
                image_url=uploaded.url,
                title=item_title,
                taken_date=clean_date,
                width=uploaded.width,
                height=uploaded.height,
                is_video=uploaded.is_video,
                is_hidden=hidden_flag,
                sort_order=base_order + idx,
            )
            service.upsert_media_meta(db, payload)
            count += 1

        word = "file" if count == 1 else "files"
        return _redirect("media", notice=f"Uploaded {count} {word} to /{clean_folder}.")
    except (ValidationError, AppError, ValueError) as exc:
        return _redirect("media", error=_format_error(exc))


@router.post("/media/{media_id}/delete")
def admin_delete_media(
    media_id: uuid.UUID,
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    storage: MediaStorage | None = Depends(get_optional_media_storage),
) -> RedirectResponse:
    try:
        item = service.get_media_meta_by_id(db, media_id)
        if storage is not None:
            storage.delete_file(item.imagekit_file_id)
        service.delete_media_meta(db, media_id)
        label = item.title or "media item"
        return _redirect("media", notice=f"Deleted '{label}'.")
    except AppError as exc:
        return _redirect("media", error=exc.message)


@router.post("/posts/save")
def admin_save_post(
    post_id: str = Form(default=""),
    title: str = Form(default=""),
    excerpt: str = Form(default=""),
    content_md: str = Form(default=""),
    cover_file: UploadFile | None = File(default=None),
    remove_cover: str | None = Form(default=None),
    is_published: str | None = Form(default=None),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    storage: MediaStorage | None = Depends(get_optional_media_storage),
) -> RedirectResponse:
    try:
        existing_id = _opt_uuid(post_id)
        existing = service.get_post_by_id(db, existing_id) if existing_id else None
        cover_url = None if _bool(remove_cover) else (existing.cover_url if existing else None)

        if _has_file(cover_file) and cover_file is not None:
            data, fname, mime, is_video = read_and_validate_upload(cover_file, allow_video=False)
            uploaded = _require_storage(storage).upload_file(
                data=data,
                filename=fname,
                content_type=mime,
                folder="blog",
                is_video=is_video,
            )
            cover_url = uploaded.url

        payload = PostPayload(
            title=title,
            slug=existing.slug if existing else None,
            excerpt=excerpt,
            content_md=content_md,
            cover_url=cover_url,
            tags=existing.tags if existing else "",
            seo_description=excerpt.strip()[:300] or None,
            is_published=_bool(is_published),
        )
        saved = service.save_post(db, payload, post_id=existing_id)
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
    date_label: str = Form(default=""),
    description: str = Form(default=""),
    sort_order: str = Form(default="0"),
    is_published: str | None = Form(default=None),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        existing_id = _opt_uuid(milestone_id)
        existing = service.get_milestone_by_id(db, existing_id) if existing_id else None
        payload = MilestonePayload(
            roman=roman,
            phase=phase,
            title=phase,
            date_label=date_label,
            location=existing.location if existing else None,
            description=description,
            image_url=existing.image_url if existing else None,
            sort_order=_int(sort_order, 0),
            is_published=_bool(is_published),
        )
        saved = service.save_milestone(db, payload, milestone_id=existing_id)
        return _redirect("milestones", notice=f"Saved milestone: {saved.phase}")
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


@router.post("/settings/save")
def admin_save_settings(
    hero_first_name: str = Form(default=""),
    hero_last_name: str = Form(default=""),
    hero_location: str = Form(default=""),
    hero_cta_label: str = Form(default=""),
    work_eyebrow: str = Form(default=""),
    work_heading: str = Form(default=""),
    archive_eyebrow: str = Form(default=""),
    archive_heading: str = Form(default=""),
    archive_subtitle: str = Form(default=""),
    footer_text: str = Form(default=""),
    harvish_url: str = Form(default=""),
    _auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        payload = SiteSettingsPayload(
            hero_first_name=hero_first_name,
            hero_last_name=hero_last_name,
            hero_location=hero_location,
            hero_cta_label=hero_cta_label,
            work_eyebrow=work_eyebrow,
            work_heading=work_heading,
            archive_eyebrow=archive_eyebrow,
            archive_heading=archive_heading,
            archive_subtitle=archive_subtitle,
            footer_text=footer_text,
            harvish_url=harvish_url,
        )
        service.save_site_settings(db, payload)
        return _redirect("settings", notice="Site copy saved.")
    except (ValidationError, AppError, ValueError) as exc:
        return _redirect("settings", error=_format_error(exc))
