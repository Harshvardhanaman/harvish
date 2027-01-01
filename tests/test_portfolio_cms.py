import io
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
from app.portfolio.imagekit import MediaStorage, UploadedMedia, get_optional_media_storage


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


class FakeMediaStorage(MediaStorage):
    def __init__(self) -> None:
        self.uploads: list[tuple[str, str, bool]] = []
        self.deleted_ids: list[str] = []

    def upload_file(
        self,
        data: bytes,
        filename: str,
        content_type: str,
        folder: str,
        is_video: bool,
    ) -> UploadedMedia:
        idx = len(self.uploads) + 1
        self.uploads.append((folder, filename, is_video))
        file_id = f"ik_test_{idx:06d}"
        path = f"/{folder}/{filename}"
        return UploadedMedia(
            file_id=file_id,
            file_path=path,
            url=f"https://ik.imagekit.io/demo{path}",
            width=1200 if not is_video else None,
            height=800 if not is_video else None,
            is_video=is_video,
        )

    def delete_file(self, file_id: str) -> None:
        self.deleted_ids.append(file_id)


@pytest.fixture
def cms_env(monkeypatch: pytest.MonkeyPatch) -> Generator[FakeMediaStorage, None, None]:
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

    fake_storage = FakeMediaStorage()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_ai_provider] = lambda: FakeCMSProvider()
    app.dependency_overrides[get_optional_media_storage] = lambda: fake_storage
    try:
        yield fake_storage
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        get_settings.cache_clear()


def _login_owner(client: TestClient) -> None:
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("owner@example.com")
    start = client.get("/api/v1/auth/google/login", follow_redirects=False)
    state = start.cookies["harvish_oauth_state"]
    assert client.get(f"/api/v1/auth/google/callback?code=ok&state={state}").status_code == 200


def test_portfolio_admin_access_control(cms_env: FakeMediaStorage) -> None:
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


def test_project_crud_draft_visibility_and_url_safety(cms_env: FakeMediaStorage) -> None:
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


def test_media_posts_and_milestones_lifecycle(cms_env: FakeMediaStorage) -> None:
    owner = TestClient(app)
    _login_owner(owner)
    public = TestClient(app)

    media = owner.post(
        "/api/v1/portfolio/media",
        json={
            "imagekit_file_id": "/campus/gate.webp",
            "folder": "campus",
            "image_url": "https://ik.imagekit.io/demo/campus/gate.webp",
            "title": "IIT Patna Gate",
            "taken_date": "Nov 2026",
            "is_hidden": False,
        },
    )
    assert media.status_code == 201
    assert len(public.get("/api/v1/portfolio/media?folder=campus").json()) == 1
    assert public.get("/api/v1/portfolio/media?folder=travel").json() == []

    updated = owner.post(
        "/api/v1/portfolio/media",
        json={
            "imagekit_file_id": "/campus/gate.webp",
            "folder": "campus",
            "image_url": "https://ik.imagekit.io/demo/campus/gate.webp",
            "title": "IIT Patna Gate",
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
            "is_published": True,
        },
    ).json()
    assert post["reading_time_min"] == 2
    assert post["seo_description"] == "How SQL filtering stops prompt injection leaks."
    assert len(public.get("/api/v1/portfolio/posts").json()) == 1
    assert owner.post(f"/api/v1/portfolio/posts/{post['id']}/sync").status_code == 200

    ms = owner.post(
        "/api/v1/portfolio/milestones",
        json={
            "roman": "I",
            "phase": "Suharya Digital Student Path",
            "date_label": "Feb 6, 2026",
            "description": "Built apps, website, and admin panel.",
            "is_published": True,
        },
    )
    assert ms.status_code == 201
    assert ms.json()["title"] == "Suharya Digital Student Path"
    assert len(public.get("/api/v1/portfolio/milestones").json()) == 1


def test_admin_portfolio_forms_use_direct_file_uploads(cms_env: FakeMediaStorage) -> None:
    owner = TestClient(app)
    _login_owner(owner)

    # 1. Projects tab: native cover file picker, zero cover_url text input.
    proj_html = owner.get("/admin/portfolio?tab=projects").text
    assert 'name="cover_url"' not in proj_html
    assert 'name="cover_file"' in proj_html
    p_res = owner.post(
        "/admin/portfolio/projects/save",
        data={
            "roman": "I",
            "title": "Harvish",
            "role": "Creator",
            "stack": "FastAPI · pgvector · Gemini",
            "status": "Live",
            "is_flagship": "on",
            "summary": "Personal RAG AI representative.",
            "sort_order": "0",
            "is_published": "on",
        },
        files={"cover_file": ("harvish-cover.png", io.BytesIO(b"png-bytes"), "image/png")},
        follow_redirects=False,
    )
    assert p_res.status_code == 303 and "notice=" in p_res.headers["location"]
    saved_proj = owner.get("/api/v1/portfolio/projects").json()[0]
    assert saved_proj["cover_url"] == "https://ik.imagekit.io/demo/projects/harvish-cover.png"

    # 2. Photos & Clips tab: multi-file picker, zero URL/fileId inputs, auto-titles & delete sync.
    media_html = owner.get("/admin/portfolio?tab=media").text
    for removed in ("imagekit_file_id", "image_url", "is_video", "album_name", "location_name"):
        assert f'name="{removed}"' not in media_html
    assert 'name="media_files"' in media_html and "multiple" in media_html

    m_res = owner.post(
        "/admin/portfolio/media/save",
        data={"folder": "campus", "title": "", "taken_date": "Jan 2027", "sort_order": "0"},
        files=[
            ("media_files", ("main_gate_fog.jpg", io.BytesIO(b"jpg-bytes"), "image/jpeg")),
            ("media_files", ("hostel_reel.mp4", io.BytesIO(b"mp4-bytes"), "video/mp4")),
        ],
        follow_redirects=False,
    )
    assert m_res.status_code == 303 and "Uploaded+2+files" in m_res.headers["location"]
    items = owner.get("/api/v1/portfolio/media?folder=campus").json()
    assert len(items) == 2
    by_title = {item["title"]: item for item in items}
    assert "Main Gate Fog" in by_title and by_title["Main Gate Fog"]["is_video"] is False
    assert "Hostel Reel" in by_title and by_title["Hostel Reel"]["is_video"] is True

    # Delete removes from both DB and ImageKit storage adapter.
    gate_id = by_title["Main Gate Fog"]["id"]
    gate_ik_id = by_title["Main Gate Fog"]["imagekit_file_id"]
    del_res = owner.post(f"/admin/portfolio/media/{gate_id}/delete", follow_redirects=False)
    assert del_res.status_code == 303
    assert gate_ik_id in cms_env.deleted_ids

    # 3. Journal tab: native cover file picker, uploads cleanly to /blog folder.
    post_html = owner.get("/admin/portfolio?tab=posts").text
    assert 'name="cover_url"' not in post_html
    assert 'name="cover_file"' in post_html
    b_res = owner.post(
        "/admin/portfolio/posts/save",
        data={
            "title": "First Dispatch",
            "excerpt": "Short note.",
            "content_md": "Full markdown body.",
            "is_published": "on",
        },
        files={"cover_file": ("journal-hero.webp", io.BytesIO(b"webp-bytes"), "image/webp")},
        follow_redirects=False,
    )
    assert b_res.status_code == 303 and "notice=" in b_res.headers["location"]
    saved_post = owner.get("/api/v1/portfolio/posts").json()[0]
    assert saved_post["cover_url"] == "https://ik.imagekit.io/demo/blog/journal-hero.webp"

    # 4. Journey tab: clean text timeline form.
    journey_html = owner.get("/admin/portfolio?tab=milestones").text
    for removed in ('name="title"', 'name="location"', 'name="image_url"'):
        assert removed not in journey_html
