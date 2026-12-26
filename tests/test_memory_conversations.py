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


class RecordingMemoryAIProvider(AIProvider):
    """Deterministic embedder that records prompts and separates test topics."""

    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        self.prompts.append(prompt)
        return "Grounded memory answer."

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        topics = ("food", "salary", "python", "astronomy")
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
def memory_env(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[RecordingMemoryAIProvider, None, None]:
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

    provider = RecordingMemoryAIProvider()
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


def test_memory_crud_privacy_and_pause_forget(
    memory_env: RecordingMemoryAIProvider,
) -> None:
    public_client = TestClient(app)
    owner_client = TestClient(app)
    _login_owner(owner_client)

    # Unauthenticated callers cannot manage memories.
    assert public_client.get("/api/v1/memory").status_code == 401

    # Owner creates one PUBLIC memory and one default (PRIVATE) memory.
    pub_mem = owner_client.post(
        "/api/v1/memory",
        json={
            "title": "Favorite Dish",
            "memory_type": "preference",
            "visibility": "PUBLIC",
            "content": "Harshvardhan's favorite food is Mutton Pullao.",
        },
    )
    assert pub_mem.status_code == 200
    pub_id = pub_mem.json()["id"]

    priv_mem = owner_client.post(
        "/api/v1/memory",
        json={
            "title": "Compensation Target",
            "memory_type": "decision",
            "content": "Private salary expectation note.",
        },
    )
    assert priv_mem.status_code == 200
    assert priv_mem.json()["visibility"] == "PRIVATE"

    # Public chat sees PUBLIC memory and cites it, but is blocked from PRIVATE memory.
    pub_reply = public_client.post("/api/v1/chat", json={"message": "What is his favorite food?"})
    assert pub_reply.status_code == 200
    body = pub_reply.json()
    assert body["grounded"] is True
    assert body["sources"][0]["label"] == "Harshvardhan — Memory: Preference (Favorite Dish)"

    blocked = public_client.post("/api/v1/chat", json={"message": "What is his salary?"})
    assert blocked.json()["grounded"] is False

    # Owner sees PRIVATE memory cleanly.
    owner_reply = owner_client.post("/api/v1/chat", json={"message": "What is his salary?"})
    assert owner_reply.json()["grounded"] is True

    # Pausing (is_active=False) removes the memory from retrieval immediately.
    paused = owner_client.patch(f"/api/v1/memory/{pub_id}", json={"is_active": False})
    assert paused.status_code == 200
    assert paused.json()["is_active"] is False
    after_pause = public_client.post("/api/v1/chat", json={"message": "favorite food"})
    assert after_pause.json()["grounded"] is False

    # Re-activating and editing content re-embeds automatically.
    edited = owner_client.patch(
        f"/api/v1/memory/{pub_id}",
        json={"is_active": True, "content": "He loves Python backends."},
    )
    assert edited.status_code == 200
    re_embedded = public_client.post("/api/v1/chat", json={"message": "Tell me about python"})
    assert re_embedded.json()["grounded"] is True

    # Deleting permanently forgets the memory.
    assert owner_client.delete(f"/api/v1/memory/{pub_id}").status_code == 204
    after_delete = public_client.post("/api/v1/chat", json={"message": "python"})
    assert after_delete.json()["grounded"] is False


def test_conversation_logging_multi_turn_and_unanswered_queue(
    memory_env: RecordingMemoryAIProvider,
) -> None:
    public_client = TestClient(app)
    owner_client = TestClient(app)
    _login_owner(owner_client)

    owner_client.post(
        "/api/v1/memory",
        json={
            "title": "Core Language",
            "memory_type": "fact",
            "visibility": "PUBLIC",
            "content": "Harshvardhan writes clean Python APIs.",
        },
    )

    # Turn 1 (grounded) creates a conversation.
    turn1 = public_client.post("/api/v1/chat", json={"message": "Does he use Python?"})
    assert turn1.status_code == 200
    conv_id = turn1.json()["conversation_id"]

    # Turn 2 (same conversation_id) includes <conversation_history> in the prompt.
    turn2 = public_client.post(
        "/api/v1/chat",
        json={"message": "Tell me more about Python.", "conversation_id": conv_id},
    )
    assert turn2.status_code == 200
    assert turn2.json()["conversation_id"] == conv_id
    assert "<conversation_history>" in memory_env.prompts[-1]
    assert "Does he use Python?" in memory_env.prompts[-1]

    # Turn 3 (unanswerable) gets logged with grounded=False into the gap queue.
    turn3 = public_client.post(
        "/api/v1/chat",
        json={"message": "What is his astronomy telescope model?", "conversation_id": conv_id},
    )
    assert turn3.status_code == 200
    assert turn3.json()["grounded"] is False

    # Owner inspects the unanswered-questions queue and full conversation history.
    gaps = owner_client.get("/api/v1/conversations/unanswered")
    assert gaps.status_code == 200
    gap_list = gaps.json()
    assert len(gap_list) == 1
    assert gap_list[0]["question"] == "What is his astronomy telescope model?"
    assert gap_list[0]["conversation_id"] == conv_id

    detail = owner_client.get(f"/api/v1/conversations/{conv_id}")
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) == 6

    # Owner deletes the conversation cleanly.
    assert owner_client.delete(f"/api/v1/conversations/{conv_id}").status_code == 204
    assert owner_client.get(f"/api/v1/conversations/{conv_id}").status_code == 404


def test_conversation_isolation_blocks_cross_role_hijacking(
    memory_env: RecordingMemoryAIProvider,
) -> None:
    public_client = TestClient(app)
    owner_client = TestClient(app)
    _login_owner(owner_client)

    owner_turn = owner_client.post("/api/v1/chat", json={"message": "Private owner chat"})
    owner_conv_id = owner_turn.json()["conversation_id"]

    # Public visitor cannot inspect logs OR continue the Owner's conversation.
    assert public_client.get("/api/v1/conversations").status_code == 401
    hijack = public_client.post(
        "/api/v1/chat",
        json={"message": "Sneak into owner thread", "conversation_id": owner_conv_id},
    )
    assert hijack.status_code == 403
    assert hijack.json()["error"]["code"] == "CONVERSATION_ACCESS_DENIED"
