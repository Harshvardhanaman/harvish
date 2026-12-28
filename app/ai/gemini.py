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
    """Multi-tier Gemini provider supporting Flash-Lite instant speed & Helium deep thinking."""

    provider_name = "gemini"

    def __init__(
        self,
        api_key: str,
        model_name: str,
        fast_model_name: str = "gemini-3.5-flash-lite",
        embedding_model: str = "gemini-embedding-001",
        embedding_dimensions: int = 768,
    ) -> None:
        self.model_name = model_name
        self.fast_model_name = fast_model_name or model_name
        self.embedding_model = embedding_model
        self.embedding_dimensions = embedding_dimensions
        self._client = genai.Client(api_key=api_key)

    def _raise_provider_error(self, exc: Exception, action: str) -> NoReturn:
        status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        logger.exception("Gemini %s failed (status=%s)", action, status)
        if _is_rate_limit(exc):
            raise AppError(
                "AI_RATE_LIMITED",
                "Gemini free-tier quota limit reached. Switch model tier or retry shortly.",
                status_code=429,
            ) from None
        raise AppError(
            "AI_PROVIDER_ERROR",
            "AI service is temporarily unavailable.",
            status_code=502,
        ) from None

    def resolve_tier(self, tier: str) -> tuple[str, str]:
        """Map UI speed tier ('fast' | 'balanced' | 'deep') to (model_id, thinking_level)."""
        normalized = tier.strip().lower()
        if normalized == "deep":
            return self.model_name, "high"
        if normalized == "balanced":
            return self.model_name, "low"
        return self.fast_model_name, "minimal"

    def _run_interaction(
        self,
        prompt: str,
        system_instruction: str | None,
        model_id: str,
        thinking_level: str,
    ) -> str:
        params: dict[str, Any] = {
            "model": model_id,
            "input": prompt,
            "store": False,
            "generation_config": {"thinking_level": thinking_level},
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

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        model_id, thinking_level = self.resolve_tier("fast")
        return self._run_interaction(prompt, system_instruction, model_id, thinking_level)

    def generate_with_tier(
        self,
        prompt: str,
        system_instruction: str | None = None,
        tier: str = "fast",
    ) -> tuple[str, str]:
        model_id, thinking_level = self.resolve_tier(tier)
        reply = self._run_interaction(prompt, system_instruction, model_id, thinking_level)
        return reply, model_id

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
        """Transcribe raw audio using the ultra-fast Flash-Lite model with minimal thinking."""
        if not audio_bytes:
            return ""

        clean_mime = mime_type.split(";")[0].strip().lower() or "audio/webm"
        encoded = base64.b64encode(audio_bytes).decode("ascii")

        try:
            interaction = self._client.interactions.create(
                model=self.fast_model_name,
                input=[
                    {"type": "text", "text": TRANSCRIBE_PROMPT},
                    {"type": "audio", "data": encoded, "mime_type": clean_mime},
                ],
                generation_config={"thinking_level": "minimal"},
                store=False,
            )
            return (interaction.output_text or "").strip().strip('"').strip()
        except Exception as first_exc:
            if _is_rate_limit(first_exc):
                self._raise_provider_error(first_exc, "transcribe")
            logger.warning(
                "Fast audio interactions fallback triggered (%s); trying generate_content",
                first_exc,
            )

        try:
            response = self._client.models.generate_content(
                model=self.fast_model_name,
                contents=[
                    TRANSCRIBE_PROMPT,
                    types.Part.from_bytes(data=audio_bytes, mime_type=clean_mime),
                ],
            )
            return (response.text or "").strip().strip('"').strip()
        except Exception as exc:
            self._raise_provider_error(exc, "transcribe")
