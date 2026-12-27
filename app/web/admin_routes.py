import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth import service as auth_service
from app.auth.dependencies import AuthContext, get_current_auth, require_owner
from app.auth.security import require_secret_key
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import (
    Conversation,
    ConversationMessage,
    Document,
    DocumentChunk,
    InviteCode,
    MemoryItem,
    MemoryType,
    StyleProfile,
    StyleProfileType,
    UserRole,
    Visibility,
)
from app.db.session import get_db
from app.ingestion.drive_client import DriveClient, get_drive_client
from app.ingestion.drive_sync import SyncSummary, sync_drive_folder
from app.knowledge import service as knowledge_service
from app.memory import conversations as conv_service
from app.memory import service as memory_service
from app.memory.schemas import MemoryCreateRequest
from app.profiles import service as profile_service
from app.profiles.schemas import StyleProfileCreateRequest, StyleProfileUpdateRequest

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

admin_router = APIRouter(include_in_schema=False)

VALID_ADMIN_TABS = ("knowledge", "gaps", "profiles", "invites")


def _parse_lines(raw: str) -> list[str]:
    return [line.strip() for line in raw.replace("\r\n", "\n").split("\n") if line.strip()]


def _admin_stats(db: Session) -> dict[str, int]:
    """Compute live system KPI counts for the Owner telemetry bar."""
    docs = db.scalar(select(func.count(Document.id))) or 0
    chunks = db.scalar(select(func.count(DocumentChunk.id))) or 0
    memories = (
        db.scalar(
            select(func.count(MemoryItem.id)).where(
                MemoryItem.is_active.is_(True),
                MemoryItem.deleted_at.is_(None),
            )
        )
        or 0
    )
    profiles = (
        db.scalar(select(func.count(StyleProfile.id)).where(StyleProfile.is_active.is_(True))) or 0
    )
    gaps = (
        db.scalar(
            select(func.count(ConversationMessage.id))
            .join(Conversation, ConversationMessage.conversation_id == Conversation.id)
            .where(
                Conversation.deleted_at.is_(None),
                ConversationMessage.sender == "assistant",
                ConversationMessage.grounded.is_(False),
            )
        )
        or 0
    )
    invites = (
        db.scalar(select(func.count(InviteCode.id)).where(InviteCode.is_revoked.is_(False))) or 0
    )
    return {
        "docs": int(docs),
        "chunks": int(chunks),
        "memories": int(memories),
        "profiles": int(profiles),
        "gaps": int(gaps),
        "invites": int(invites),
    }


def _knowledge_context(
    db: Session,
    sync_summary: SyncSummary | None = None,
    notice: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    docs = knowledge_service.list_documents(db)
    chunk_rows = db.execute(
        select(DocumentChunk.document_id, func.count(DocumentChunk.id)).group_by(
            DocumentChunk.document_id
        )
    ).all()
    chunk_counts = {doc_id: int(cnt) for doc_id, cnt in chunk_rows}
    return {
        "documents": docs,
        "chunk_counts": chunk_counts,
        "sync_summary": sync_summary,
        "notice": notice,
        "error": error,
    }


def _gaps_context(
    db: Session,
    notice: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "gaps": conv_service.list_unanswered_questions(db, limit=50),
        "notice": notice,
        "error": error,
    }


def _profiles_context(
    db: Session,
    notice: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "profiles": profile_service.list_profiles(db, include_inactive=True),
        "notice": notice,
        "error": error,
    }


def _invites_context(
    db: Session,
    new_code: str | None = None,
    new_label: str | None = None,
    notice: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "invites": auth_service.list_invite_codes(db),
        "new_code": new_code,
        "new_label": new_label,
        "notice": notice,
        "error": error,
    }


@admin_router.get("/admin", response_model=None)
def admin_dashboard(
    request: Request,
    tab: str = "knowledge",
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> Response:
    """Owner-only visual Control Center (redirects guests to Google Sign-In)."""
    if auth.role == UserRole.PUBLIC:
        return RedirectResponse(url="/api/v1/auth/google/login?next=/admin", status_code=302)
    if auth.role != UserRole.OWNER:
        raise AppError("OWNER_AUTH_REQUIRED", "Owner permissions are required.", status_code=403)

    active_tab = tab if tab in VALID_ADMIN_TABS else "knowledge"
    settings = get_settings()

    tab_data: dict[str, Any]
    if active_tab == "gaps":
        tab_data = _gaps_context(db)
    elif active_tab == "profiles":
        tab_data = _profiles_context(db)
    elif active_tab == "invites":
        tab_data = _invites_context(db)
    else:
        tab_data = _knowledge_context(db)

    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "app_name": settings.app_name,
            "prompt_version": settings.harvish_prompt_version,
            "gemini_model": settings.gemini_model,
            "auth": auth,
            "active_tab": active_tab,
            "stats": _admin_stats(db),
            **tab_data,
        },
    )


@admin_router.get("/admin/ui/tab/{tab_name}", response_class=HTMLResponse)
def admin_tab_partial(
    request: Request,
    tab_name: str,
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Return one HTMX Admin tab partial cleanly."""
    if tab_name == "gaps":
        return templates.TemplateResponse(
            request=request,
            name="partials/admin_gaps.html",
            context=_gaps_context(db),
        )
    if tab_name == "profiles":
        return templates.TemplateResponse(
            request=request,
            name="partials/admin_profiles.html",
            context=_profiles_context(db),
        )
    if tab_name == "invites":
        return templates.TemplateResponse(
            request=request,
            name="partials/admin_invites.html",
            context=_invites_context(db),
        )
    return templates.TemplateResponse(
        request=request,
        name="partials/admin_knowledge.html",
        context=_knowledge_context(db),
    )


@admin_router.post("/admin/ui/sync/drive", response_class=HTMLResponse)
def admin_sync_drive(
    request: Request,
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    drive_client: DriveClient = Depends(get_drive_client),
    provider: AIProvider = Depends(get_ai_provider),
) -> HTMLResponse:
    """Owner-only: trigger live Google Drive sync + pgvector indexing from the dashboard."""
    settings = get_settings()
    summary: SyncSummary | None = None
    notice: str | None = None
    error: str | None = None
    try:
        summary = sync_drive_folder(
            db=db,
            drive_client=drive_client,
            provider=provider,
            root_folder_id=settings.harvish_drive_folder_id,
            index_chunks=True,
        )
        notice = (
            f"Drive sync complete: {summary.created} created, {summary.updated} updated, "
            f"{summary.unchanged} unchanged, {summary.errors} errors."
        )
    except AppError as exc:
        error = exc.message

    return templates.TemplateResponse(
        request=request,
        name="partials/admin_knowledge.html",
        context=_knowledge_context(db, sync_summary=summary, notice=notice, error=error),
    )


@admin_router.post("/admin/ui/documents/{doc_id}/delete", response_class=HTMLResponse)
def admin_delete_document(
    request: Request,
    doc_id: uuid.UUID,
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: delete a document and cascade-remove its pgvector chunks."""
    notice: str | None = None
    error: str | None = None
    try:
        knowledge_service.delete_document(db, doc_id)
        notice = "Document and its vector chunks were deleted."
    except AppError as exc:
        error = exc.message

    return templates.TemplateResponse(
        request=request,
        name="partials/admin_knowledge.html",
        context=_knowledge_context(db, notice=notice, error=error),
    )


@admin_router.post("/admin/ui/gaps/resolve", response_class=HTMLResponse)
def admin_resolve_gap(
    request: Request,
    title: str = Form(default=""),
    content: str = Form(default=""),
    memory_type: str = Form(default="fact"),
    visibility: str = Form(default="PUBLIC"),
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> HTMLResponse:
    """Owner-only: close an unanswered knowledge gap by saving & embedding a verified memory."""
    notice: str | None = None
    error: str | None = None
    try:
        payload = MemoryCreateRequest(
            title=title,
            content=content,
            memory_type=MemoryType(memory_type.strip().lower()),
            visibility=Visibility(visibility.strip().upper()),
        )
        memory_service.create_memory(db, provider, payload)
        notice = (
            f"Saved & indexed '{payload.title}' ({payload.visibility.value}) — "
            "Harvish can now answer this."
        )
    except (ValueError, AppError) as exc:
        error = exc.message if isinstance(exc, AppError) else "Fill in title and answer text."

    return templates.TemplateResponse(
        request=request,
        name="partials/admin_gaps.html",
        context=_gaps_context(db, notice=notice, error=error),
    )


@admin_router.post("/admin/ui/profiles/create", response_class=HTMLResponse)
def admin_create_profile(
    request: Request,
    profile_type: str = Form(default="thinking"),
    name: str = Form(default=""),
    visibility: str = Form(default="PUBLIC"),
    summary: str = Form(default=""),
    principles_text: str = Form(default=""),
    samples_text: str = Form(default=""),
    do_not_text: str = Form(default=""),
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: create a structured Thinking or Writing Style profile."""
    notice: str | None = None
    error: str | None = None
    try:
        payload = StyleProfileCreateRequest(
            profile_type=StyleProfileType(profile_type.strip().lower()),
            name=name,
            visibility=Visibility(visibility.strip().upper()),
            summary=summary,
            principles=_parse_lines(principles_text),
            samples=_parse_lines(samples_text),
            do_not_rules=_parse_lines(do_not_text),
        )
        created = profile_service.create_profile(db, payload)
        notice = f"Created {created.profile_type} profile '{created.name}'."
    except (ValueError, AppError) as exc:
        error = exc.message if isinstance(exc, AppError) else "Fill in profile name and summary."

    return templates.TemplateResponse(
        request=request,
        name="partials/admin_profiles.html",
        context=_profiles_context(db, notice=notice, error=error),
    )


@admin_router.post("/admin/ui/profiles/{profile_id}/toggle", response_class=HTMLResponse)
def admin_toggle_profile(
    request: Request,
    profile_id: uuid.UUID,
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: pause or activate a Thinking/Writing Style profile."""
    notice: str | None = None
    error: str | None = None
    try:
        existing = profile_service.get_profile(db, profile_id)
        updated = profile_service.update_profile(
            db,
            profile_id,
            StyleProfileUpdateRequest(is_active=not existing.is_active),
        )
        state_word = "activated" if updated.is_active else "paused"
        notice = f"Profile '{updated.name}' {state_word}."
    except AppError as exc:
        error = exc.message

    return templates.TemplateResponse(
        request=request,
        name="partials/admin_profiles.html",
        context=_profiles_context(db, notice=notice, error=error),
    )


@admin_router.post("/admin/ui/profiles/{profile_id}/delete", response_class=HTMLResponse)
def admin_delete_profile(
    request: Request,
    profile_id: uuid.UUID,
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: permanently delete a style profile."""
    notice: str | None = None
    error: str | None = None
    try:
        profile_service.delete_profile(db, profile_id)
        notice = "Style profile deleted."
    except AppError as exc:
        error = exc.message

    return templates.TemplateResponse(
        request=request,
        name="partials/admin_profiles.html",
        context=_profiles_context(db, notice=notice, error=error),
    )


@admin_router.post("/admin/ui/invites/create", response_class=HTMLResponse)
def admin_create_invite(
    request: Request,
    label: str = Form(default=""),
    max_uses: int = Form(default=1),
    expires_in_days: int = Form(default=30),
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: create an HMAC-hashed Friend invite code and show plaintext once."""
    new_code: str | None = None
    new_label: str | None = None
    notice: str | None = None
    error: str | None = None

    cleaned_label = label.strip()
    if not cleaned_label:
        error = "Enter a label for this invite code (e.g., College Friends)."
    else:
        clamped_uses = max(1, min(50, max_uses))
        clamped_days = max(1, min(365, expires_in_days)) if expires_in_days > 0 else None
        try:
            secret_key = require_secret_key()
            invite, raw_code = auth_service.create_invite_code(
                db=db,
                label=cleaned_label,
                max_uses=clamped_uses,
                expires_in_days=clamped_days,
                secret_key=secret_key,
            )
            new_code = raw_code
            new_label = invite.label
            notice = "Invite created. Copy this code now—it is stored hashed and never shown again."
        except AppError as exc:
            error = exc.message

    return templates.TemplateResponse(
        request=request,
        name="partials/admin_invites.html",
        context=_invites_context(
            db,
            new_code=new_code,
            new_label=new_label,
            notice=notice,
            error=error,
        ),
    )


@admin_router.post("/admin/ui/invites/{invite_id}/revoke", response_class=HTMLResponse)
def admin_revoke_invite(
    request: Request,
    invite_id: uuid.UUID,
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: revoke an invite code and terminate all active Friend sessions using it."""
    notice: str | None = None
    error: str | None = None
    try:
        revoked = auth_service.revoke_invite_code(db, invite_id)
        notice = f"Revoked '{revoked.label}' and terminated any active Friend sessions."
    except AppError as exc:
        error = exc.message

    return templates.TemplateResponse(
        request=request,
        name="partials/admin_invites.html",
        context=_invites_context(db, notice=notice, error=error),
    )
