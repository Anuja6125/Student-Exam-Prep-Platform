"""Application settings powered by Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Resolve repository root .env (c:\SEPP\.env) and backend/.env
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ROOT_DIR = _BACKEND_DIR.parent


def _normalize_postgres_uri(raw_uri: str) -> str:
    """Normalize PostgreSQL URI for SQLAlchemy psycopg3 and safely encode '@' in passwords."""
    uri = raw_uri.strip()
    if uri.startswith("postgres://"):
        uri = "postgresql+psycopg://" + uri[len("postgres://") :]
    elif uri.startswith("postgresql://"):
        uri = "postgresql+psycopg://" + uri[len("postgresql://") :]

    scheme_sep = "://"
    if scheme_sep not in uri:
        return uri

    scheme, remainder = uri.split(scheme_sep, 1)
    if "@" not in remainder:
        return uri

    userinfo, host_part = remainder.rsplit("@", 1)
    if ":" in userinfo:
        user, password = userinfo.split(":", 1)
        if "@" in password:
            password = quote(password, safe="")
        userinfo = f"{user}:{password}"

    return f"{scheme}{scheme_sep}{userinfo}@{host_part}"


class Settings(BaseSettings):
    """Centralized environment-based configuration for SEPP Backend."""

    model_config = SettingsConfigDict(
        env_file=(_ROOT_DIR / ".env", _BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "SEPP Backend"
    app_version: str = "0.1.0"
    app_env: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"

    # CORS (comma-separated string or list)
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    cors_origin_regex: str | None = None

    # Admin API Authorization (must be set via environment variable in production)
    admin_api_key: str | None = None

    # Supabase PostgreSQL & Auth
    supabase_db_uri: str | None = None
    supabase_url: str | None = None
    supabase_key: str | None = None
    supabase_jwt_secret: str | None = None
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_issuer: str | None = None
    supabase_jwks_url: str | None = None
    supabase_jwks_cache_ttl_seconds: int = 3600

    # AWS S3 Data Lake
    aws_region: str = "ap-south-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    s3_bucket_name: str | None = None

    # File Ingestion Limits
    max_upload_file_size_bytes: int = 50 * 1024 * 1024  # 50 MB
    ingestion_max_retries: int = 2

    # Extraction, Classification, OCR, and Optional Local LLM Providers
    extraction_provider: Literal["local", "gemini", "hybrid"] = "local"
    critic_provider: Literal["local", "gemini", "disabled"] = "local"
    taxonomy_provider: Literal["local", "gemini", "hybrid"] = "local"
    ocr_enabled: bool = True
    ocr_dpi: int = 150

    ollama_enabled: bool = False
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_timeout_seconds: float = 20.0

    # Google Gemini (AI Ingestion Agent)
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_models: Annotated[list[str], NoDecode] = [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]

    @field_validator("gemini_fallback_models", mode="before")
    @classmethod
    def parse_gemini_fallback_models(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [m.strip() for m in value.split(",") if m.strip()]
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @property
    def sqlalchemy_database_uri(self) -> str | None:
        """Return SQLAlchemy-ready PostgreSQL connection URI."""
        if not self.supabase_db_uri:
            return None
        return _normalize_postgres_uri(self.supabase_db_uri)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
