from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_dependency_urls_are_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)  # type: ignore[call-arg]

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


def test_synchronous_postgres_scheme_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql://user:password@localhost:5432/procureflow",  # type: ignore[arg-type]
            redis_url="redis://localhost:6379/0",  # type: ignore[arg-type]
            _env_file=None,
        )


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
