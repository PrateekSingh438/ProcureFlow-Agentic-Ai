"""Validated application configuration."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, PostgresDsn, RedisDsn, UrlConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict

AsyncPostgresDsn = Annotated[
    PostgresDsn,
    UrlConstraints(allowed_schemes=["postgresql+asyncpg"]),
]


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables.

    Dependency URLs are deliberately required. A misconfigured service should
    fail during startup instead of appearing healthy with implicit credentials.
    """

    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    app_name: str = "ProcureFlow API"
    app_environment: Literal["development", "test", "staging", "production"] = "development"
    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    dependency_connect_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    database_url: AsyncPostgresDsn
    redis_url: RedisDsn


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide validated settings instance."""

    return Settings()  # type: ignore[call-arg]  # values are populated by pydantic-settings
