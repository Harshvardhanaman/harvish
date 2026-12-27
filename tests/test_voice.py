from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.main import app
from app.voice.tts import DEFAULT_VOICE_KEY, TTSProvider, get_tts_provider, prepare_speech_text

client = TestClient(app)


class FakeVoiceAIProvider(AIProvider):
    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def __init__(self) -> None:
        self.calls: list[tuple[int, str]] = []

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "ok"

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        return [[0.0] * self.embedding_dimensions for _ in texts]

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str) -> str:
        self.calls.append((len(audio_bytes), mime_type))
        return "Tell me about Harshvardhan Aman."


class FakeTTSProvider(TTSProvider):
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def synthesize(self, text: str, voice_key: str = DEFAULT_VOICE_KEY) -> bytes:
        from app.voice.tts import resolve_voice_preset

        resolve_voice_preset(voice_key)
        self.calls.append((text, voice_key))
        return b"ID3-fake-mp3-audio"


@pytest.fixture
def voice_doubles() -> Generator[tuple[FakeVoiceAIProvider, FakeTTSProvider], None, None]:
    ai = FakeVoiceAIProvider()
    tts = FakeTTSProvider()
    app.dependency_overrides[get_ai_provider] = lambda: ai
    app.dependency_overrides[get_tts_provider] = lambda: tts
    yield ai, tts
    app.dependency_overrides.clear()


def test_voice_presets_returns_male_neural_options() -> None:
    response = client.get("/api/v1/voice/presets")

    assert response.status_code == 200
    keys = [item["key"] for item in response.json()]
    assert "jarvis_uk" in keys
    assert "indian_male" in keys


def test_prepare_speech_text_cleans_markdown() -> None:
    cleaned = prepare_speech_text(
        "### Skills\n\nUses **FastAPI** and `pgvector`.\n\n```python\nprint(1)\n```"
    )
    assert cleaned == "Skills Uses FastAPI and pgvector."


def test_transcribe_endpoint_validates_audio_and_uses_provider(
    voice_doubles: tuple[FakeVoiceAIProvider, FakeTTSProvider],
) -> None:
    ai, _tts = voice_doubles

    ok = client.post(
        "/api/v1/voice/transcribe",
        files={"audio": ("clip.webm", b"fake-webm-bytes", "audio/webm;codecs=opus")},
    )
    assert ok.status_code == 200
    assert ok.json() == {
        "text": "Tell me about Harshvardhan Aman.",
        "provider": "fake",
    }
    assert ai.calls == [(15, "audio/webm")]

    bad_type = client.post(
        "/api/v1/voice/transcribe",
        files={"audio": ("script.txt", b"not audio", "text/plain")},
    )
    assert bad_type.status_code == 400
    assert bad_type.json()["error"]["code"] == "UNSUPPORTED_AUDIO_TYPE"


def test_speak_endpoint_returns_mp3_and_blocks_unknown_preset(
    voice_doubles: tuple[FakeVoiceAIProvider, FakeTTSProvider],
) -> None:
    _ai, tts = voice_doubles

    ok = client.post(
        "/api/v1/voice/speak",
        json={"text": "Hello Harshvardhan.", "voice": "jarvis_uk"},
    )
    assert ok.status_code == 200
    assert ok.headers["content-type"] == "audio/mpeg"
    assert ok.content == b"ID3-fake-mp3-audio"
    assert tts.calls == [("Hello Harshvardhan.", "jarvis_uk")]

    bad = client.post(
        "/api/v1/voice/speak",
        json={"text": "Hello", "voice": "unknown_voice"},
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID_VOICE_PRESET"
