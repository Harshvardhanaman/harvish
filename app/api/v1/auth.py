import hmac
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import service
from app.auth.dependencies import (
    AuthContext,
    extract_session_token,
    get_current_auth,
    require_owner,
)
from app.auth.google_oauth import OAuthClient, get_oauth_client
from app.auth.security import (
    OAUTH_STATE_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    generate_token,
    require_secret_key,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import InviteCode, UserRole
from app.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])
OAUTH_NEXT_COOKIE_NAME = "harvish_oauth_next"


class AuthMeResponse(BaseModel):
    authenticated: bool
    role: str
    subject: str
    allowed_visibilities: list[str]


class AuthStatusResponse(BaseModel):
    status: str
    role: str
    subject: str


class FriendLoginRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=64)


class InviteCreateRequest(BaseModel):
    label: str = Field(..., min_length=1, max_length=100)
    max_uses: int = Field(default=1, ge=1, le=50)
    expires_in_days: int | None = Field(default=30, ge=1, le=365)


class InviteSummary(BaseModel):
    id: uuid.UUID
    label: str
    max_uses: int
    uses_count: int
    expires_at: datetime | None
    is_revoked: bool
    created_at: datetime


class InviteCreateResponse(BaseModel):
    # Plaintext code is returned once at creation time and never stored in DB.
    code: str
    invite: InviteSummary


def _to_invite_summary(invite: InviteCode) -> InviteSummary:
    return InviteSummary(
        id=invite.id,
        label=invite.label,
        max_uses=invite.max_uses,
        uses_count=invite.uses_count,
        expires_at=invite.expires_at,
        is_revoked=invite.is_revoked,
        created_at=invite.created_at,
    )


def _safe_next_url(value: str | None) -> str | None:
    """Allow only local relative paths (blocks open redirects like //evil.com)."""
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.startswith("/") and not cleaned.startswith("//") and "\\" not in cleaned:
        return cleaned
    return None


def _set_session_cookie(response: Response, raw_token: str, ttl_hours: int) -> None:
    settings = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=not settings.app_debug,
        path="/",
    )


@router.get("/me", response_model=AuthMeResponse)
def get_me(auth: AuthContext = Depends(get_current_auth)) -> AuthMeResponse:
    """Return the caller's verified role and allowed knowledge visibility levels."""
    return AuthMeResponse(
        authenticated=auth.role != UserRole.PUBLIC,
        role=auth.role.value,
        subject=auth.subject,
        allowed_visibilities=[v.value for v in auth.allowed_visibilities],
    )


@router.get("/google/login")
def google_login(
    next: str | None = None,
    oauth_client: OAuthClient = Depends(get_oauth_client),
) -> RedirectResponse:
    """Start Owner Google Sign-In with a short-lived HttpOnly CSRF state cookie."""
    settings = get_settings()
    state = generate_token()
    login_url = oauth_client.build_login_url(state=state)
    response = RedirectResponse(url=login_url, status_code=302)
    response.set_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        value=state,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=not settings.app_debug,
        path="/",
    )
    safe_next = _safe_next_url(next)
    if safe_next:
        response.set_cookie(
            key=OAUTH_NEXT_COOKIE_NAME,
            value=safe_next,
            max_age=600,
            httponly=True,
            samesite="lax",
            secure=not settings.app_debug,
            path="/",
        )
    else:
        response.delete_cookie(key=OAUTH_NEXT_COOKIE_NAME, path="/")
    return response


@router.get("/google/callback", response_model=None)
def google_callback(
    request: Request,
    response: Response,
    code: str | None = None,
    state: str | None = None,
    db: Session = Depends(get_db),
    oauth_client: OAuthClient = Depends(get_oauth_client),
) -> AuthStatusResponse | RedirectResponse:
    """Complete Google Sign-In, verify OWNER_EMAIL, and issue an OWNER session."""
    saved_state = request.cookies.get(OAUTH_STATE_COOKIE_NAME, "")
    next_url = _safe_next_url(request.cookies.get(OAUTH_NEXT_COOKIE_NAME))
    response.delete_cookie(key=OAUTH_STATE_COOKIE_NAME, path="/")
    response.delete_cookie(key=OAUTH_NEXT_COOKIE_NAME, path="/")

    if not code or not state or not saved_state or not hmac.compare_digest(saved_state, state):
        raise AppError("INVALID_OAUTH_STATE", "Invalid or expired sign-in state.", status_code=400)

    settings = get_settings()
    owner_email = settings.owner_email.strip().lower()
    if not owner_email or owner_email == "your_exact_gmail_address_here":
        raise AppError("OWNER_NOT_CONFIGURED", "OWNER_EMAIL is not configured in .env.", 503)

    secret_key = require_secret_key()
    email, verified = oauth_client.exchange_code_for_email(code)
    if not verified or not hmac.compare_digest(email, owner_email):
        raise AppError("OWNER_ACCESS_DENIED", "This Google account is not authorized.", 403)

    session, raw_token = service.create_session(
        db=db,
        role=UserRole.OWNER,
        subject=email,
        secret_key=secret_key,
        ttl_hours=settings.session_ttl_hours,
    )

    if next_url:
        redirect = RedirectResponse(url=next_url, status_code=302)
        redirect.delete_cookie(key=OAUTH_STATE_COOKIE_NAME, path="/")
        redirect.delete_cookie(key=OAUTH_NEXT_COOKIE_NAME, path="/")
        _set_session_cookie(redirect, raw_token, settings.session_ttl_hours)
        return redirect

    _set_session_cookie(response, raw_token, settings.session_ttl_hours)
    return AuthStatusResponse(status="authenticated", role=session.role, subject=session.subject)


@router.post("/friend", response_model=AuthStatusResponse)
def friend_login(
    payload: FriendLoginRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthStatusResponse:
    """Redeem an Owner-generated invite code to start a FRIEND session."""
    settings = get_settings()
    secret_key = require_secret_key()
    session, raw_token = service.redeem_invite_code(
        db=db,
        raw_code=payload.code,
        secret_key=secret_key,
        ttl_hours=settings.session_ttl_hours,
    )
    _set_session_cookie(response, raw_token, settings.session_ttl_hours)
    return AuthStatusResponse(status="authenticated", role=session.role, subject=session.subject)


@router.post("/logout", response_model=AuthStatusResponse)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthStatusResponse:
    """Revoke the current server-side session and clear the session cookie."""
    raw_token = extract_session_token(request)
    secret_key = get_settings().secret_key.strip()
    if raw_token and secret_key and secret_key != "generate_a_long_random_secret_here":
        service.revoke_session(db, raw_token, secret_key)

    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return AuthStatusResponse(status="logged_out", role=UserRole.PUBLIC.value, subject="public")


@router.post("/invites", response_model=InviteCreateResponse)
def create_invite(
    payload: InviteCreateRequest,
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> InviteCreateResponse:
    """Owner-only: create a new Friend invite code (plaintext shown once)."""
    secret_key = require_secret_key()
    invite, raw_code = service.create_invite_code(
        db=db,
        label=payload.label,
        max_uses=payload.max_uses,
        expires_in_days=payload.expires_in_days,
        secret_key=secret_key,
    )
    return InviteCreateResponse(code=raw_code, invite=_to_invite_summary(invite))


@router.get("/invites", response_model=list[InviteSummary])
def list_invites(
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> list[InviteSummary]:
    """Owner-only: list all generated Friend invite codes (hashes never exposed)."""
    return [_to_invite_summary(item) for item in service.list_invite_codes(db)]


@router.delete("/invites/{invite_id}", response_model=InviteSummary)
def revoke_invite(
    invite_id: uuid.UUID,
    _owner: AuthContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> InviteSummary:
    """Owner-only: revoke an invite code and end all active Friend sessions using it."""
    invite = service.revoke_invite_code(db, invite_id)
    return _to_invite_summary(invite)
