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
from app.ingestion.drive_client import FOLDER_MIME, DriveClient, DriveItem, get_drive_client
from app.main import app


class FakeOAuthClient(OAuthClient):
    def __init__(self, email: str) -> None:
        self.email = email

    def build_login_url(self, state: str) -> str:
        return f"https://accounts.google.com/fake?state={state}"

    def exchange_code_for_email(self, code: str) -> tuple[str, bool]:
        return self.email, True


class FakeAdminDriveClient(DriveClient):
    def __init__(self) -> None:
        self.tree = {
            "admin_root_123": [DriveItem("pub_dir", "PUBLIC", FOLDER_MIME)],
            "pub_dir": [DriveItem("skills_dir", "Skills", FOLDER_MIME)],
            "skills_dir": [
                DriveItem("f1", "ai_stack.md", "text/markdown", "2026-12-27T08:00:00Z", 120),
            ],
        }

    def list_children(self, folder_id: str) -> list[DriveItem]:
        return self.tree.get(folder_id, [])

    def download_text(self, item: DriveItem) -> str:
        return "Harshvardhan builds production FastAPI and pgvector RAG systems."


class AdminTestAIProvider(AIProvider):
    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "Grounded admin answer."

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        topics = ("kubernetes", "pgvector", "docker")
        vectors: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            vec = [0.0] * self.embedding_dimensions
            for idx, word in enumerate(topics):
                if word in lower:
                    vec[idx] = 1.0
            if not any(vec):
                vec[-1] = 1.0
            vectors.append(vec)
        return vectors


@pytest.fixture
def admin_env(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.setenv("SECRET_KEY", "unit-test-secret-key-at-least-32-chars")
    monkeypatch.setenv("OWNER_EMAIL", "owner@example.com")
    monkeypatch.setenv("HARVISH_DRIVE_FOLDER_ID", "admin_root_123")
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
    app.dependency_overrides[get_ai_provider] = lambda: AdminTestAIProvider()
    app.dependency_overrides[get_drive_client] = lambda: FakeAdminDriveClient()
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    get_settings.cache_clear()


def _login_owner(client: TestClient) -> None:
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("owner@example.com")
    start = client.get("/api/v1/auth/google/login", follow_redirects=False)
    state = start.cookies["harvish_oauth_state"]
    res = client.get(f"/api/v1/auth/google/callback?code=ok&state={state}")
    assert res.status_code == 200


def test_admin_access_control_redirects_public_and_blocks_friend(admin_env: None) -> None:
    public_client = TestClient(app)
    owner_client = TestClient(app)
    _login_owner(owner_client)

    # 1. PUBLIC visitor hitting /admin redirects to Google Owner login.
    guest_page = public_client.get("/admin", follow_redirects=False)
    assert guest_page.status_code == 302
    assert guest_page.headers["location"] == "/api/v1/auth/google/login?next=/admin"

    # 2. PUBLIC visitor calling HTMX admin action endpoints gets 401.
    assert public_client.post("/admin/ui/sync/drive").status_code == 401
    assert public_client.get("/admin/ui/tab/invites").status_code == 401

    # 3. FRIEND session is blocked with 403 OWNER_AUTH_REQUIRED.
    invite = owner_client.post(
        "/api/v1/auth/invites",
        json={"label": "Friend Test", "max_uses": 1, "expires_in_days": 7},
    ).json()
    friend_client = TestClient(app)
    friend_login = friend_client.post("/api/v1/auth/friend", json={"code": invite["code"]})
    assert friend_login.status_code == 200

    assert friend_client.get("/admin", follow_redirects=False).status_code == 403
    assert friend_client.get("/admin/ui/tab/gaps").status_code == 403


def test_admin_drive_sync_and_document_delete(admin_env: None) -> None:
    owner_client = TestClient(app)
    _login_owner(owner_client)

    page = owner_client.get("/admin")
    assert page.status_code == 200
    assert "Harvish Control Center" in page.text

    synced = owner_client.post("/admin/ui/sync/drive")
    assert synced.status_code == 200
    assert "Drive sync complete: 1 created" in synced.text
    assert "Ai Stack" in synced.text

    docs = owner_client.get("/api/v1/knowledge/documents").json()
    assert len(docs) == 1
    deleted = owner_client.post(f"/admin/ui/documents/{docs[0]['id']}/delete")
    assert deleted.status_code == 200
    assert "Document and its vector chunks were deleted." in deleted.text
    assert owner_client.get("/api/v1/knowledge/documents").json() == []


def test_admin_gap_resolution_profiles_and_invites(admin_env: None) -> None:
    public_client = TestClient(app)
    owner_client = TestClient(app)
    _login_owner(owner_client)

    # 1. Public user asks an unanswerable question -> shows up in Admin Gaps tab.
    unanswered = public_client.post(
        "/api/v1/chat",
        json={"message": "Does Harshvardhan use kubernetes?"},
    )
    assert unanswered.json()["grounded"] is False

    gaps_html = owner_client.get("/admin/ui/tab/gaps")
    assert gaps_html.status_code == 200
    assert "Does Harshvardhan use kubernetes?" in gaps_html.text

    # 2. Owner resolves the gap directly into a PUBLIC memory -> next query succeeds!
    resolved = owner_client.post(
        "/admin/ui/gaps/resolve",
        data={
            "title": "Container Tools",
            "content": "Harshvardhan deploys workloads with kubernetes and containers.",
            "memory_type": "fact",
            "visibility": "PUBLIC",
        },
    )
    assert resolved.status_code == 200
    assert "Saved &amp; indexed" in resolved.text

    answered_now = public_client.post(
        "/api/v1/chat",
        json={"message": "Does Harshvardhan use kubernetes?"},
    )
    assert answered_now.json()["grounded"] is True

    # 3. Owner creates, pauses, and deletes a Thinking Profile from the Profiles tab.
    prof_html = owner_client.post(
        "/admin/ui/profiles/create",
        data={
            "profile_type": "thinking",
            "name": "Lean Architecture",
            "visibility": "PUBLIC",
            "summary": "Build reliable low-cost stacks first.",
            "principles_text": "Enforce SQL privacy\nShip incrementally",
            "do_not_text": "Avoid hype",
        },
    )
    assert prof_html.status_code == 200
    assert "Lean Architecture" in prof_html.text

    prof_id = owner_client.get("/api/v1/profiles").json()[0]["id"]
    paused = owner_client.post(f"/admin/ui/profiles/{prof_id}/toggle")
    assert "paused." in paused.text
    deleted = owner_client.post(f"/admin/ui/profiles/{prof_id}/delete")
    assert "Style profile deleted." in deleted.text

    # 4. Owner generates a Friend invite code and revokes it from the Invites tab.
    inv_html = owner_client.post(
        "/admin/ui/invites/create",
        data={"label": "Portfolio Reviewer", "max_uses": 2, "expires_in_days": 14},
    )
    assert inv_html.status_code == 200
    assert "HRV-" in inv_html.text
    assert "Portfolio Reviewer" in inv_html.text

    inv_id = owner_client.get("/api/v1/auth/invites").json()[0]["id"]
    revoked = owner_client.post(f"/admin/ui/invites/{inv_id}/revoke")
    assert revoked.status_code == 200
    assert "Revoked" in revoked.text
