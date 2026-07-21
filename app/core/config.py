"""Application settings loaded from environment / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AI Medical Assistant"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"

    # Async database URL (asyncpg driver).
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/medicalcenter"
    test_database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/medicalcenter_test"

    # JWT
    secret_key: str = "dev_secret_change_me"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # File uploads (hospital documents)
    upload_dir: Path = BASE_DIR / "uploads"

    # Tajikistan geographic bounding box — coordinates outside are rejected.
    tj_lat_min: float = 36.6
    tj_lat_max: float = 41.1
    tj_lon_min: float = 67.3
    tj_lon_max: float = 75.2

    # Emergency number shown when emergency keywords are detected.
    emergency_number: str = "103"

    # CORS: comma-separated allowed origins for the frontend.
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    # Groq LLM (OpenAI-compatible). Comma-separated keys: on a 429/quota error
    # the client fails over to the next key.
    groq_api_keys: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_base_url: str = "https://api.groq.com/openai/v1"

    @property
    def groq_key_list(self) -> list[str]:
        return [k.strip() for k in self.groq_api_keys.split(",") if k.strip()]

    @property
    def sync_database_url(self) -> str:
        """psycopg2 URL for Alembic migrations (sync)."""
        return self.database_url.replace("+asyncpg", "+psycopg2")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
settings.upload_dir.mkdir(parents=True, exist_ok=True)
