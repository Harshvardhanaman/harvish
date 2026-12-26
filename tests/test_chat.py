from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.main import app

client = TestClient(app)


class FakeAIProvider(AIProvider):
    """Lightweight test double so unit tests never spend real Gemini quota."""

    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return f"Echo: {prompt}"

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        return [[0.0] * self.embedding_dimensions for _ in texts]


@pytest.fixture(autouse=True)
def override_ai_provider() -> Generator[None, None, None]:
    app.dependency_overrides[get_ai_provider] = lambda: FakeAIProvider()
    yield
    app.dependency_overrides.clear()


def test_chat_returns_provider_reply() -> None:
    response = client.post("/api/v1/chat", json={"message": "  Hello Harvish  "})

    assert response.status_code == 200
    assert response.json() == {
        "reply": "Echo: Hello Harvish",
        "provider": "fake",
        "model": "fake-model",
    }


def test_chat_rejects_blank_message() -> None:
    response = client.post("/api/v1/chat", json={"message": "   "})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_chat_rejects_overlong_message() -> None:
    response = client.post("/api/v1/chat", json={"message": "a" * 2001})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
