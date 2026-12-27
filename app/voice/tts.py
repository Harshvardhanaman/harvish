import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

import edge_tts

from app.core.errors import AppError

logger = logging.getLogger("harvish.voice.tts")

DEFAULT_VOICE_KEY = "jarvis_uk"
MAX_SPEECH_CHARS = 1200


@dataclass(frozen=True)
class VoicePreset:
    key: str
    voice_id: str
    label: str
    accent: str
    rate: str
    pitch: str


# Strict allowlist of natural, human-sounding male neural voices (zero API cost).
VOICE_PRESETS: dict[str, VoicePreset] = {
    "jarvis_uk": VoicePreset(
        key="jarvis_uk",
        voice_id="en-GB-RyanNeural",
        label="Ryan — Jarvis British Male",
        accent="en-GB",
        rate="+2%",
        pitch="-2Hz",
    ),
    "indian_male": VoicePreset(
        key="indian_male",
        voice_id="en-IN-PrabhatNeural",
        label="Prabhat — Indian English Male",
        accent="en-IN",
        rate="+2%",
        pitch="-1Hz",
    ),
    "warm_us": VoicePreset(
        key="warm_us",
        voice_id="en-US-AndrewMultilingualNeural",
        label="Andrew — Warm Natural Male",
        accent="en-US",
        rate="+0%",
        pitch="-1Hz",
    ),
    "deep_us": VoicePreset(
        key="deep_us",
        voice_id="en-US-ChristopherNeural",
        label="Christopher — Deep Calm Male",
        accent="en-US",
        rate="+0%",
        pitch="-2Hz",
    ),
}


def list_voice_presets() -> list[VoicePreset]:
    return list(VOICE_PRESETS.values())


def resolve_voice_preset(voice_key: str) -> VoicePreset:
    cleaned = voice_key.strip().lower() or DEFAULT_VOICE_KEY
    preset = VOICE_PRESETS.get(cleaned)
    if preset is None:
        raise AppError("INVALID_VOICE_PRESET", "Unsupported voice preset.", status_code=400)
    return preset


def prepare_speech_text(raw_text: str, max_chars: int = MAX_SPEECH_CHARS) -> str:
    """Strip Markdown punctuation so neural TTS sounds natural and conversational."""
    text = re.sub(r"```[\s\S]*?```", " ", raw_text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[-*]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s+", " ", text).strip()

    if len(text) <= max_chars:
        return text

    # Trim cleanly at the last sentence boundary before max_chars.
    clipped = text[:max_chars]
    last_stop = max(clipped.rfind(". "), clipped.rfind("! "), clipped.rfind("? "))
    if last_stop > max_chars // 2:
        return clipped[: last_stop + 1].strip()
    return clipped.rsplit(" ", 1)[0].strip() + "."


class TTSProvider(ABC):
    """Abstract TTS interface so voice synthesis stays swappable and offline-testable."""

    @abstractmethod
    async def synthesize(self, text: str, voice_key: str = DEFAULT_VOICE_KEY) -> bytes:
        """Synthesize natural MP3 speech bytes for the given text and voice preset."""


class EdgeTTSProvider(TTSProvider):
    """Free Microsoft Neural TTS provider delivering human-like male speech."""

    async def synthesize(self, text: str, voice_key: str = DEFAULT_VOICE_KEY) -> bytes:
        preset = resolve_voice_preset(voice_key)
        spoken = prepare_speech_text(text)
        if not spoken:
            raise AppError("EMPTY_SPEECH_TEXT", "No speakable text provided.", status_code=400)

        try:
            communicate = edge_tts.Communicate(
                text=spoken,
                voice=preset.voice_id,
                rate=preset.rate,
                pitch=preset.pitch,
            )
            chunks: list[bytes] = []
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio":
                    data = chunk.get("data")
                    if isinstance(data, bytes):
                        chunks.append(data)
        except Exception:
            logger.exception("Neural TTS synthesis failed for voice=%s", preset.voice_id)
            raise AppError(
                "TTS_PROVIDER_ERROR",
                "Neural voice service is temporarily unavailable.",
                status_code=502,
            ) from None

        audio_bytes = b"".join(chunks)
        if not audio_bytes:
            raise AppError("TTS_EMPTY_AUDIO", "Neural voice returned empty audio.", status_code=502)
        return audio_bytes


def get_tts_provider() -> TTSProvider:
    return EdgeTTSProvider()
