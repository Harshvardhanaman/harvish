import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.auth.permissions import allowed_visibilities_for
from app.auth.security import SESSION_COOKIE_NAME
from app.auth.service import get_active_session
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import UserRole, Visibility
from app.db.session import get_db


@dataclass(frozen=True)
class AuthContext:
    """Verified identity and SQL visibility permissions for the current request."""

    role: UserRole
    subject: str
    allowed_visibilities: list[Visibility]
    session_id: uuid.UUID | None = None


def extract_session_token(request: Request) -> str | None:
    """Read session token from HttpOnly cookie (browser) or Bearer header (API tools)."""
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.removeprefix("Bearer ").strip()
        return token or None
    return None


def get_current_auth(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthContext:
    """Resolve caller role from active session; fail-closed to PUBLIC otherwise."""
    public_ctx = AuthContext(
        role=UserRole.PUBLIC,
        subject="public",
        allowed_visibilities=allowed_visibilities_for(UserRole.PUBLIC),
    )

    raw_token = extract_session_token(request)
    if not raw_token:
        return public_ctx

    secret_key = get_settings().secret_key.strip()
    if not secret_key or secret_key == "generate_a_long_random_secret_here":
        return public_ctx

    session = get_active_session(db, raw_token, secret_key)
    if session is None:
        return public_ctx

    role = UserRole(session.role)
    return AuthContext(
        role=role,
        subject=session.subject,
        allowed_visibilities=allowed_visibilities_for(role),
        session_id=session.id,
    )


def require_owner(auth: AuthContext = Depends(get_current_auth)) -> AuthContext:
    """Protect admin, sync, and knowledge endpoints strictly for the OWNER role."""
    if auth.role == UserRole.PUBLIC:
        raise AppError("AUTH_REQUIRED", "Owner sign-in is required.", status_code=401)
    if auth.role != UserRole.OWNER:
        raise AppError("OWNER_AUTH_REQUIRED", "Owner permissions are required.", status_code=403)
    return auth
