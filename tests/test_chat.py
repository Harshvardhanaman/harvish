from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.dependencies import AuthContext, require_owner
from app.auth.permissions import allowed_visibilities_for
from app.core.config import get_settings
from app.db.base import Base
from app.db.models import UserRole
from app.db.session import get_db
from app.main import app
from app.rag.pipeline import UNKNOWN_REPLY

client = TestClient(app)


class RecordingAIProvider(AIProvider):
    """Fake provider that records prompts and uses deterministic topic vectors."""

    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def __init__(self) -> None:
        self.generate_calls: list[tuple[str, str | None]] = []

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        self.generate_calls.append((prompt, system_instruction))
        return "He builds backend APIs with Python and FastAPI."

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        keywords = ("python", "fastapi", "secret", "mars")
        vectors: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            vec = [0.0] * self.embedding_dimensions
            for idx, word in enumerate(keywords):
                if word in lower:
                    vec[idx] = 1.0
            if not any(vec):
                vec[-1] = 1.0
            vectors.append(vec)
        return vectors


@pytest.fixture
def fake_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[RecordingAIProvider, None, None]:
    monkeypatch.setenv("HARVISH_PROMPT_VERSION", "v3")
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

    provider = RecordingAIProvider()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_ai_provider] = lambda: provider
    app.dependency_overrides[require_owner] = lambda: AuthContext(
        role=UserRole.OWNER,
        subject="owner@test.local",
        allowed_visibilities=allowed_visibilities_for(UserRole.OWNER),
    )
    yield provider
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    get_settings.cache_clear()


def _seed_doc(title: str, category: str, visibility: str, content: str) -> None:
    created = client.post(
        "/api/v1/knowledge/documents",
        json={
            "title": title,
            "category": category,
            "visibility": visibility,
            "content": content,
        },
    )
    doc_id = created.json()["document"]["id"]
    indexed = client.post(f"/api/v1/knowledge/documents/{doc_id}/index")
    assert indexed.status_code == 200


def test_chat_answers_from_public_rag_with_citations(fake_provider: RecordingAIProvider) -> None:
    _seed_doc(
        title="Backend Stack",
        category="skills",
        visibility="PUBLIC",
        content="Harshvardhan builds backend APIs with Python and FastAPI.",
    )

    response = client.post("/api/v1/chat", json={"message": "  Does he use Python and FastAPI?  "})

    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] is True
    assert body["role"] == "PUBLIC"
    assert body["mode"] == "factual"
    assert body["model_tier"] == "fast"
    assert body["prompt_version"] == "v3"
    assert body["reply"] == "He builds backend APIs with Python and FastAPI."
    assert body["sources"] == [
        {
            "label": "Harshvardhan — Skills (Backend Stack)",
            "category": "skills",
            "title": "Backend Stack",
        }
    ]
    assert len(fake_provider.generate_calls) == 1
    sent_prompt, sent_system = fake_provider.generate_calls[0]
    assert "<retrieved_context>" in sent_prompt
    assert sent_system is not None
    assert "Harshvardhan Aman is your creator and boss" in sent_system


def test_chat_returns_unknown_fallback_and_blocks_private_docs(
    fake_provider: RecordingAIProvider,
) -> None:
    _seed_doc(
        title="Private Diary",
        category="preferences",
        visibility="PRIVATE",
        content="This secret note must never leak to public chat.",
    )

    response = client.post("/api/v1/chat", json={"message": "Tell me his secret note"})

    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] is False
    assert body["role"] == "PUBLIC"
    assert body["mode"] == "factual"
    assert body["prompt_version"] == "v3"
    assert body["reply"] == UNKNOWN_REPLY
    assert body["sources"] == []
    assert fake_provider.generate_calls == []


def test_chat_rejects_blank_message(fake_provider: RecordingAIProvider) -> None:
    response = client.post("/api/v1/chat", json={"message": "   "})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_chat_rejects_overlong_message(fake_provider: RecordingAIProvider) -> None:
    response = client.post("/api/v1/chat", json={"message": "a" * 2001})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
