from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app

client = TestClient(app)


def test_security_headers_are_applied_to_api_and_web() -> None:
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert health.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert health.headers["permissions-policy"] == "microphone=(self), camera=(), geolocation=()"
    assert "media-src 'self' blob:" in health.headers["content-security-policy"]

    # Swagger UI remains accessible without breaking CDN scripts.
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "content-security-policy" not in docs.headers


def test_hsts_header_enabled_in_production_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_DEBUG", "false")
    get_settings.cache_clear()
    try:
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        assert "max-age=31536000" in response.headers["strict-transport-security"]
    finally:
        get_settings.cache_clear()


def test_rate_limiter_blocks_burst_and_isolates_ips(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "unit-test-secret-key-at-least-32-chars")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_AUTH_PER_MIN", "2")
    get_settings.cache_clear()

    # Use an isolated in-memory SQLite DB so this test never requires a real .env DATABASE_URL.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        headers_ip_a = {"X-Forwarded-For": "198.51.100.10, 10.0.0.1"}
        headers_ip_b = {"X-Forwarded-For": "198.51.100.20"}

        # First 2 attempts from IP A reach the route (401 invalid code, not 429).
        r1 = client.post("/api/v1/auth/friend", json={"code": "BAD1"}, headers=headers_ip_a)
        r2 = client.post("/api/v1/auth/friend", json={"code": "BAD2"}, headers=headers_ip_a)
        assert r1.status_code == 401
        assert r2.status_code == 401

        # 3rd attempt within 60s from IP A is blocked with 429 + Retry-After.
        r3 = client.post("/api/v1/auth/friend", json={"code": "BAD3"}, headers=headers_ip_a)
        assert r3.status_code == 429
        assert r3.json()["error"]["code"] == "RATE_LIMITED"
        assert int(r3.headers["retry-after"]) >= 1

        # Independent IP B is NOT blocked by IP A's burst.
        r_other = client.post("/api/v1/auth/friend", json={"code": "BAD1"}, headers=headers_ip_b)
        assert r_other.status_code == 401
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        get_settings.cache_clear()


def test_dockerignore_excludes_local_secrets() -> None:
    content = Path(".dockerignore").read_text(encoding="utf-8")
    lines = {line.strip() for line in content.splitlines()}
    assert ".env" in lines
    assert "credentials.json" in lines
    assert ".venv/" in lines
