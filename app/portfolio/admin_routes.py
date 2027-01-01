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
    title_from_filename,
)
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
            "Add IMAGEKIT_PRIVATE_KEY to .env / Render Environment to upload files.",
            status_code=503,
        )
    return storage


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
            "upload_ready": storage is not None,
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
    role: str = Form(default=""),
    stack: str = Form(default=""),
    status: str = Form(default="Live"),
    is_flagship: str | None = Form(default=None),
    cover_file: UploadFile | None = File(default=None),
    remove_cover: str | None = Form(default=None),
    live_url: str = Form(default=""),
    summary: str = Form(default=""),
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

        payload = ProjectPayload(
            roman=roman,
            slug=existing.slug if existing else None,
            title=title,
            role=role,
            stack=stack,
            status=status,
            is_flagship=_bool(is_flagship),
            cover_url=cover_url,
            live_url=live_url.strip() or None,
            github_url=existing.github_url if existing else None,
            summary=summary,
            case_study_md=existing.case_study_md if existing else "",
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

        # Editing an existing entry (optionally replacing the file from PC/mobile).
        if existing is not None:
            file_id = existing.imagekit_file_id
            image_url = existing.image_url
            width = existing.width
            height = existing.height
            is_video = existing.is_video
            final_title = base_title or existing.title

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
                if not base_title:
                    final_title = title_from_filename(upload.filename or fname)

            payload = MediaMetaPayload(
                imagekit_file_id=file_id,
                folder=clean_folder,
                image_url=image_url,
                title=final_title,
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
            return _redirect("media", notice=f"Updated: {saved.title}")

        # Creating one or multiple new entries directly from PC/mobile picker.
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
                item_title = title_from_filename(upload.filename or fname)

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

        label = "file" if count == 1 else "files"
        return _redirect("media", notice=f"Uploaded {count} {label} directly to /{clean_folder}.")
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
        return _redirect("media", notice=f"Deleted '{item.title}'.")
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
