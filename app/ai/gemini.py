import logging
from typing import Any

from google import genai

from app.ai.base import AIProvider
from app.core.errors import AppError

logger = logging.getLogger("harvish.ai.gemini")


class GeminiProvider(AIProvider):
    """Gemini implementation using the official Google GenAI Interactions API."""

    provider_name = "gemini"

    def __init__(self, api_key: str, model_name: str) -> None:
        self.model_name = model_name
        self._client = genai.Client(api_key=api_key)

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
            status = getattr(exc, "code", None)
            logger.exception("Gemini request failed (status=%s)", status)
            if status == 429:
                raise AppError(
                    "AI_RATE_LIMITED",
                    "Harvish is busy right now. Please try again in a moment.",
                    status_code=429,
                ) from None
            raise AppError(
                "AI_PROVIDER_ERROR",
                "AI service is temporarily unavailable.",
                status_code=502,
            ) from None

        reply = (interaction.output_text or "").strip()
        if not reply:
            raise AppError("AI_EMPTY_RESPONSE", "AI returned an empty reply.", status_code=502)
        return reply
