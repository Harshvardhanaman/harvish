from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.google_oauth import OAuthClient, get_oauth_client
from app.core.config import get_settings
from app.db.base import Base
from app.db.models import Conversation, MemoryItem
from app.db.session import get_db
from app.main import app


class FakeOAuthClient(OAuthClient):
    def __init__(self, email: str) -> None:
        self.email = email

    def build_login_url(self, state: str) -> str:
        return f"https://accounts.google.com/fake?state={state}"

    def exchange_code_for_email(self, code: str) -> tuple[str, bool]:
        return self.email, True


class BinTestAIProvider(AIProvider):
    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "Harvish remembers this cleanly."

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        keywords = ("fastapi", "bin")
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
def bin_env(monkeypatch: pytest.MonkeyPatch) -> Generator[Session, None, None]:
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
    app.dependency_overrides[get_ai_provider] = lambda: BinTestAIProvider()
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        get_settings.cache_clear()


def _login_owner(client: TestClient) -> None:
    app.dependency_overrides[get_oauth_client] = lambda: FakeOAuthClient("owner@example.com")
    start = client.get("/api/v1/auth/google/login", follow_redirects=False)
    state = start.cookies["harvish_oauth_state"]
    res = client.get(f"/api/v1/auth/google/callback?code=ok&state={state}")
    assert res.status_code == 200


def test_recycle_bin_3day_retention_restore_and_auto_purge(bin_env: Session) -> None:
    owner = TestClient(app)
    _login_owner(owner)

    # 1. Create a memory and a chat conversation.
    mem = owner.post(
        "/api/v1/memory",
        json={
            "title": "FastAPI Skill",
            "memory_type": "fact",
            "visibility": "PUBLIC",
            "content": "Harshvardhan uses FastAPI.",
        },
    ).json()
    mem_id = mem["id"]

    chat = owner.post("/api/v1/chat", json={"message": "Tell me about FastAPI"}).json()
    conv_id = chat["conversation_id"]

    # 2. Soft-delete both -> removed from active lists, visible in 3-day Recycle Bin.
    assert owner.delete(f"/api/v1/memory/{mem_id}").status_code == 204
    assert owner.delete(f"/api/v1/conversations/{conv_id}").status_code == 204
    assert owner.get("/api/v1/memory").json() == []
    assert owner.get("/api/v1/conversations").json() == []

    mem_trash = owner.get("/api/v1/memory/trash").json()
    conv_trash = owner.get("/api/v1/conversations/trash").json()
    assert len(mem_trash) == 1 and "d " in mem_trash[0]["remaining_label"]
    assert len(conv_trash) == 1 and "d " in conv_trash[0]["remaining_label"]

    # 3. Restore both from Recycle Bin -> back in active lists immediately.
    assert owner.post(f"/api/v1/memory/{mem_id}/restore").status_code == 200
    assert owner.post(f"/api/v1/conversations/{conv_id}/restore").status_code == 200
    assert len(owner.get("/api/v1/memory").json()) == 1
    assert len(owner.get("/api/v1/conversations").json()) == 1

    # 4. Items older than 3 days in the Recycle Bin are purged automatically.
    assert owner.delete(f"/api/v1/memory/{mem_id}").status_code == 204
    assert owner.delete(f"/api/v1/conversations/{conv_id}").status_code == 204

    four_days_ago = datetime.now(UTC) - timedelta(days=4)
    db_mem = bin_env.scalar(select(MemoryItem))
    db_conv = bin_env.scalar(select(Conversation))
    assert db_mem is not None and db_conv is not None
    db_mem.deleted_at = four_days_ago
    db_conv.deleted_at = four_days_ago
    bin_env.commit()

    assert owner.get("/api/v1/memory/trash").json() == []
    assert owner.get("/api/v1/conversations/trash").json() == []
    assert bin_env.scalar(select(MemoryItem)) is None
    assert bin_env.scalar(select(Conversation)) is None


def test_sidebar_tabs_load_chat_and_voice_persona_ui(bin_env: Session) -> None:
    public_client = TestClient(app)
    owner_client = TestClient(app)
    _login_owner(owner_client)

    # Voice Persona UI and JS asset render cleanly on home.
    home = owner_client.get("/")
    assert home.status_code == 200
    assert 'id="voice-overlay"' in home.text
    assert 'id="jarvis-voice-core"' in home.text
    assert "/static/js/voice.js" in home.text
    assert public_client.get("/static/js/voice.js").status_code == 200

    # Owner saves a memory directly from the left sidebar Memory tab.
    mem_panel = owner_client.post(
        "/ui/memory/create",
        data={
            "title": "Sidebar Fact",
            "content": "Built with FastAPI and pgvector.",
            "memory_type": "fact",
            "visibility": "PUBLIC",
        },
    )
    assert mem_panel.status_code == 200
    assert "Sidebar Fact" in mem_panel.text

    # Send a chat turn, then verify it shows in the Chats sidebar & loads back cleanly.
    sent = owner_client.post("/ui/chat/send", data={"message": "FastAPI?", "mode": "factual"})
    assert sent.status_code == 200
    assert sent.headers.get("hx-trigger") == "harvish:sidebar-refresh"

    chats_panel = owner_client.get("/ui/sidebar?tab=chats")
    assert chats_panel.status_code == 200
    assert "FastAPI?" in chats_panel.text

    conv_id = owner_client.get("/api/v1/conversations").json()[0]["id"]
    loaded = owner_client.get(f"/ui/conversations/{conv_id}")
    assert loaded.status_code == 200
    assert f'value="{conv_id}"' in loaded.text
    assert "FastAPI?" in loaded.text
    assert "Harvish remembers this cleanly." in loaded.text

    # Move chat to 3-day Recycle Bin via sidebar, then empty bin.
    trashed = owner_client.post(f"/ui/conversations/{conv_id}/delete")
    assert "kept 3 days" in trashed.text
    bin_tab = owner_client.get("/ui/sidebar?tab=bin")
    assert "FastAPI?" in bin_tab.text
    emptied = owner_client.post("/ui/bin/empty")
    assert "Recycle Bin is empty" in emptied.text

    # Public guests cannot empty the bin or see Owner chats in the sidebar.
    assert public_client.post("/ui/bin/empty").status_code == 401
    pub_sidebar = public_client.get("/ui/sidebar?tab=chats")
    assert "Private History" in pub_sidebar.text
    assert "FastAPI?" not in pub_sidebar.text
