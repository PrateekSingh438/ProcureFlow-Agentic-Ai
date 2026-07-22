"""Validated application configuration."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AnyUrl, Field, SecretStr, UrlConstraints, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DatabaseDsn = Annotated[
    AnyUrl,
    UrlConstraints(
        allowed_schemes=["postgresql", "postgresql+asyncpg", "sqlite", "sqlite+aiosqlite"]
    ),
]
CacheDsn = Annotated[
    AnyUrl,
    UrlConstraints(allowed_schemes=["redis", "rediss", "memory"]),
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
    rate_limit_requests: int = Field(default=300, ge=1, le=100_000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    max_request_body_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    enable_demo_vendor_channel: bool = False

    database_url: DatabaseDsn
    redis_url: CacheDsn

    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = Field(default="procureflow-api", min_length=1)
    jwt_audience: str = Field(default="procureflow-web", min_length=1)
    access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)

    document_storage_backend: Literal["local", "s3"] = "local"
    procureflow_document_storage_path: str = "data/documents"
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_endpoint_url: str | None = None
    s3_prefix: str = "documents"
    s3_addressing_style: Literal["auto", "path", "virtual"] = "auto"
    s3_server_side_encryption: str | None = "AES256"

    @field_validator("s3_server_side_encryption", mode="before")
    @classmethod
    def normalize_s3_server_side_encryption(cls, value: object) -> object:
        """Allow an empty environment value to disable an unsupported S3 header."""

        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None
        return value

    @model_validator(mode="after")
    def validate_production_safety(self) -> Settings:
        if self.document_storage_backend == "s3" and not (self.s3_bucket or "").strip():
            raise ValueError("S3_BUCKET is required when document storage uses s3")
        if self.enable_demo_vendor_channel and self.app_environment not in {"development", "test"}:
            raise ValueError("staging and production cannot enable the demo vendor channel")
        if self.app_environment != "production":
            return self
        if not str(self.database_url).startswith("postgresql"):
            raise ValueError("production requires PostgreSQL")
        if not str(self.redis_url).startswith(("redis://", "rediss://")):
            raise ValueError("production requires Redis")
        secret = self.jwt_secret_key.get_secret_value()
        if len(secret) < 48 or "development" in secret.casefold() or "replace" in secret.casefold():
            raise ValueError("production JWT secret must be a strong generated value")
        for origin in self.cors_origins:
            parsed = urlsplit(origin)
            if (
                origin == "*"
                or origin != origin.strip()
                or parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("production CORS origins must be exact HTTPS origins")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide validated settings instance."""

    return Settings()
