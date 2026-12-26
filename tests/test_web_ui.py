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


class WebTestAIProvider(AIProvider):
    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "Harshvardhan builds backend APIs with FastAPI."

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        topics = ("fastapi", "secret")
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
def web_env(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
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
    app.dependency_overrides[get_ai_provider] = lambda: WebTestAIProvider()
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


def test_home_renders_claymorphism_ui_and_static_assets(web_env: None) -> None:
    client = TestClient(app)

    home = client.get("/")
    assert home.status_code == 200
    assert "Harvish" in home.text
    assert "PUBLIC ACCESS" in home.text
    assert "/static/css/clay.css" in home.text
    assert 'hx-post="/ui/chat/send"' in home.text

    css = client.get("/static/css/clay.css")
    assert css.status_code == 200
    assert ".clay-card" in css.text


def test_htmx_chat_renders_citations_and_escapes_xss(web_env: None) -> None:
    owner_client = TestClient(app)
    _login_owner(owner_client)
    owner_client.post(
        "/api/v1/memory",
        json={
            "title": "API Framework",
            "memory_type": "fact",
            "visibility": "PUBLIC",
            "content": "Harshvardhan builds backend APIs with FastAPI.",
        },
    )

    public_client = TestClient(app)
    # 1. Grounded public question renders citation chip and OOB conversation_id.
    reply = public_client.post(
        "/ui/chat/send",
        data={"message": "Does he use FastAPI? <script>alert(1)</script>", "mode": "factual"},
    )
    assert reply.status_code == 200
    assert "Harshvardhan — Memory: Fact (API Framework)" in reply.text
    assert 'hx-swap-oob="true"' in reply.text
    # Raw <script> tag MUST be HTML-escaped by Jinja2 autoescape.
    assert "<script>alert(1)</script>" not in reply.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in reply.text

    # 2. Reset returns the welcome state and clears conversation_id.
    reset = public_client.post("/ui/chat/reset")
    assert reset.status_code == 200
    assert 'id="welcome-state"' in reset.text


def test_ui_friend_modal_and_owner_oauth_redirect(web_env: None) -> None:
    owner_client = TestClient(app)
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("owner@example.com")

    # 1. Owner Google Sign-In with ?next=/ redirects cleanly back to /.
    start = owner_client.get("/api/v1/auth/google/login?next=/", follow_redirects=False)
    assert start.status_code == 302
    state = start.cookies["harvish_oauth_state"]
    callback = owner_client.get(
        f"/api/v1/auth/google/callback?code=ok&state={state}",
        follow_redirects=False,
    )
    assert callback.status_code == 302
    assert callback.headers["location"] == "/"

    owner_home = owner_client.get("/")
    assert "OWNER ACCESS" in owner_home.text

    # 2. Open redirects like //evil.com MUST be ignored (falls back to JSON response).
    evil_client = TestClient(app)
    evil_start = evil_client.get(
        "/api/v1/auth/google/login?next=//evil.com",
        follow_redirects=False,
    )
    evil_state = evil_start.cookies["harvish_oauth_state"]
    evil_cb = evil_client.get(
        f"/api/v1/auth/google/callback?code=ok&state={evil_state}",
        follow_redirects=False,
    )
    assert evil_cb.status_code == 200
    assert evil_cb.json()["role"] == "OWNER"

    # 3. Friend login via HTMX modal sets cookie and returns HX-Redirect: /.
    invite = owner_client.post(
        "/api/v1/auth/invites",
        json={"label": "UI Friend", "max_uses": 1, "expires_in_days": 7},
    )
    raw_code = invite.json()["code"]

    friend_client = TestClient(app)
    bad = friend_client.post("/ui/auth/friend", data={"code": "WRONG-CODE"})
    assert bad.status_code == 200
    assert "invalid or expired" in bad.text.lower()

    good = friend_client.post("/ui/auth/friend", data={"code": raw_code})
    assert good.status_code == 200
    assert good.headers["hx-redirect"] == "/"
    assert "FRIEND ACCESS" in friend_client.get("/").text

    # 4. UI logout revokes session and redirects to / as PUBLIC.
    out = friend_client.post("/ui/auth/logout", follow_redirects=False)
    assert out.status_code == 303
    assert "PUBLIC ACCESS" in friend_client.get("/").text
