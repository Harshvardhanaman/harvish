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
    assert public.patch("/api/v1/portfolio/settings", json={}).status_code == 401

    owner = TestClient(app)
    _login_owner(owner)
    assert owner.get("/admin/portfolio").status_code == 200
    assert owner.get("/admin/portfolio?tab=settings").status_code == 200

    invite = owner.post(
        "/api/v1/auth/invites",
        json={"label": "Friend", "max_uses": 1, "expires_in_days": 7},
    ).json()
    friend = TestClient(app)
    assert friend.post("/api/v1/auth/friend", json={"code": invite["code"]}).status_code == 200
    assert friend.get("/admin/portfolio").status_code == 403


def test_project_full_fields_url_safety_and_rag_sync(cms_env: FakeMediaStorage) -> None:
    owner = TestClient(app)
    _login_owner(owner)
    public = TestClient(app)

    bad = owner.post(
        "/api/v1/portfolio/projects",
        json={
            "title": "Bad LinkedIn URL",
            "role": "Dev",
            "stack": "Python",
            "summary": "Unsafe link test.",
            "linkedin_url": "javascript:alert(1)",
        },
    )
    assert bad.status_code == 422

    pub = owner.post(
        "/api/v1/portfolio/projects",
        json={
            "roman": "I",
            "title": "Digital Student Path",
            "role": "Software Engineer",
            "stack": "Mobile, Web & Payments",
            "summary": "Student platform across web and mobile.",
            "live_url": "https://digitalstudentpath.com",
            "github_url": "https://github.com/Harshvardhanaman/dsp",
            "linkedin_url": "https://www.linkedin.com/posts/demo",
            "social_label": "Demo Reel",
            "social_url": "https://example.com/demo",
            "case_study_md": "## Overview\nBuilt for students.",
            "layer_1_stage": "Foundation",
            "layer_1_title": "Accounts & Listings",
            "layer_1_detail": "Verified partner onboarding.",
            "layer_2_stage": "Core Experience",
            "layer_2_title": "Instant Checkout",
            "layer_2_detail": "Clean payment flow.",
            "is_flagship": True,
            "is_published": True,
        },
    ).json()
    fetched = public.get(f"/api/v1/portfolio/projects/{pub['slug']}").json()
    assert fetched["linkedin_url"] == "https://www.linkedin.com/posts/demo"
    assert fetched["layer_1_title"] == "Accounts & Listings"
    assert fetched["case_study_md"].startswith("## Overview")

    synced = owner.post(f"/api/v1/portfolio/projects/{pub['id']}/sync")
    assert synced.status_code == 200
    assert synced.json()["synced_memory_id"] is not None
    assert len(owner.get("/api/v1/memory").json()) == 1


def test_media_blank_titles_posts_and_milestones(cms_env: FakeMediaStorage) -> None:
    owner = TestClient(app)
    _login_owner(owner)
    public = TestClient(app)

    # Blank title stays empty so filenames never leak publicly.
    m_res = owner.post(
        "/admin/portfolio/media/save",
        data={"folder": "campus", "title": "", "taken_date": "Jan 2027", "sort_order": "0"},
        files=[
            ("media_files", ("IMG_20270101_9988.jpg", io.BytesIO(b"jpg-bytes"), "image/jpeg")),
            ("media_files", ("hostel_clip.mp4", io.BytesIO(b"mp4-bytes"), "video/mp4")),
        ],
        follow_redirects=False,
    )
    assert m_res.status_code == 303 and "Uploaded+2+files" in m_res.headers["location"]
    items = public.get("/api/v1/portfolio/media?folder=campus").json()
    assert len(items) == 2
    assert all(item["title"] == "" for item in items)

    jpg_item = next(item for item in items if not item["is_video"])
    del_res = owner.post(f"/admin/portfolio/media/{jpg_item['id']}/delete", follow_redirects=False)
    assert del_res.status_code == 303
    assert jpg_item["imagekit_file_id"] in cms_env.deleted_ids

    post = owner.post(
        "/api/v1/portfolio/posts",
        json={
            "title": "Building Private RAG",
            "excerpt": "How SQL filtering stops prompt leaks.",
            "content_md": "word " * 250,
            "is_published": True,
        },
    ).json()
    assert post["reading_time_min"] == 2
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


def test_admin_project_form_and_site_settings(cms_env: FakeMediaStorage) -> None:
    owner = TestClient(app)
    _login_owner(owner)
    public = TestClient(app)

    # Defaults returned cleanly when no settings row exists.
    defaults = public.get("/api/v1/portfolio/settings").json()
    assert defaults["hero_first_name"] == "Harshvardhan"

    # Admin Project form now exposes optional links, layers & full overview (no cover_url input).
    proj_html = owner.get("/admin/portfolio?tab=projects").text
    assert 'name="cover_url"' not in proj_html
    for field in ("cover_file", "github_url", "linkedin_url", "layer_1_title", "case_study_md"):
        assert f'name="{field}"' in proj_html

    # Admin save leaves omitted optional fields as None so public cards hide them.
    p_res = owner.post(
        "/admin/portfolio/projects/save",
        data={
            "roman": "II",
            "title": "Harvish",
            "role": "Creator",
            "stack": "Voice & Knowledge",
            "status": "Live",
            "is_flagship": "on",
            "summary": "Personal voice representative.",
            "sort_order": "1",
            "is_published": "on",
        },
        files={"cover_file": ("harvish-cover.png", io.BytesIO(b"png-bytes"), "image/png")},
        follow_redirects=False,
    )
    assert p_res.status_code == 303 and "notice=" in p_res.headers["location"]
    saved = public.get("/api/v1/portfolio/projects").json()[0]
    assert saved["github_url"] is None
    assert saved["linkedin_url"] is None
    assert saved["layer_1_title"] is None
    assert saved["case_study_md"] == ""

    # Site copy updates via Admin form and rejects unsafe Harvish URL.
    bad_s = owner.post(
        "/admin/portfolio/settings/save",
        data={
            "hero_first_name": "Harshvardhan",
            "hero_last_name": "Aman",
            "hero_location": "Patna · Bihar",
            "hero_cta_label": "Explore",
            "work_eyebrow": "Work",
            "work_heading": "Builds",
            "archive_eyebrow": "Archive",
            "archive_heading": "Chapters",
            "archive_subtitle": "Subtitle",
            "footer_text": "Harshvardhan Aman · 2027",
            "harvish_url": "javascript:alert(1)",
        },
        follow_redirects=False,
    )
    assert bad_s.status_code == 303 and "error=" in bad_s.headers["location"]

    good_s = owner.post(
        "/admin/portfolio/settings/save",
        data={
            "hero_first_name": "Harshvardhan",
            "hero_last_name": "Aman",
            "hero_location": "IIT Patna · Bihar",
            "hero_cta_label": "Scroll down",
            "work_eyebrow": "Flagship",
            "work_heading": "Systems built end to end.",
            "archive_eyebrow": "Sections",
            "archive_heading": "Explore every chapter.",
            "archive_subtitle": "Campus, travel, timeline, and essays.",
            "footer_text": "Harshvardhan Aman · 2027",
            "harvish_url": "https://harvish.onrender.com",
        },
        follow_redirects=False,
    )
    assert good_s.status_code == 303 and "notice=" in good_s.headers["location"]
    live = public.get("/api/v1/portfolio/settings").json()
    assert live["hero_location"] == "IIT Patna · Bihar"
    assert live["work_heading"] == "Systems built end to end."
