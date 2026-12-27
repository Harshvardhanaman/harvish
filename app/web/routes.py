import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth import service as auth_service
from app.auth.dependencies import (
    AuthContext,
    extract_session_token,
    get_current_auth,
    require_owner,
)
from app.auth.security import SESSION_COOKIE_NAME, require_secret_key
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import Document, MemoryItem, MemoryType, UserRole, Visibility
from app.db.session import get_db
from app.memory import conversations as conv_service
from app.memory import service as memory_service
from app.memory.schemas import MemoryCreateRequest, TrashedItemSummary
from app.rag.pipeline import ChatMode, answer_question
from app.web.admin_routes import admin_router
from app.web.markdown import render_safe_markdown

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
router = APIRouter(include_in_schema=False)

ROLE_LABELS = {
    "PUBLIC": "Guest",
    "FRIEND": "Friend",
    "OWNER": "Owner",
}

STARTER_PROMPTS = [
    {
        "label": "Background & resume",
        "prompt": "Tell me about Harshvardhan Aman based on his resume and background.",
        "mode": "factual",
    },
    {
        "label": "How Harvish is built",
        "prompt": "What database, vector extension, and architecture does Harvish use?",
        "mode": "factual",
    },
    {
        "label": "Backend design approach",
        "prompt": "How would Harshvardhan design a new side project backend from scratch?",
        "mode": "thinking",
    },
    {
        "label": "Draft a short bio",
        "prompt": (
            "Write a concise two-sentence introduction about Harvish "
            "in Harshvardhan's voice."
        ),
        "mode": "writing",
    },
]


def mount_web_ui(app: FastAPI) -> None:
    """Attach static assets, public web UI, and Owner Admin dashboard to FastAPI."""
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(router)
    app.include_router(admin_router)


def _visible_counts(db: Session, auth: AuthContext) -> tuple[int, int]:
    """Count only active, non-deleted documents & memories visible to the caller's role."""
    allowed = [v.value for v in auth.allowed_visibilities]
    if not allowed:
        return 0, 0
    doc_count = db.scalar(
        select(func.count(Document.id)).where(Document.visibility.in_(allowed))
    )
    mem_count = db.scalar(
        select(func.count(MemoryItem.id)).where(
            MemoryItem.is_active.is_(True),
            MemoryItem.deleted_at.is_(None),
            MemoryItem.visibility.in_(allowed),
        )
    )
    return int(doc_count or 0), int(mem_count or 0)


def _collect_bin_items(db: Session, auth: AuthContext) -> list[TrashedItemSummary]:
    """Build a unified, caller-scoped 3-day Recycle Bin list sorted by latest delete."""
    items: list[TrashedItemSummary] = []

    for conv in conv_service.list_trashed_conversations(db, auth=auth, limit=30):
        if conv.deleted_at is None:
            continue
        expires_at, remaining = memory_service.format_remaining_retention(conv.deleted_at)
        items.append(
            TrashedItemSummary(
                id=conv.id,
                kind="conversation",
                title=conv.title,
                meta=f"Chat · {len(conv.messages)} msgs",
                deleted_at=conv.deleted_at,
                expires_at=expires_at,
                remaining_label=remaining,
            )
        )

    if auth.role == UserRole.OWNER:
        for mem in memory_service.list_trashed_memories(db):
            if mem.deleted_at is None:
                continue
            expires_at, remaining = memory_service.format_remaining_retention(mem.deleted_at)
            items.append(
                TrashedItemSummary(
                    id=mem.id,
                    kind="memory",
                    title=mem.title,
                    meta=f"Memory · {mem.visibility.lower()}",
                    deleted_at=mem.deleted_at,
                    expires_at=expires_at,
                    remaining_label=remaining,
                )
            )

    items.sort(key=lambda entry: memory_service.as_utc(entry.deleted_at), reverse=True)
    return items


def _sidebar_context(
    db: Session,
    auth: AuthContext,
    active_tab: str = "chats",
    active_conversation_id: str = "",
    notice: str | None = None,
) -> dict[str, Any]:
    allowed_tabs = {"chats", "bin"}
    if auth.role == UserRole.OWNER:
        allowed_tabs.add("memory")
    tab = active_tab if active_tab in allowed_tabs else "chats"

    conversations = conv_service.list_sidebar_conversations(db, auth=auth, limit=30)
    memories = (
        memory_service.list_memories(db, include_inactive=True)[:30]
        if auth.role == UserRole.OWNER
        else []
    )
    bin_items = _collect_bin_items(db, auth)

    return {
        "auth": auth,
        "active_tab": tab,
        "active_conversation_id": active_conversation_id,
        "sidebar_conversations": conversations,
        "sidebar_memories": memories,
        "bin_items": bin_items,
        "bin_count": len(bin_items),
        "sidebar_notice": notice,
    }


@router.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Render Harvish's Obsidian Prism 3D workspace with sidebar history & voice mode."""
    settings = get_settings()
    doc_count, mem_count = _visible_counts(db, auth)
    role_code = auth.role.value
    context = {
        "app_name": settings.app_name,
        "auth": auth,
        "role_label": ROLE_LABELS.get(role_code, "Guest"),
        "prompt_version": settings.harvish_prompt_version,
        "doc_count": doc_count,
        "mem_count": mem_count,
        "starter_prompts": STARTER_PROMPTS,
        **_sidebar_context(db, auth, active_tab="chats"),
    }
    return templates.TemplateResponse(request=request, name="index.html", context=context)


@router.get("/ui/sidebar", response_class=HTMLResponse)
def ui_sidebar(
    request: Request,
    tab: str = "chats",
    active_id: str = "",
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """HTMX partial returning the live Chats / Memory / 3-Day Bin sidebar panel."""
    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(
            db,
            auth,
            active_tab=tab,
            active_conversation_id=active_id.strip(),
        ),
    )


@router.get("/ui/conversations/{conversation_id}", response_class=HTMLResponse)
def ui_load_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Load an existing conversation's full history into the main chat canvas."""
    detail = conv_service.get_conversation_detail(db, conversation_id, auth=auth)
    rendered_messages = [
        {
            "sender": msg.sender,
            "content": msg.content,
            "reply_html": (
                render_safe_markdown(msg.content) if msg.sender == "assistant" else None
            ),
            "grounded": msg.grounded,
            "prompt_version": msg.prompt_version,
            "sources": msg.sources,
        }
        for msg in detail.messages
    ]
    return templates.TemplateResponse(
        request=request,
        name="partials/chat_history_view.html",
        context={
            "conversation": detail,
            "conversation_id": str(detail.id),
            "messages": rendered_messages,
        },
    )


@router.post("/ui/conversations/{conversation_id}/delete", response_class=HTMLResponse)
def ui_delete_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Move a conversation into the 3-day Recycle Bin (idempotent on double-click)."""
    try:
        conv_service.delete_conversation(db, conversation_id, auth=auth)
        notice = "Moved chat to Bin (kept 3 days)."
    except AppError as exc:
        if exc.code != "CONVERSATION_NOT_FOUND":
            raise
        notice = "Chat is already in the Recycle Bin."
    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(db, auth, active_tab="chats", notice=notice),
    )


@router.post("/ui/conversations/{conversation_id}/restore", response_class=HTMLResponse)
def ui_restore_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Restore a conversation from the 3-day Recycle Bin."""
    conv_service.restore_conversation(db, conversation_id, auth=auth)
    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(db, auth, active_tab="bin", notice="Chat restored."),
    )


@router.post("/ui/conversations/{conversation_id}/permanent", response_class=HTMLResponse)
def ui_permanent_delete_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Permanently delete a conversation from the Recycle Bin."""
    conv_service.permanently_delete_conversation(db, conversation_id, auth=auth)
    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(db, auth, active_tab="bin", notice="Chat deleted forever."),
    )


@router.post("/ui/memory/create", response_class=HTMLResponse)
def ui_create_memory(
    request: Request,
    title: str = Form(default=""),
    content: str = Form(default=""),
    memory_type: str = Form(default="fact"),
    visibility: str = Form(default="PRIVATE"),
    auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> HTMLResponse:
    """Owner-only: save a new memory directly from the left sidebar Memory tab."""
    try:
        payload = MemoryCreateRequest(
            title=title,
            content=content,
            memory_type=MemoryType(memory_type.strip().lower()),
            visibility=Visibility(visibility.strip().upper()),
        )
        memory_service.create_memory(db, provider, payload)
        notice = "Memory saved & indexed."
    except (ValueError, AppError) as exc:
        notice = exc.message if isinstance(exc, AppError) else "Fill in title and note text."

    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(db, auth, active_tab="memory", notice=notice),
    )


@router.post("/ui/memory/{memory_id}/delete", response_class=HTMLResponse)
def ui_delete_memory(
    request: Request,
    memory_id: uuid.UUID,
    auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: soft-delete a memory into the 3-day Recycle Bin."""
    try:
        memory_service.delete_memory(db, memory_id)
        notice = "Memory moved to Bin (kept 3 days)."
    except AppError as exc:
        if exc.code != "MEMORY_NOT_FOUND":
            raise
        notice = "Memory is already in the Recycle Bin."
    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(db, auth, active_tab="memory", notice=notice),
    )


@router.post("/ui/memory/{memory_id}/restore", response_class=HTMLResponse)
def ui_restore_memory(
    request: Request,
    memory_id: uuid.UUID,
    auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: restore a memory from the 3-day Recycle Bin."""
    memory_service.restore_memory(db, memory_id)
    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(db, auth, active_tab="bin", notice="Memory restored."),
    )


@router.post("/ui/memory/{memory_id}/permanent", response_class=HTMLResponse)
def ui_permanent_delete_memory(
    request: Request,
    memory_id: uuid.UUID,
    auth: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Owner-only: permanently erase a trashed memory."""
    memory_service.permanently_delete_memory(db, memory_id)
    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(db, auth, active_tab="bin", notice="Memory deleted forever."),
    )


@router.post("/ui/bin/empty", response_class=HTMLResponse)
def ui_empty_bin(
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Permanently clear all trashed items belonging to the caller."""
    if auth.role == UserRole.PUBLIC:
        raise AppError("AUTH_REQUIRED", "Sign in to manage the Recycle Bin.", status_code=401)
    conv_service.empty_conversation_trash(db, auth=auth)
    if auth.role == UserRole.OWNER:
        memory_service.empty_memory_trash(db)
    return templates.TemplateResponse(
        request=request,
        name="partials/sidebar_panel.html",
        context=_sidebar_context(db, auth, active_tab="bin", notice="Recycle Bin emptied."),
    )


@router.post("/ui/chat/send", response_class=HTMLResponse)
def ui_chat_send(
    request: Request,
    message: str = Form(default=""),
    mode: str = Form(default="factual"),
    conversation_id: str = Form(default=""),
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
) -> HTMLResponse:
    """Handle an HTMX chat submission and return rendered conversation bubbles."""
    cleaned = message.strip()
    if not cleaned:
        return templates.TemplateResponse(
            request=request,
            name="partials/chat_turn.html",
            context={
                "error_message": "Type a question first.",
                "conversation_id": conversation_id.strip(),
            },
        )

    if len(cleaned) > 2000:
        return templates.TemplateResponse(
            request=request,
            name="partials/chat_turn.html",
            context={
                "error_message": "Messages are limited to 2,000 characters.",
                "conversation_id": conversation_id.strip(),
            },
        )

    try:
        chat_mode = ChatMode(mode.strip().lower())
    except ValueError:
        chat_mode = ChatMode.FACTUAL

    parsed_conv_id: uuid.UUID | None = None
    if conversation_id.strip():
        try:
            parsed_conv_id = uuid.UUID(conversation_id.strip())
        except ValueError:
            return templates.TemplateResponse(
                request=request,
                name="partials/chat_turn.html",
                context={
                    "error_message": "This thread expired. Start a new chat to continue.",
                    "conversation_id": "",
                },
            )

    settings = get_settings()
    try:
        conversation = conv_service.get_or_create_conversation(
            db=db,
            auth=auth,
            conversation_id=parsed_conv_id,
            first_message=cleaned,
        )
        history = conv_service.get_recent_history(db=db, conversation_id=conversation.id, limit=6)
        result = answer_question(
            db=db,
            provider=provider,
            question=cleaned,
            allowed_visibilities=auth.allowed_visibilities,
            top_k=settings.rag_top_k,
            min_similarity=settings.rag_min_similarity,
            prompt_version=settings.harvish_prompt_version,
            history=history,
            mode=chat_mode,
        )
        conv_service.log_chat_turn(
            db=db,
            conversation=conversation,
            question=cleaned,
            result=result,
        )
    except AppError as exc:
        return templates.TemplateResponse(
            request=request,
            name="partials/chat_turn.html",
            context={
                "user_message": cleaned,
                "error_message": exc.message,
                "conversation_id": conversation_id.strip(),
            },
        )

    response = templates.TemplateResponse(
        request=request,
        name="partials/chat_turn.html",
        context={
            "user_message": cleaned,
            "reply_html": render_safe_markdown(result.reply),
            "sources": result.sources,
            "grounded": result.grounded,
            "mode": result.mode,
            "prompt_version": result.prompt_version,
            "role": auth.role.value,
            "conversation_id": str(conversation.id),
            "error_message": None,
        },
    )
    response.headers["HX-Trigger"] = "harvish:sidebar-refresh"
    return response


@router.post("/ui/chat/reset", response_class=HTMLResponse)
def ui_chat_reset(request: Request) -> HTMLResponse:
    """Clear the visible chat stream and reset conversation_id via HTMX OOB swap."""
    return templates.TemplateResponse(
        request=request,
        name="partials/chat_welcome.html",
        context={"starter_prompts": STARTER_PROMPTS, "reset_conversation": True},
    )


@router.post("/ui/auth/friend", response_class=HTMLResponse)
def ui_friend_login(
    request: Request,
    code: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    """Redeem a Friend invite code from the access modal."""
    cleaned = code.strip()
    if len(cleaned) < 4:
        return templates.TemplateResponse(
            request=request,
            name="partials/friend_error.html",
            context={"message": "Enter a valid invite code."},
        )

    settings = get_settings()
    try:
        secret_key = require_secret_key()
        _session, raw_token = auth_service.redeem_invite_code(
            db=db,
            raw_code=cleaned,
            secret_key=secret_key,
            ttl_hours=settings.session_ttl_hours,
        )
    except AppError as exc:
        return templates.TemplateResponse(
            request=request,
            name="partials/friend_error.html",
            context={"message": exc.message},
        )

    response = Response(status_code=200, headers={"HX-Redirect": "/"})
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=not settings.app_debug,
        path="/",
    )
    return response


@router.post("/ui/auth/logout")
def ui_logout(
    request: Request,
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """Revoke the active session and redirect cleanly back to the public home view."""
    raw_token = extract_session_token(request)
    secret_key = get_settings().secret_key.strip()
    if raw_token and secret_key and secret_key != "generate_a_long_random_secret_here":
        auth_service.revoke_session(db, raw_token, secret_key)

    redirect = RedirectResponse(url="/", status_code=303)
    redirect.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return redirect
