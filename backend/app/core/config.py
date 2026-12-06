"""Centralized environment-based configuration for Project Sentinel."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    APP_NAME: str = "Project Sentinel"
    APP_ENV: Literal["development", "staging", "production", "test"] = "development"
    DEBUG: bool = False
    SECRET_KEY: str = Field(
        default="sentinel-dev-only-secret-change-in-production-32bytes",
        min_length=16,
    )
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"
    CORS_ORIGIN_REGEX: str | None = None

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://sentinel:sentinel_dev_password@localhost:5432/sentinel"
    DATABASE_SYNC_URL: str = "postgresql+psycopg://sentinel:sentinel_dev_password@localhost:5432/sentinel"

    # AI / LLM Providers
    GROQ_API_KEY: str | None = None
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_MODEL: str = "llama-3.3-70b-versatile"

    OPENROUTER_API_KEY: str | None = None
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_MODEL: str = "openai/gpt-4o-mini"
    OPENROUTER_SITE_URL: str = "http://localhost:5173"
    OPENROUTER_APP_NAME: str = "Project Sentinel"

    OLLAMA_ENABLED: bool = False
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3:8b"
    OLLAMA_TIMEOUT_SECONDS: float = 60.0

    LLM_PRIMARY_PROVIDER: Literal["groq", "openrouter", "ollama"] = "groq"
    LLM_TIMEOUT_SECONDS: float = 30.0
    LLM_MAX_RETRIES: int = 2

    # Persistent Memory: Hindsight API
    HINDSIGHT_API_KEY: str | None = None
    HINDSIGHT_BASE_URL: str = "https://api.hindsight.vectorize.io"
    HINDSIGHT_TENANT: str = "default"
    HINDSIGHT_BANK_ID: str = "sentinel-default"
    HINDSIGHT_TIMEOUT_SECONDS: float = 15.0

    # Observability
    PROMETHEUS_URL: str = "http://localhost:9090"
    LOKI_URL: str = "http://localhost:3100"
    TEMPO_URL: str = "http://localhost:3200"
    GRAFANA_URL: str = "http://localhost:3001"
    OTEL_ENDPOINT: str = "http://localhost:4318"

    # Isolated Demo Environment & Fault Lab
    DEMO_API_URL: str = "http://localhost:8001"
    DEMO_WORKER_URL: str = "http://localhost:8002"
    DEMO_POSTGRES_HOST: str = "demo-postgres"
    DEMO_POSTGRES_PORT: int = 5432
    DEMO_CONTROL_TOKEN: str = "sentinel-demo-internal-token"
    TOXIPROXY_URL: str = "http://localhost:8474"
    ENABLE_DOCKER_RECOVERY: bool = False
    DOCKER_PROXY_URL: str | None = None
    DOCKER_ALLOWED_CONTAINERS: str = "sentinel-demo-api,sentinel-demo-worker,sentinel-demo-postgres"

    # Monitoring & Recovery Policy
    AUTO_POLLING_ENABLED: bool = True
    AUTO_POLLING_INTERVAL_SECONDS: int = 15
    ALLOW_LEVEL2_AUTO_RECOVERY: bool = False
    AUTO_HEAL_ON_INCIDENT: bool = False
    DB_RECOVERY_PASSWORD: str = "1234"
    DB_RECOVERY_PASSWORD_ENABLED: bool = True

    # Storage
    REPORTS_DIR: str = "generated_reports"

    @field_validator("GROQ_API_KEY", "OPENROUTER_API_KEY", "HINDSIGHT_API_KEY", "CORS_ORIGIN_REGEX", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def allowed_docker_containers(self) -> set[str]:
        return {c.strip() for c in self.DOCKER_ALLOWED_CONTAINERS.split(",") if c.strip()}

    def safe_provider_summary(self) -> dict[str, object]:
        """Return provider status without ever exposing secrets."""
        return {
            "primary_provider": self.LLM_PRIMARY_PROVIDER,
            "groq": {
                "configured": bool(self.GROQ_API_KEY),
                "model": self.GROQ_MODEL,
                "base_url": self.GROQ_BASE_URL,
            },
            "openrouter": {
                "configured": bool(self.OPENROUTER_API_KEY),
                "model": self.OPENROUTER_MODEL,
                "base_url": self.OPENROUTER_BASE_URL,
            },
            "ollama": {
                "configured": self.OLLAMA_ENABLED,
                "model": self.OLLAMA_MODEL,
                "base_url": self.OLLAMA_BASE_URL,
            },
            "hindsight": {
                "configured": bool(self.HINDSIGHT_API_KEY),
                "base_url": self.HINDSIGHT_BASE_URL,
                "bank_id": self.HINDSIGHT_BANK_ID,
            },
            "ollama_enabled": self.OLLAMA_ENABLED,
        }


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
