from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.google_oauth import OAuthClient, get_oauth_client
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app


class FakeOAuthClient(OAuthClient):
    def __init__(self, email: str) -> None:
        self.email = email

    def build_login_url(self, state: str) -> str:
        return f"https://accounts.google.com/fake?state={state}"

    def exchange_code_for_email(self, code: str) -> tuple[str, bool]:
        return self.email, True


class FakeCMSProvider(AIProvider):
    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "Synced."

    def embed(
        self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT"
    ) -> list[list[float]]:
        return [[1.0] + [0.0] * (self.embedding_dimensions - 1) for _ in texts]


@pytest.fixture
def cms_env(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.setenv("SECRET_KEY", "unit-test-secret-key-at-least-32-chars")
    monkeypatch.setenv("OWNER_EMAIL", "owner@example.com")
    get_settings.cache_clear()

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
    app.dependency_overrides[get_ai_provider] = lambda: FakeCMSProvider()
    try:
        yield
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        get_settings.cache_clear()


def _login_owner(client: TestClient) -> None:
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("owner@example.com")
    start = client.get("/api/v1/auth/google/login", follow_redirects=False)
    state = start.cookies["harvish_oauth_state"]
    assert client.get(f"/api/v1/auth/google/callback?code=ok&state={state}").status_code == 200


def test_portfolio_admin_access_control(cms_env: None) -> None:
    public = TestClient(app)
    res = public.get("/admin/portfolio", follow_redirects=False)
    assert res.status_code == 302
    assert "/api/v1/auth/google/login" in res.headers["location"]
    assert public.post("/api/v1/portfolio/projects", json={}).status_code == 401

    owner = TestClient(app)
    _login_owner(owner)
    assert owner.get("/admin/portfolio").status_code == 200

    invite = owner.post(
        "/api/v1/auth/invites",
        json={"label": "Friend", "max_uses": 1, "expires_in_days": 7},
    ).json()
    friend = TestClient(app)
    assert friend.post("/api/v1/auth/friend", json={"code": invite["code"]}).status_code == 200
    assert friend.get("/admin/portfolio").status_code == 403


def test_project_crud_draft_visibility_and_url_safety(cms_env: None) -> None:
    owner = TestClient(app)
    _login_owner(owner)
    public = TestClient(app)

    bad = owner.post(
        "/api/v1/portfolio/projects",
        json={
            "title": "Bad URL",
            "role": "Dev",
            "stack": "Python",
            "summary": "Unsafe link test.",
            "live_url": "javascript:alert(1)",
        },
    )
    assert bad.status_code == 422

    draft = owner.post(
        "/api/v1/portfolio/projects",
        json={
            "title": "Hidden Build",
            "role": "Dev",
            "stack": "Python",
            "summary": "Not public yet.",
            "is_published": False,
        },
    ).json()
    assert public.get("/api/v1/portfolio/projects").json() == []
    assert public.get(f"/api/v1/portfolio/projects/{draft['slug']}").status_code == 404

    pub = owner.post(
        "/api/v1/portfolio/projects",
        json={
            "roman": "I",
            "title": "Digital Student Path",
            "role": "Software Engineer",
            "stack": "Flutter · Firebase",
            "summary": "Student platform across web and mobile.",
            "live_url": "https://digitalstudentpath.com",
            "is_flagship": True,
            "is_published": True,
        },
    ).json()
    assert len(public.get("/api/v1/portfolio/projects").json()) == 1
    assert public.get(f"/api/v1/portfolio/projects/{pub['slug']}").status_code == 200

    synced = owner.post(f"/api/v1/portfolio/projects/{pub['id']}/sync")
    assert synced.status_code == 200
    assert synced.json()["synced_memory_id"] is not None
    assert len(owner.get("/api/v1/memory").json()) == 1


def test_media_posts_and_milestones_lifecycle(cms_env: None) -> None:
    owner = TestClient(app)
    _login_owner(owner)
    public = TestClient(app)

    media = owner.post(
        "/api/v1/portfolio/media",
        json={
            "imagekit_file_id": "ik_file_12345",
            "folder": "campus",
            "image_url": "https://ik.imagekit.io/demo/campus/gate.webp",
            "title": "IIT Patna Gate",
            "caption": "Morning fog at main gate.",
            "location_name": "IIT Patna",
            "coordinates": "25.5356 N, 84.8513 E",
            "taken_date": "Nov 2026",
            "is_hidden": False,
        },
    )
    assert media.status_code == 201
    assert len(public.get("/api/v1/portfolio/media?folder=campus").json()) == 1
    assert public.get("/api/v1/portfolio/media?folder=travel").json() == []

    # Upserting same fileId updates caption and can hide it from public API.
    updated = owner.post(
        "/api/v1/portfolio/media",
        json={
            "imagekit_file_id": "ik_file_12345",
            "folder": "campus",
            "image_url": "https://ik.imagekit.io/demo/campus/gate.webp",
            "title": "IIT Patna Gate",
            "caption": "Hidden draft.",
            "is_hidden": True,
        },
    )
    assert updated.status_code == 201
    assert public.get("/api/v1/portfolio/media?folder=campus").json() == []

    post = owner.post(
        "/api/v1/portfolio/posts",
        json={
            "title": "Building Private RAG",
            "excerpt": "How SQL filtering stops prompt injection leaks.",
            "content_md": "word " * 250,
            "tags": "rag, fastapi, pgvector",
            "is_published": True,
        },
    ).json()
    assert post["reading_time_min"] == 2
    assert len(public.get("/api/v1/portfolio/posts").json()) == 1
    assert owner.post(f"/api/v1/portfolio/posts/{post['id']}/sync").status_code == 200

    ms = owner.post(
        "/api/v1/portfolio/milestones",
        json={
            "roman": "I",
            "phase": "Work",
            "title": "Joined Suharya Digital Student Path",
            "date_label": "Feb 6, 2026",
            "description": "Built apps, website, and admin panel.",
            "is_published": True,
        },
    )
    assert ms.status_code == 201
    assert len(public.get("/api/v1/portfolio/milestones").json()) == 1
