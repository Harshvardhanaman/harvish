import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth.security import generate_invite_code, generate_token, hash_token
from app.core.errors import AppError
from app.db.models import InviteCode, UserRole, UserSession


def _as_utc(value: datetime) -> datetime:
    """Normalize DB timestamps (SQLite strips tzinfo during offline tests)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def create_session(
    db: Session,
    role: UserRole,
    subject: str,
    secret_key: str,
    ttl_hours: int = 168,
    invite_code_id: uuid.UUID | None = None,
) -> tuple[UserSession, str]:
    """Create a revocable DB session and return (session, raw_token)."""
    if role not in {UserRole.FRIEND, UserRole.OWNER}:
        raise ValueError("Sessions are only issued for FRIEND or OWNER roles.")

    raw_token = generate_token()
    session = UserSession(
        token_hash=hash_token(raw_token, secret_key),
        role=role.value,
        subject=subject,
        invite_code_id=invite_code_id,
        expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session, raw_token


def get_active_session(db: Session, raw_token: str, secret_key: str) -> UserSession | None:
    """Look up a non-revoked, non-expired session by its raw cookie/bearer token."""
    digest = hash_token(raw_token, secret_key)
    session = db.scalar(select(UserSession).where(UserSession.token_hash == digest))
    if session is None or session.revoked_at is not None:
        return None
    if _as_utc(session.expires_at) <= datetime.now(UTC):
        return None
    return session


def revoke_session(db: Session, raw_token: str, secret_key: str) -> None:
    """Immediately invalidate a session token on logout."""
    digest = hash_token(raw_token, secret_key)
    session = db.scalar(select(UserSession).where(UserSession.token_hash == digest))
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        db.commit()


def create_invite_code(
    db: Session,
    label: str,
    max_uses: int,
    expires_in_days: int | None,
    secret_key: str,
) -> tuple[InviteCode, str]:
    """Generate a hashed Friend invite code; plaintext is returned once only."""
    raw_code = generate_invite_code()
    expires_at = (
        datetime.now(UTC) + timedelta(days=expires_in_days)
        if expires_in_days is not None
        else None
    )
    invite = InviteCode(
        label=label.strip(),
        code_hash=hash_token(raw_code, secret_key),
        max_uses=max_uses,
        uses_count=0,
        expires_at=expires_at,
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)
    return invite, raw_code


def redeem_invite_code(
    db: Session,
    raw_code: str,
    secret_key: str,
    ttl_hours: int = 168,
) -> tuple[UserSession, str]:
    """Validate an invite code, increment usage, and issue a FRIEND session."""
    normalized = raw_code.strip().upper()
    digest = hash_token(normalized, secret_key)
    invite = db.scalar(select(InviteCode).where(InviteCode.code_hash == digest))

    invalid_error = AppError("INVALID_INVITE_CODE", "Invite code is invalid or expired.", 401)
    if invite is None or invite.is_revoked:
        raise invalid_error
    if invite.expires_at is not None and _as_utc(invite.expires_at) <= datetime.now(UTC):
        raise invalid_error
    if invite.uses_count >= invite.max_uses:
        raise invalid_error

    invite.uses_count += 1
    raw_token = generate_token()
    session = UserSession(
        token_hash=hash_token(raw_token, secret_key),
        role=UserRole.FRIEND.value,
        subject=f"friend:{invite.label}",
        invite_code_id=invite.id,
        expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session, raw_token


def list_invite_codes(db: Session) -> list[InviteCode]:
    stmt = select(InviteCode).order_by(InviteCode.created_at.desc())
    return list(db.scalars(stmt).all())


def revoke_invite_code(db: Session, invite_id: uuid.UUID) -> InviteCode:
    """Revoke an invite code and immediately terminate active Friend sessions using it."""
    invite = db.get(InviteCode, invite_id)
    if invite is None:
        raise AppError("INVITE_NOT_FOUND", "Invite code not found.", status_code=404)

    now = datetime.now(UTC)
    invite.is_revoked = True
    db.execute(
        update(UserSession)
        .where(UserSession.invite_code_id == invite.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()
    db.refresh(invite)
    return invite
