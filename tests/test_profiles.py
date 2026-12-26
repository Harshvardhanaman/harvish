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


class RecordingStyleProvider(AIProvider):
    """Fake provider that records prompts and isolates test topics."""

    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        self.prompts.append(prompt)
        return "Styled Harvish reply."

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        topics = ("fastapi", "mars")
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
def profile_env(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[RecordingStyleProvider, None, None]:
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

    provider = RecordingStyleProvider()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_ai_provider] = lambda: provider
    yield provider
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    get_settings.cache_clear()


def _login_owner(client: TestClient) -> None:
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("owner@example.com")
    start = client.get("/api/v1/auth/google/login", follow_redirects=False)
    state = start.cookies["harvish_oauth_state"]
    res = client.get(f"/api/v1/auth/google/callback?code=ok&state={state}")
    assert res.status_code == 200


def test_profile_crud_and_fail_closed_privacy(
    profile_env: RecordingStyleProvider,
) -> None:
    public_client = TestClient(app)
    owner_client = TestClient(app)
    _login_owner(owner_client)

    # Public visitors cannot list or create style profiles.
    assert public_client.get("/api/v1/profiles").status_code == 401

    # Default visibility must be PRIVATE (fail-closed).
    priv_res = owner_client.post(
        "/api/v1/profiles",
        json={
            "profile_type": "thinking",
            "name": "Private Career Heuristics",
            "summary": "Prioritize role choice and pragmatic growth.",
            "principles": ["Pick high-leverage engineering roles"],
        },
    )
    assert priv_res.status_code == 200
    assert priv_res.json()["visibility"] == "PRIVATE"
    priv_id = priv_res.json()["id"]

    # Public thinking request must NOT see the PRIVATE profile.
    pub_think = public_client.post(
        "/api/v1/chat",
        json={"message": "How would he choose between two offers?", "mode": "thinking"},
    )
    assert pub_think.status_code == 200
    assert pub_think.json()["grounded"] is False
    assert profile_env.prompts == []

    # Owner thinking request DOES see the PRIVATE profile and injects <thinking_profile>.
    owner_think = owner_client.post(
        "/api/v1/chat",
        json={"message": "How would he choose between two offers?", "mode": "thinking"},
    )
    assert owner_think.status_code == 200
    body = owner_think.json()
    assert body["grounded"] is True
    assert body["mode"] == "thinking"
    assert body["sources"][0]["label"] == (
        "Harshvardhan — Thinking Profile (Private Career Heuristics)"
    )
    assert "<thinking_profile>" in profile_env.prompts[-1]

    # Pausing and deleting work cleanly.
    paused = owner_client.patch(f"/api/v1/profiles/{priv_id}", json={"is_active": False})
    assert paused.status_code == 200
    assert paused.json()["is_active"] is False
    after_pause = owner_client.post(
        "/api/v1/chat",
        json={"message": "How would he choose between two offers?", "mode": "thinking"},
    )
    assert after_pause.json()["grounded"] is False

    assert owner_client.delete(f"/api/v1/profiles/{priv_id}").status_code == 204
    assert owner_client.get(f"/api/v1/profiles/{priv_id}").status_code == 404


def test_writing_mode_and_factual_style_guidance(
    profile_env: RecordingStyleProvider,
) -> None:
    public_client = TestClient(app)
    owner_client = TestClient(app)
    _login_owner(owner_client)

    # Create a PUBLIC Writing Style profile.
    writing_res = owner_client.post(
        "/api/v1/profiles",
        json={
            "profile_type": "writing",
            "name": "Clear Builder Voice",
            "visibility": "PUBLIC",
            "summary": "Direct, structured, concrete engineering writing.",
            "principles": ["Lead with specifics", "Keep paragraphs tight"],
            "samples": ["Built and shipped on lean, zero-cost infrastructure."],
            "do_not_rules": ["Never use vague buzzwords"],
        },
    )
    assert writing_res.status_code == 200

    # 1. Factual mode with NO matching docs/memories still returns UNKNOWN (zero LLM call).
    unmatched = public_client.post(
        "/api/v1/chat",
        json={"message": "What is his mars rover serial number?", "mode": "factual"},
    )
    assert unmatched.json()["grounded"] is False
    assert profile_env.prompts == []

    # 2. Writing mode works using the PUBLIC writing profile and injects <writing_profile>.
    draft = public_client.post(
        "/api/v1/chat",
        json={"message": "Write a 2-sentence project intro.", "mode": "writing"},
    )
    assert draft.status_code == 200
    draft_body = draft.json()
    assert draft_body["grounded"] is True
    assert draft_body["mode"] == "writing"
    assert draft_body["sources"][0]["label"] == (
        "Harshvardhan — Writing Profile (Clear Builder Voice)"
    )
    assert "<writing_profile>" in profile_env.prompts[-1]

    # 3. Factual mode WITH a matching memory attaches the writing profile as <style_guidance>.
    owner_client.post(
        "/api/v1/memory",
        json={
            "title": "Backend Framework",
            "memory_type": "fact",
            "visibility": "PUBLIC",
            "content": "Harshvardhan builds APIs using FastAPI.",
        },
    )
    factual = public_client.post(
        "/api/v1/chat",
        json={"message": "Does he use FastAPI?", "mode": "factual"},
    )
    assert factual.status_code == 200
    assert factual.json()["grounded"] is True
    assert "<style_guidance>" in profile_env.prompts[-1]
    assert "Never use vague buzzwords" in profile_env.prompts[-1]
