from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.config import get_settings
from app.core.rate_limit import rate_limiter

# Tailored CSP: allows Tailwind/HTMX CDNs, Google Fonts, inline SVG favicon, and blob: TTS audio.
APP_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://unpkg.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https://ik.imagekit.io; "
    "media-src 'self' blob:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


def extract_client_ip(request: Request) -> str:
    """Resolve real client IP behind cloud reverse proxies (Render, Cloudflare, Nginx)."""
    forwarded_for = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded_for:
        first_hop = forwarded_for.split(",")[0].strip()
        if first_hop:
            return first_hop
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _rate_limit_bucket(method: str, path: str) -> tuple[str, int] | None:
    """Map high-cost AI/voice and auth endpoints to their per-minute IP quota."""
    if method != "POST":
        return None
    settings = get_settings()
    if path in ("/api/v1/chat", "/ui/chat/send"):
        return "chat", settings.rate_limit_chat_per_min
    if path in ("/api/v1/voice/transcribe", "/api/v1/voice/speak"):
        return "voice", settings.rate_limit_voice_per_min
    if path in ("/api/v1/auth/friend", "/ui/auth/friend"):
        return "auth", settings.rate_limit_auth_per_min
    return None


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Protect Gemini quota and Friend invite endpoints from bursts and brute force."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        settings = get_settings()
        if not settings.rate_limit_enabled:
            return await call_next(request)

        rule = _rate_limit_bucket(request.method.upper(), request.url.path)
        if rule is None:
            return await call_next(request)

        bucket_name, limit = rule
        client_ip = extract_client_ip(request)
        allowed, retry_after = rate_limiter.check(f"{bucket_name}:{client_ip}", limit=limit)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "RATE_LIMITED",
                        "message": "Too many requests. Please wait a moment and try again.",
                    }
                },
                headers={"Retry-After": str(retry_after)},
            )

        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach strict HTTP security headers while preserving 3D Voice Mode and Swagger UI."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        response = await call_next(request)
        settings = get_settings()

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        # Allow microphone strictly on Harvish's own origin for 3D Voice Persona Mode.
        response.headers.setdefault(
            "Permissions-Policy",
            "microphone=(self), camera=(), geolocation=()",
        )

        if not request.url.path.startswith(DOCS_PATHS):
            response.headers.setdefault("Content-Security-Policy", APP_CSP)

        if settings.is_production or not settings.app_debug:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )

        return response


def register_production_middleware(app: FastAPI) -> None:
    """Register rate limiting and security headers cleanly on the FastAPI app."""
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
