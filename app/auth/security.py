import hashlib
import hmac
import secrets

from app.core.config import get_settings
from app.core.errors import AppError

SESSION_COOKIE_NAME = "harvish_session"
OAUTH_STATE_COOKIE_NAME = "harvish_oauth_state"
# Exclude easily confused characters (0/O, 1/I) so invite codes are clean to share.
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def require_secret_key() -> str:
    """Ensure SECRET_KEY is properly configured before signing sessions or invites."""
    key = get_settings().secret_key.strip()
    if not key or key == "generate_a_long_random_secret_here" or len(key) < 16:
        raise AppError(
            "AUTH_NOT_CONFIGURED",
            "SECRET_KEY is missing or too short in .env.",
            status_code=503,
        )
    return key


def hash_token(raw_value: str, secret_key: str) -> str:
    """Compute a keyed HMAC-SHA256 digest so raw tokens/codes never sit in PostgreSQL."""
    return hmac.new(
        secret_key.encode("utf-8"),
        raw_value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def generate_token() -> str:
    """Generate a high-entropy URL-safe session or OAuth state token."""
    return secrets.token_urlsafe(32)


def generate_invite_code() -> str:
    """Generate a 60-bit random Friend invite code like HRV-A7K9-M2P4-Q8R3."""
    groups = ["".join(secrets.choice(INVITE_ALPHABET) for _ in range(4)) for _ in range(3)]
    return f"HRV-{'-'.join(groups)}"
