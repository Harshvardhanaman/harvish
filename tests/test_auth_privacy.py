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
    """Offline Google OAuth double returning a configurable email and verified flag."""

    def __init__(self, email: str, verified: bool = True) -> None:
        self.email = email
        self.verified = verified

    def build_login_url(self, state: str) -> str:
        return f"https://accounts.google.com/fake-login?state={state}"

    def exchange_code_for_email(self, code: str) -> tuple[str, bool]:
        return self.email, self.verified


class TopicEmbedProvider(AIProvider):
    """Maps four distinct privacy topics to separate unit vectors for exact testing."""

    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "Grounded answer."

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        topics = ("portfolio", "hangout", "diary", "vault")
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
def auth_env(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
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
    app.dependency_overrides[get_ai_provider] = lambda: TopicEmbedProvider()
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    get_settings.cache_clear()


def _login_as_owner(client: TestClient) -> None:
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("owner@example.com")
    start = client.get("/api/v1/auth/google/login", follow_redirects=False)
    assert start.status_code == 302
    state = start.cookies["harvish_oauth_state"]

    finish = client.get(f"/api/v1/auth/google/callback?code=fake-code&state={state}")
    assert finish.status_code == 200
    assert finish.json()["role"] == "OWNER"


def test_public_visitor_blocked_from_admin_endpoints(auth_env: None) -> None:
    client = TestClient(app)

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == "PUBLIC"
    assert me.json()["allowed_visibilities"] == ["PUBLIC"]

    blocked = client.get("/api/v1/knowledge/documents")
    assert blocked.status_code == 401
    assert blocked.json()["error"]["code"] == "AUTH_REQUIRED"


def test_google_oauth_blocks_csrf_and_non_owner_email(auth_env: None) -> None:
    client = TestClient(app)
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("stranger@example.com")

    start = client.get("/api/v1/auth/google/login", follow_redirects=False)
    assert "harvish_oauth_state" in start.cookies

    # Wrong CSRF state must be rejected.
    bad_state = client.get("/api/v1/auth/google/callback?code=abc&state=wrong-state")
    assert bad_state.status_code == 400
    assert bad_state.json()["error"]["code"] == "INVALID_OAUTH_STATE"

    # Non-owner Google account must be denied even with a valid state.
    start_again = client.get("/api/v1/auth/google/login", follow_redirects=False)
    state_again = start_again.cookies["harvish_oauth_state"]
    denied = client.get(f"/api/v1/auth/google/callback?code=abc&state={state_again}")
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "OWNER_ACCESS_DENIED"


def test_role_based_rag_privacy_and_invite_revocation(auth_env: None) -> None:
    owner_client = TestClient(app)
    _login_as_owner(owner_client)

    # Seed one indexed document at each of the four privacy tiers.
    samples = [
        ("Public Doc", "portfolio", "PUBLIC", "Harshvardhan portfolio highlights."),
        ("Friends Doc", "ideas", "FRIENDS", "Weekend hangout plan with college friends."),
        ("Private Doc", "goals", "PRIVATE", "Personal diary reflections."),
        ("Secret Doc", "preferences", "SECRET", "Top secret vault note."),
    ]
    for title, category, visibility, content in samples:
        created = owner_client.post(
            "/api/v1/knowledge/documents",
            json={
                "title": title,
                "category": category,
                "visibility": visibility,
                "content": content,
            },
        )
        assert created.status_code == 200
        doc_id = created.json()["document"]["id"]
        assert owner_client.post(f"/api/v1/knowledge/documents/{doc_id}/index").status_code == 200

    # Owner creates a single-use Friend invite code.
    invite_resp = owner_client.post(
        "/api/v1/auth/invites",
        json={"label": "College Friend", "max_uses": 1, "expires_in_days": 7},
    )
    assert invite_resp.status_code == 200
    invite_code = invite_resp.json()["code"]
    invite_id = invite_resp.json()["invite"]["id"]

    # 1. PUBLIC visitor sees ONLY PUBLIC.
    public_client = TestClient(app)
    assert public_client.post("/api/v1/chat", json={"message": "portfolio"}).json()["grounded"]
    assert not public_client.post("/api/v1/chat", json={"message": "hangout"}).json()["grounded"]
    assert not public_client.post("/api/v1/chat", json={"message": "diary"}).json()["grounded"]
    assert not public_client.post("/api/v1/chat", json={"message": "vault"}).json()["grounded"]

    # 2. FRIEND redeems invite code -> sees PUBLIC + FRIENDS, blocked from PRIVATE/SECRET/admin.
    friend_client = TestClient(app)
    redeem = friend_client.post("/api/v1/auth/friend", json={"code": invite_code})
    assert redeem.status_code == 200
    assert redeem.json()["role"] == "FRIEND"

    # Reusing a max_uses=1 code must fail.
    reuse = TestClient(app).post("/api/v1/auth/friend", json={"code": invite_code})
    assert reuse.status_code == 401

    assert friend_client.post("/api/v1/chat", json={"message": "portfolio"}).json()["grounded"]
    assert friend_client.post("/api/v1/chat", json={"message": "hangout"}).json()["grounded"]
    assert not friend_client.post("/api/v1/chat", json={"message": "diary"}).json()["grounded"]
    assert not friend_client.post("/api/v1/chat", json={"message": "vault"}).json()["grounded"]
    assert friend_client.get("/api/v1/knowledge/documents").status_code == 403

    # 3. OWNER sees all four tiers (PUBLIC, FRIENDS, PRIVATE, SECRET).
    for query in ("portfolio", "hangout", "diary", "vault"):
        reply = owner_client.post("/api/v1/chat", json={"message": query}).json()
        assert reply["grounded"] is True
        assert reply["role"] == "OWNER"

    # 4. Revoking the invite immediately kills the Friend's active session.
    revoked = owner_client.delete(f"/api/v1/auth/invites/{invite_id}")
    assert revoked.status_code == 200
    assert revoked.json()["is_revoked"] is True
    assert friend_client.get("/api/v1/auth/me").json()["role"] == "PUBLIC"
    assert not friend_client.post("/api/v1/chat", json={"message": "hangout"}).json()["grounded"]

    # 5. Owner logout revokes the Owner session immediately.
    assert owner_client.post("/api/v1/auth/logout").status_code == 200
    assert owner_client.get("/api/v1/auth/me").json()["role"] == "PUBLIC"
    assert owner_client.get("/api/v1/knowledge/documents").status_code == 401
