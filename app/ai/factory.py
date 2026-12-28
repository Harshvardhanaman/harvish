from app.ai.base import AIProvider
from app.ai.gemini import GeminiProvider
from app.core.config import get_settings
from app.core.errors import AppError


def get_ai_provider() -> AIProvider:
    """Build the configured AIProvider from environment settings."""
    settings = get_settings()
    api_key = settings.gemini_api_key.strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        raise AppError(
            "AI_NOT_CONFIGURED",
            "GEMINI_API_KEY is missing in .env.",
            status_code=503,
        )
    return GeminiProvider(
        api_key=api_key,
        model_name=settings.gemini_model.strip(),
        fast_model_name=settings.gemini_fast_model.strip(),
        embedding_model=settings.gemini_embedding_model.strip(),
        embedding_dimensions=settings.embedding_dimensions,
    )
