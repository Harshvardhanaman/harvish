from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.ai.gemini import GeminiProvider
from app.auth.dependencies import AuthContext, require_owner
from app.auth.permissions import allowed_visibilities_for
from app.db.base import Base
from app.db.models import UserRole
from app.db.session import get_db
from app.main import app

client = TestClient(app)


class TierRecordingProvider(AIProvider):
    provider_name = "fake"
    model_name = "gemini-helium"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def __init__(self) -> None:
        self.tiers_seen: list[str] = []

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "Fast answer."

    def generate_with_tier(
        self,
        prompt: str,
        system_instruction: str | None = None,
        tier: str = "fast",
    ) -> tuple[str, str]:
        self.tiers_seen.append(tier)
        model = "gemini-3.5-flash-lite" if tier == "fast" else "gemini-helium"
        return f"Answered with {tier}.", model

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        return [[1.0] + [0.0] * (self.embedding_dimensions - 1) for _ in texts]


@pytest.fixture
def tier_env() -> Generator[TierRecordingProvider, None, None]:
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

    provider = TierRecordingProvider()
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


def test_gemini_tier_resolution_maps_speed_and_thinking() -> None:
    provider = GeminiProvider(
        api_key="test-key",
        model_name="gemini-helium",
        fast_model_name="gemini-3.5-flash-lite",
    )
    assert provider.resolve_tier("fast") == ("gemini-3.5-flash-lite", "minimal")
    assert provider.resolve_tier("balanced") == ("gemini-helium", "low")
    assert provider.resolve_tier("deep") == ("gemini-helium", "high")


def test_chat_routes_fast_and_deep_model_tiers(tier_env: TierRecordingProvider) -> None:
    created = client.post(
        "/api/v1/knowledge/documents",
        json={
            "title": "Bio",
            "category": "biography",
            "visibility": "PUBLIC",
            "content": "Harshvardhan Aman builds AI systems.",
        },
    ).json()
    doc_id = created["document"]["id"]
    assert client.post(f"/api/v1/knowledge/documents/{doc_id}/index").status_code == 200

    fast_resp = client.post(
        "/api/v1/chat",
        json={"message": "Who is Harshvardhan?", "model_tier": "fast"},
    )
    assert fast_resp.status_code == 200
    assert fast_resp.json()["model"] == "gemini-3.5-flash-lite"
    assert fast_resp.json()["model_tier"] == "fast"

    deep_resp = client.post(
        "/api/v1/chat",
        json={"message": "Analyze his AI architecture.", "model_tier": "deep"},
    )
    assert deep_resp.status_code == 200
    assert deep_resp.json()["model"] == "gemini-helium"
    assert deep_resp.json()["model_tier"] == "deep"
    assert tier_env.tiers_seen == ["fast", "deep"]
