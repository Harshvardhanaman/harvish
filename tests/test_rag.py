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
from app.db.base import Base
from app.db.models import UserRole
from app.db.session import get_db
from app.main import app
from app.rag.chunker import chunk_text

client = TestClient(app)


class KeywordEmbedProvider(AIProvider):
    """Deterministic fake embedder that maps topics to separate vector axes."""

    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "ok"

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        keywords = ("python", "fastapi", "secret", "salary")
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


@pytest.fixture(autouse=True)
def isolated_rag_env() -> Generator[None, None, None]:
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
    app.dependency_overrides[get_ai_provider] = lambda: KeywordEmbedProvider()
    app.dependency_overrides[require_owner] = lambda: AuthContext(
        role=UserRole.OWNER,
        subject="owner@test.local",
        allowed_visibilities=allowed_visibilities_for(UserRole.OWNER),
    )
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)


def test_chunk_text_preserves_paragraphs_and_splits_long_text() -> None:
    text = "First paragraph.\n\nSecond paragraph.\n\n" + ("word " * 120).strip()
    chunks = chunk_text(text, chunk_size=120, chunk_overlap=20)

    assert len(chunks) >= 3
    assert "First paragraph." in chunks[0]
    assert all(len(c) <= 130 for c in chunks)


def test_index_and_search_enforces_visibility_boundary() -> None:
    public_doc = client.post(
        "/api/v1/knowledge/documents",
        json={
            "title": "Public Skills",
            "category": "skills",
            "visibility": "PUBLIC",
            "content": "Harshvardhan builds backend APIs with Python and FastAPI.",
        },
    ).json()["document"]["id"]

    private_doc = client.post(
        "/api/v1/knowledge/documents",
        json={
            "title": "Private Notes",
            "category": "preferences",
            "visibility": "PRIVATE",
            "content": "My secret salary expectations are completely private.",
        },
    ).json()["document"]["id"]

    idx_pub = client.post(f"/api/v1/knowledge/documents/{public_doc}/index")
    idx_priv = client.post(f"/api/v1/knowledge/documents/{private_doc}/index")
    assert idx_pub.status_code == 200 and idx_pub.json()["chunks_indexed"] == 1
    assert idx_priv.status_code == 200 and idx_priv.json()["chunks_indexed"] == 1

    # Public search asking directly for "secret salary" must NEVER return the PRIVATE doc.
    public_search = client.post(
        "/api/v1/knowledge/search",
        json={
            "query": "secret salary",
            "allowed_visibilities": ["PUBLIC"],
            "min_similarity": 0.1,
        },
    )
    assert public_search.status_code == 200
    assert public_search.json() == []

    # Public search for "Python FastAPI" returns the PUBLIC doc cleanly.
    skills_search = client.post(
        "/api/v1/knowledge/search",
        json={"query": "Python FastAPI", "allowed_visibilities": ["PUBLIC"]},
    )
    assert skills_search.status_code == 200
    hits = skills_search.json()
    assert len(hits) == 1
    assert hits[0]["document_title"] == "Public Skills"
    assert hits[0]["similarity"] == 1.0
