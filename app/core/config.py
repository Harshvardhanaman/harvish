from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings loaded from environment variables and .env."""

    app_name: str = "Harvish"
    app_env: str = "development"
    app_debug: bool = True
    enable_api_docs: bool = True
    allowed_origins: str = "http://localhost:8000,http://127.0.0.1:8000"
    database_url: str = ""
    gemini_api_key: str = ""
    # Deep/balanced intelligence model + ultra-fast low-latency model (Flash-Lite).
    gemini_model: str = "gemini-helium"
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-001"
    embedding_dimensions: int = 768
    rag_top_k: int = 4
    rag_min_similarity: float = 0.68
    harvish_prompt_version: str = "v3"
    harvish_drive_folder_id: str = ""
    harvish_drive_credentials_path: str = "credentials.json"
    # Optional inline JSON string used on cloud hosts where no key file sits on disk.
    harvish_drive_credentials_json: str = ""
    # Server-side ImageKit credentials for direct file uploads inside /admin/portfolio.
    imagekit_private_key: str = ""
    imagekit_url_endpoint: str = ""
    secret_key: str = ""
    owner_email: str = ""
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_oauth_redirect_uri: str = "http://127.0.0.1:8000/api/v1/auth/google/callback"
    session_ttl_hours: int = 168
    # Sliding-window per-IP rate limits (requests per 60 seconds).
    rate_limit_enabled: bool = True
    rate_limit_chat_per_min: int = 20
    rate_limit_voice_per_min: int = 15
    rate_limit_auth_per_min: int = 10

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def sqlalchemy_database_url(self) -> str:
        """Convert Neon's postgres/postgresql URL to use the modern psycopg v3 driver."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url


@lru_cache
def get_settings() -> Settings:
    """Cache settings so .env is only read once."""
    return Settings()
