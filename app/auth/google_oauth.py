import logging
from abc import ABC, abstractmethod
from urllib.parse import urlencode

import requests

from app.core.config import get_settings
from app.core.errors import AppError

logger = logging.getLogger("harvish.auth.google")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
# Identity-only scopes: never request Drive, Gmail, or Calendar access here.
IDENTITY_SCOPES = "openid email profile"


class OAuthClient(ABC):
    """Minimal OAuth interface so Owner login can be tested 100% offline."""

    @abstractmethod
    def build_login_url(self, state: str) -> str:
        """Return the Google sign-in URL for the given CSRF state token."""

    @abstractmethod
    def exchange_code_for_email(self, code: str) -> tuple[str, bool]:
        """Exchange an OAuth code and return (lowercase_email, email_verified)."""


class GoogleOAuthClient(OAuthClient):
    """Server-side Google OpenID Connect client for Owner sign-in."""

    def __init__(self, client_id: str, client_secret: str, redirect_uri: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri

    def build_login_url(self, state: str) -> str:
        params = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": IDENTITY_SCOPES,
            "state": state,
            "access_type": "online",
            "prompt": "select_account",
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    def exchange_code_for_email(self, code: str) -> tuple[str, bool]:
        token_resp = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "redirect_uri": self._redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=15,
        )
        if token_resp.status_code != 200:
            logger.error("Google OAuth token exchange failed (%s)", token_resp.status_code)
            raise AppError("OAUTH_EXCHANGE_FAILED", "Google sign-in failed.", status_code=401)

        access_token = token_resp.json().get("access_token", "")
        if not access_token:
            raise AppError("OAUTH_EXCHANGE_FAILED", "Missing Google access token.", status_code=401)

        info_resp = requests.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        if info_resp.status_code != 200:
            logger.error("Google userinfo lookup failed (%s)", info_resp.status_code)
            raise AppError("OAUTH_USERINFO_FAILED", "Could not verify Google account.", 401)

        info = info_resp.json()
        email = str(info.get("email", "")).strip().lower()
        verified = bool(info.get("email_verified", False))
        return email, verified


def get_oauth_client() -> OAuthClient:
    """FastAPI dependency returning a configured GoogleOAuthClient."""
    settings = get_settings()
    client_id = settings.google_oauth_client_id.strip()
    client_secret = settings.google_oauth_client_secret.strip()
    if (
        not client_id
        or not client_secret
        or client_id == "your_google_oauth_client_id"
        or client_secret == "your_google_oauth_client_secret"
    ):
        raise AppError(
            "OAUTH_NOT_CONFIGURED",
            "Google OAuth client credentials are missing in .env.",
            status_code=503,
        )
    return GoogleOAuthClient(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=settings.google_oauth_redirect_uri.strip(),
    )
