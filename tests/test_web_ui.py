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
from app.web.markdown import render_safe_markdown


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
        return "He builds **FastAPI** backends:\n\n- Clean Python\n- `pgvector`"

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


def test_home_renders_clean_gemini_clay_glass_ui_and_assets(web_env: None) -> None:
    client = TestClient(app)

    home = client.get("/")
    assert home.status_code == 200
    assert "Harvish" in home.text
    assert 'data-role="PUBLIC"' in home.text
    assert 'id="header-model-select"' in home.text
    assert 'id="theme-toggle"' in home.text
    assert 'id="close-voice-overlay"' in home.text
    assert "/static/css/clay.css" in home.text
    assert 'hx-post="/ui/chat/send"' in home.text
    # Ensure clutter badges are removed from main canvas.
    assert "Accessible Docs" not in home.text
    assert "SQL-Enforced Privacy" not in home.text

    css = client.get("/static/css/clay.css")
    assert css.status_code == 200
    assert "html.dark" in css.text


def test_safe_markdown_formats_and_blocks_xss() -> None:
    rendered = str(
        render_safe_markdown(
            "### Stack\n\nUses **FastAPI** and `pgvector`.\n\n- Safe <script>alert(1)</script>"
        )
    )
    assert "<h4>Stack</h4>" in rendered
    assert "<strong>FastAPI</strong>" in rendered
    assert '<code class="md-code">pgvector</code>' in rendered
    assert "<script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered


def test_htmx_chat_renders_clean_markdown_without_source_clutter_and_escapes_xss(
    web_env: None,
) -> None:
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
    reply = public_client.post(
        "/ui/chat/send",
        data={
            "message": "Does he use FastAPI? <script>alert(1)</script>",
            "mode": "factual",
            "model_tier": "fast",
        },
    )
    assert reply.status_code == 200
    assert "<strong>FastAPI</strong>" in reply.text
    assert '<code class="md-code">pgvector</code>' in reply.text
    # Source footer should stay hidden in the chat UI.
    assert "Harshvardhan — Memory: Fact (API Framework)" not in reply.text
    assert 'hx-swap-oob="true"' in reply.text
    assert "<script>alert(1)</script>" not in reply.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in reply.text

    reset = public_client.post("/ui/chat/reset")
    assert reset.status_code == 200
    assert 'id="welcome-state"' in reset.text


def test_ui_friend_modal_and_owner_oauth_redirect(web_env: None) -> None:
    owner_client = TestClient(app)
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("owner@example.com")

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
    assert 'data-role="OWNER"' in owner_home.text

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
    assert 'data-role="FRIEND"' in friend_client.get("/").text

    out = friend_client.post("/ui/auth/logout", follow_redirects=False)
    assert out.status_code == 303
    assert 'data-role="PUBLIC"' in friend_client.get("/").text
