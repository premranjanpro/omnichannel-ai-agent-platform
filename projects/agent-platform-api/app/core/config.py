from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    dev_otp_bypass: bool = True
    app_name: str = "Universal AI Agent Platform"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    cors_origins: str = "http://localhost:3000,http://localhost:5173,http://localhost:5174"
    public_web_url: str = "http://localhost:5174"

    database_url: str = (
        "postgresql+psycopg://ai_agent:CHANGE_ME_LOCAL_ONLY@localhost:5432/ai_agent_platform"
    )
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret_key: str = "CHANGE_ME_DEV_JWT_SECRET_MIN_32_CHARS_LONG"
    encryption_key: str = "CHANGE_ME_DEV_ENCRYPTION_KEY_32_BYTES"
    encryption_key_version: str = "v1"
    previous_encryption_key: str = ""
    jwt_algorithm: str = "HS256"
    enable_local_stdio_mcp: bool = False
    access_token_expire_minutes: int = 60 * 24

    superadmin_email: str = "premranjan.pro@gmail.com"
    superadmin_password: str = "ChangeMeSuperAdmin!2026"
    superadmin_bootstrap_token: str = ""
    superadmin_name: str = "Prem Ranjan (Platform Superuser)"

    llm_provider: str = "mock"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = "mock-gpt-4o"

    embedding_provider: str = "mock"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_oauth_redirect_uri: str = "http://localhost:8000/api/v1/integrations/google/callback"

    s3_bucket: str = ""
    s3_endpoint_url: str = ""
    s3_region: str = "auto"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@agentos.local"

    mcp_stdio_sandbox_enabled: bool = False
    mcp_stdio_require_pinned: bool = False
    mcp_stdio_strict_binary_only: bool = False
    mcp_stdio_docker_image: str = "node:20-alpine"

    meta_app_id: str = ""
    meta_app_secret: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_production_settings(settings: Settings) -> None:
    """Fail fast on startup if APP_ENV=production uses placeholder secrets or insecure dev flags."""
    if (settings.app_env or "development").strip().lower() != "production":
        return
    if settings.dev_otp_bypass:
        raise RuntimeError("SECURITY GATE: dev_otp_bypass must be False when APP_ENV=production")
    for field_name, val in (
        ("jwt_secret_key", settings.jwt_secret_key),
        ("encryption_key", settings.encryption_key),
        ("superadmin_password", settings.superadmin_password),
    ):
        clean = (val or "").strip()
        if len(clean) < 16 or "CHANGE_ME" in clean.upper() or "CHANGEME" in clean.upper():
            raise RuntimeError(f"SECURITY GATE: '{field_name}' is missing or still a placeholder in production")
    if len(settings.jwt_secret_key.strip()) < 32:
        raise RuntimeError("SECURITY GATE: jwt_secret_key must be at least 32 characters in production")
    db_url = (settings.database_url or "").strip()
    if not db_url:
        raise RuntimeError("SECURITY GATE: database_url must not be empty in production")
