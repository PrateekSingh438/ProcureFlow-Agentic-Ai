from __future__ import annotations

import pytest
from app.core.config import Settings
from pydantic import ValidationError


def production_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_environment": "production",
        "database_url": "postgresql+asyncpg://user:password@db.example.com:5432/procureflow",
        "redis_url": "rediss://cache.example.com:6379/0",
        "jwt_secret_key": "a-strong-production-secret-that-is-longer-than-forty-eight-characters",
        "cors_origins": ["https://procureflow.example.com"],
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_dependency_urls_are_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    missing_fields = {item["loc"][0] for item in error.value.errors()}
    assert missing_fields == {"database_url", "redis_url"}


def test_invalid_database_url_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="not-a-database-url",  # type: ignore[arg-type]
            redis_url="redis://localhost:6379/0",  # type: ignore[arg-type]
            _env_file=None,
        )


def test_invalid_redis_url_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://user:password@localhost:5432/procureflow",  # type: ignore[arg-type]
            redis_url="http://localhost:6379/0",  # type: ignore[arg-type]
            _env_file=None,
        )


def test_managed_postgres_connection_string_is_accepted_and_normalized() -> None:
    settings = Settings(
        database_url="postgresql://user:password@localhost:5432/procureflow",  # type: ignore[arg-type]
        redis_url="redis://localhost:6379/0",  # type: ignore[arg-type]
        _env_file=None,
    )
    assert str(settings.database_url).startswith("postgresql://")


def test_validation_errors_redact_url_credentials() -> None:
    secret = "SUPERSECRET"

    with pytest.raises(ValidationError) as error:
        Settings(
            database_url=f"postgresql+asyncpg://alice:{secret}@localhost:not-a-port/procureflow",  # type: ignore[arg-type]
            redis_url="redis://localhost:6379/0",  # type: ignore[arg-type]
            _env_file=None,
        )

    assert secret not in str(error.value)


def test_invalid_port_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://user:password@localhost:5432/procureflow",  # type: ignore[arg-type]
            redis_url="redis://localhost:6379/0",  # type: ignore[arg-type]
            api_port=70_000,
            _env_file=None,
        )


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "http://procureflow.example.com",
        "https://procureflow.example.com/application",
        "https://user:password@procureflow.example.com",
        "procureflow.example.com",
    ],
)
def test_production_rejects_non_exact_https_cors_origins(origin: str) -> None:
    with pytest.raises(ValidationError, match="exact HTTPS origins"):
        production_settings(cors_origins=[origin])


def test_production_accepts_exact_https_cors_origin() -> None:
    settings = production_settings(cors_origins=["https://procureflow.example.com:8443"])
    assert settings.cors_origins == ["https://procureflow.example.com:8443"]


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_non_local_environments_reject_demo_vendor_channel(environment: str) -> None:
    values: dict[str, object] = {
        "app_environment": environment,
        "database_url": "postgresql+asyncpg://user:password@db.example.com:5432/procureflow",
        "redis_url": "rediss://cache.example.com:6379/0",
        "jwt_secret_key": "a-strong-production-secret-that-is-longer-than-forty-eight-characters",
        "cors_origins": ["https://procureflow.example.com"],
        "enable_demo_vendor_channel": True,
        "_env_file": None,
    }
    with pytest.raises(ValidationError, match="cannot enable the demo vendor channel"):
        Settings(**values)  # type: ignore[arg-type]


def test_s3_storage_requires_a_bucket_at_startup() -> None:
    with pytest.raises(ValidationError, match="S3_BUCKET is required"):
        Settings(
            database_url="sqlite+aiosqlite:///./tmp/storage-config.db",  # type: ignore[arg-type]
            redis_url="memory://",  # type: ignore[arg-type]
            document_storage_backend="s3",
            s3_bucket="",
            _env_file=None,
        )


def test_s3_compatibility_defaults_preserve_aws_behavior() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///./tmp/storage-config.db",  # type: ignore[arg-type]
        redis_url="memory://",  # type: ignore[arg-type]
        document_storage_backend="s3",
        s3_bucket="documents",
        _env_file=None,
    )

    assert settings.s3_addressing_style == "auto"
    assert settings.s3_server_side_encryption == "AES256"


def test_s3_compatibility_accepts_supabase_path_style_and_blank_encryption() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///./tmp/storage-config.db",  # type: ignore[arg-type]
        redis_url="memory://",  # type: ignore[arg-type]
        document_storage_backend="s3",
        s3_bucket="documents",
        s3_addressing_style="path",
        s3_server_side_encryption="   ",
        _env_file=None,
    )

    assert settings.s3_addressing_style == "path"
    assert settings.s3_server_side_encryption is None


def test_s3_compatibility_uses_documented_environment_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("S3_ADDRESSING_STYLE", "path")
    monkeypatch.setenv("S3_SERVER_SIDE_ENCRYPTION", "")
    settings = Settings(
        database_url="sqlite+aiosqlite:///./tmp/storage-config.db",  # type: ignore[arg-type]
        redis_url="memory://",  # type: ignore[arg-type]
        document_storage_backend="s3",
        s3_bucket="documents",
        _env_file=None,
    )

    assert settings.s3_addressing_style == "path"
    assert settings.s3_server_side_encryption is None


def test_s3_compatibility_rejects_unknown_addressing_style() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="sqlite+aiosqlite:///./tmp/storage-config.db",  # type: ignore[arg-type]
            redis_url="memory://",  # type: ignore[arg-type]
            document_storage_backend="s3",
            s3_bucket="documents",
            s3_addressing_style="invalid",  # type: ignore[arg-type]
            _env_file=None,
        )
