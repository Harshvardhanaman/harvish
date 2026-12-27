from fastapi import APIRouter, Depends, File, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.core.errors import AppError
from app.voice.tts import (
    DEFAULT_VOICE_KEY,
    TTSProvider,
    get_tts_provider,
    list_voice_presets,
)

router = APIRouter(prefix="/voice", tags=["voice"])

MAX_AUDIO_BYTES = 5_000_000  # 5 MB safety cap (~2+ minutes of compressed WebM speech)
ALLOWED_AUDIO_MIMES = {
    "audio/webm",
    "audio/ogg",
    "audio/mp4",
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
}


class VoicePresetItem(BaseModel):
    key: str
    label: str
    accent: str


class TranscribeResponse(BaseModel):
    text: str
    provider: str


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    voice: str = Field(default=DEFAULT_VOICE_KEY, min_length=1, max_length=32)

    @field_validator("text")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Speech text cannot be blank.")
        return cleaned


@router.get("/presets", response_model=list[VoicePresetItem])
def get_voice_presets() -> list[VoicePresetItem]:
    """Return available natural male neural voice presets."""
    return [
        VoicePresetItem(key=p.key, label=p.label, accent=p.accent)
        for p in list_voice_presets()
    ]


@router.post("/transcribe", response_model=TranscribeResponse)
async def transcribe_voice(
    audio: UploadFile = File(...),
    provider: AIProvider = Depends(get_ai_provider),
) -> TranscribeResponse:
    """Transcribe natural user speech directly with Gemini multimodal audio."""
    raw_mime = (audio.content_type or "audio/webm").split(";")[0].strip().lower()
    if raw_mime not in ALLOWED_AUDIO_MIMES:
        raise AppError(
            "UNSUPPORTED_AUDIO_TYPE",
            "Unsupported audio format. Record WebM, OGG, MP4, MP3, or WAV audio.",
            status_code=400,
        )

    audio_bytes = await audio.read(MAX_AUDIO_BYTES + 1)
    if not audio_bytes:
        raise AppError("EMPTY_AUDIO", "Recorded audio clip was empty.", status_code=400)
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise AppError("AUDIO_TOO_LARGE", "Audio clip exceeds the 5 MB limit.", status_code=413)

    transcript = await run_in_threadpool(provider.transcribe_audio, audio_bytes, raw_mime)
    return TranscribeResponse(text=transcript, provider=provider.provider_name)


@router.post("/speak")
async def speak_voice(
    payload: SpeakRequest,
    tts_provider: TTSProvider = Depends(get_tts_provider),
) -> Response:
    """Synthesize a human-like male MP3 reply via Neural TTS."""
    audio_bytes = await tts_provider.synthesize(payload.text, voice_key=payload.voice)
    return Response(
        content=audio_bytes,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )
