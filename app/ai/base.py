from abc import ABC, abstractmethod

from app.core.errors import AppError


class AIProvider(ABC):
    """Common interface so Harvish is never locked to one AI vendor."""

    provider_name: str
    model_name: str
    embedding_model: str
    embedding_dimensions: int

    @abstractmethod
    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        """Return a text reply for the given prompt."""

    @abstractmethod
    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        """Return one embedding vector per input string."""

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str) -> str:
        """Optional multimodal speech transcription override for audio-capable models."""
        raise AppError(
            "VOICE_TRANSCRIBE_UNSUPPORTED",
            "Active AI provider does not support audio transcription.",
            status_code=501,
        )
