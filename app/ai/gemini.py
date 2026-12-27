import base64
import logging
import math
from typing import Any, NoReturn

from google import genai
from google.genai import types

from app.ai.base import AIProvider
from app.core.errors import AppError

logger = logging.getLogger("harvish.ai.gemini")
EMBED_BATCH_SIZE = 100

TRANSCRIBE_PROMPT = (
    "Transcribe the user's spoken audio accurately into clean text. "
    "The speaker may use Indian English, standard English, or natural Hinglish. "
    "Accurately recognize the names 'Harvish' (the AI assistant) and "
    "'Harshvardhan Aman' whenever spoken. "
    "Return ONLY the exact transcribed text with clean punctuation—"
    "no commentary, no quotes, and no extra labels. "
    "If the audio is silent or contains no speech, return an empty string."
)


def _l2_normalize(vector: list[float]) -> list[float]:
    """Scale truncated Matryoshka vectors to unit length for accurate cosine similarity."""
    norm = math.sqrt(sum(v * v for v in vector))
    return [v / norm for v in vector] if norm > 0 else vector


def _is_rate_limit(exc: Exception) -> bool:
    status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return status == 429 or "429" in str(exc)


class GeminiProvider(AIProvider):
    """Gemini implementation using the official Google GenAI SDK."""

    provider_name = "gemini"

    def __init__(
        self,
        api_key: str,
        model_name: str,
        embedding_model: str = "gemini-embedding-001",
        embedding_dimensions: int = 768,
    ) -> None:
        self.model_name = model_name
        self.embedding_model = embedding_model
        self.embedding_dimensions = embedding_dimensions
        self._client = genai.Client(api_key=api_key)

    def _raise_provider_error(self, exc: Exception, action: str) -> NoReturn:
        status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        logger.exception("Gemini %s failed (status=%s)", action, status)
        if _is_rate_limit(exc):
            raise AppError(
                "AI_RATE_LIMITED",
                "Gemini free-tier quota limit reached. Wait for reset or switch GEMINI_MODEL.",
                status_code=429,
            ) from None
        raise AppError(
            "AI_PROVIDER_ERROR",
            "AI service is temporarily unavailable.",
            status_code=502,
        ) from None

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        params: dict[str, Any] = {
            "model": self.model_name,
            "input": prompt,
            # Keep calls stateless and opt out of server-side interaction storage.
            "store": False,
        }
        if system_instruction:
            params["system_instruction"] = system_instruction

        try:
            interaction = self._client.interactions.create(**params)
        except Exception as exc:
            self._raise_provider_error(exc, "generate")

        reply = (interaction.output_text or "").strip()
        if not reply:
            raise AppError("AI_EMPTY_RESPONSE", "AI returned an empty reply.", status_code=502)
        return reply

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        if not texts:
            return []

        vectors: list[list[float]] = []
        config = types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=self.embedding_dimensions,
        )

        # Gemini accepts up to 100 strings per embed_content batch.
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            batch = texts[start : start + EMBED_BATCH_SIZE]
            try:
                response = self._client.models.embed_content(
                    model=self.embedding_model,
                    contents=batch,
                    config=config,
                )
            except Exception as exc:
                self._raise_provider_error(exc, "embed")

            for item in response.embeddings or []:
                if not item.values:
                    raise AppError("AI_EMPTY_EMBEDDING", "Empty embedding returned.", 502)
                vectors.append(_l2_normalize(list(item.values)))

        return vectors

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str) -> str:
        """Listen to raw audio directly via Gemini for natural accent & name accuracy."""
        if not audio_bytes:
            return ""

        clean_mime = mime_type.split(";")[0].strip().lower() or "audio/webm"
        encoded = base64.b64encode(audio_bytes).decode("ascii")

        try:
            interaction = self._client.interactions.create(
                model=self.model_name,
                input=[
                    {"type": "text", "text": TRANSCRIBE_PROMPT},
                    {"type": "audio", "data": encoded, "mime_type": clean_mime},
                ],
                store=False,
            )
            return (interaction.output_text or "").strip().strip('"').strip()
        except Exception as first_exc:
            # Never waste a second call if Gemini already returned 429 rate-limited.
            if _is_rate_limit(first_exc):
                self._raise_provider_error(first_exc, "transcribe")
            logger.warning(
                "Gemini interactions audio fallback triggered (%s); trying generate_content",
                first_exc,
            )

        try:
            response = self._client.models.generate_content(
                model=self.model_name,
                contents=[
                    TRANSCRIBE_PROMPT,
                    types.Part.from_bytes(data=audio_bytes, mime_type=clean_mime),
                ],
            )
            return (response.text or "").strip().strip('"').strip()
        except Exception as exc:
            self._raise_provider_error(exc, "transcribe")
