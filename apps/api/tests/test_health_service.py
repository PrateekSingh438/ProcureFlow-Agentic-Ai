from __future__ import annotations

import asyncio
from time import monotonic
from typing import Literal, cast

import pytest
from app.core.config import Settings
from app.schemas.health import DependencyHealth
from app.services.health import HealthService, PostgreSQLProbe
from sqlalchemy.ext.asyncio import AsyncEngine


class StubProbe:
    def __init__(self, name: str, status: Literal["ok", "error"]) -> None:
        self.name = name
        self.status = status
        self.closed = False

    async def check(self) -> DependencyHealth:
        return DependencyHealth(name=self.name, status=self.status, latency_ms=0)

    async def close(self) -> None:
        self.closed = True


def settings() -> Settings:
    return Settings(
        app_environment="test",
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",  # type: ignore[arg-type]
        redis_url="redis://localhost:6379/15",  # type: ignore[arg-type]
        _env_file=None,
    )


@pytest.mark.asyncio
async def test_health_service_is_degraded_when_one_probe_fails() -> None:
    postgres = StubProbe("postgresql", "error")
    redis = StubProbe("redis", "ok")
    service = HealthService(settings(), (postgres, redis))

    report = await service.readiness()

    assert report.status == "degraded"
    assert [item.status for item in report.dependencies] == ["error", "ok"]


@pytest.mark.asyncio
async def test_health_service_closes_every_probe() -> None:
    postgres = StubProbe("postgresql", "ok")
    redis = StubProbe("redis", "ok")
    service = HealthService(settings(), (postgres, redis))

    await service.close()

    assert postgres.closed is True
    assert redis.closed is True


@pytest.mark.asyncio
async def test_real_probes_fail_safely_when_dependencies_are_unavailable() -> None:
    unavailable_settings = Settings(
        app_environment="test",
        database_url="postgresql+asyncpg://test:test@127.0.0.1:1/test",  # type: ignore[arg-type]
        redis_url="redis://127.0.0.1:1/0",  # type: ignore[arg-type]
        dependency_connect_timeout_seconds=0.1,
        _env_file=None,
    )
    service = HealthService.from_settings(unavailable_settings)

    try:
        report = await service.readiness()
    finally:
        await service.close()

    assert report.status == "degraded"
    assert [item.status for item in report.dependencies] == ["error", "error", "ok"]
    assert all("unavailable" in (item.detail or "").lower() for item in report.dependencies[:2])


class HangingConnectionContext:
    async def __aenter__(self) -> None:
        await asyncio.sleep(10)

    async def __aexit__(self, *_args: object) -> None:
        return None


class HangingEngine:
    def connect(self) -> HangingConnectionContext:
        return HangingConnectionContext()

    async def dispose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_postgres_probe_enforces_an_overall_timeout() -> None:
    probe = PostgreSQLProbe(cast(AsyncEngine, HangingEngine()), timeout_seconds=0.01)
    started_at = monotonic()

    result = await probe.check()

    assert result.status == "error"
    assert monotonic() - started_at < 0.2
