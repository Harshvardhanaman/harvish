from functools import lru_cache

from app.ai.base import AIProvider
from app.ai.gemini import GeminiProvider
from app.core.config import get_settings
from app.core.errors import AppError


@lru_cache
def _build_gemini_provider(
    api_key: str,
    model_name: str,
    embedding_model: str,
    embedding_dimensions: int,
) -> GeminiProvider:
    return GeminiProvider(
        api_key=api_key,
        model_name=model_name,
        embedding_model=embedding_model,
        embedding_dimensions=embedding_dimensions,
    )


def get_ai_provider() -> AIProvider:
    """Return the active AI provider configured in .env."""
    settings = get_settings()
    key = settings.gemini_api_key.strip()
    if not key or key == "your_gemini_api_key_here":
        raise AppError(
            "AI_NOT_CONFIGURED",
            "GEMINI_API_KEY is missing or still using the placeholder in .env.",
            status_code=503,
        )
    return _build_gemini_provider(
        key,
        settings.gemini_model,
        settings.gemini_embedding_model,
        settings.embedding_dimensions,
    )
