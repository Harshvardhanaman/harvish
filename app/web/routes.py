import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth import service as auth_service
from app.auth.dependencies import AuthContext, extract_session_token, get_current_auth
from app.auth.security import SESSION_COOKIE_NAME, require_secret_key
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import Document, MemoryItem
from app.db.session import get_db
from app.memory.conversations import (
    get_or_create_conversation,
    get_recent_history,
    log_chat_turn,
)
from app.rag.pipeline import ChatMode, answer_question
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
    """Attach static assets and server-rendered Jinja2/HTMX routes to FastAPI."""
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(router)


def _visible_counts(db: Session, auth: AuthContext) -> tuple[int, int]:
    """Count only documents & memories visible to the caller's verified role."""
    allowed = [v.value for v in auth.allowed_visibilities]
    if not allowed:
        return 0, 0
    doc_count = db.scalar(
        select(func.count(Document.id)).where(Document.visibility.in_(allowed))
    )
    mem_count = db.scalar(
        select(func.count(MemoryItem.id)).where(
            MemoryItem.is_active.is_(True),
            MemoryItem.visibility.in_(allowed),
        )
    )
    return int(doc_count or 0), int(mem_count or 0)


@router.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Render Harvish's interactive portfolio and conversation workspace."""
    settings = get_settings()
    doc_count, mem_count = _visible_counts(db, auth)
    role_code = auth.role.value
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "app_name": settings.app_name,
            "auth": auth,
            "role_label": ROLE_LABELS.get(role_code, "Guest"),
            "prompt_version": settings.harvish_prompt_version,
            "doc_count": doc_count,
            "mem_count": mem_count,
            "starter_prompts": STARTER_PROMPTS,
        },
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
        conversation = get_or_create_conversation(
            db=db,
            auth=auth,
            conversation_id=parsed_conv_id,
            first_message=cleaned,
        )
        history = get_recent_history(db=db, conversation_id=conversation.id, limit=6)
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
        log_chat_turn(db=db, conversation=conversation, question=cleaned, result=result)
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

    return templates.TemplateResponse(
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
