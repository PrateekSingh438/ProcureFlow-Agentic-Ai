"""PostgreSQL and Redis readiness probes."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from time import perf_counter
from typing import Literal, Protocol, Self

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app import __version__
from app.core.config import Settings
from app.schemas.health import DependencyHealth, ReadinessResponse


class HealthProbe(Protocol):
    name: str

    async def check(self) -> DependencyHealth: ...

    async def close(self) -> None: ...


class PostgreSQLProbe:
    name = "postgresql"

    def __init__(self, engine: AsyncEngine, timeout_seconds: float) -> None:
        self._engine = engine
        self._timeout_seconds = timeout_seconds

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        engine = create_async_engine(
            str(settings.database_url),
            pool_pre_ping=True,
            pool_timeout=settings.dependency_connect_timeout_seconds,
            connect_args={
                "timeout": settings.dependency_connect_timeout_seconds,
                "command_timeout": settings.dependency_connect_timeout_seconds,
            },
        )
        return cls(engine, settings.dependency_connect_timeout_seconds)

    async def check(self) -> DependencyHealth:
        started_at = perf_counter()
        try:
            async with asyncio.timeout(self._timeout_seconds):
                async with self._engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))
        except (SQLAlchemyError, OSError, TimeoutError):
            return DependencyHealth(
                name=self.name,
                status="error",
                latency_ms=_elapsed_ms(started_at),
                detail="PostgreSQL is unavailable",
            )
        return DependencyHealth(name=self.name, status="ok", latency_ms=_elapsed_ms(started_at))

    async def close(self) -> None:
        await self._engine.dispose()


class RedisProbe:
    name = "redis"

    def __init__(self, client: Redis, timeout_seconds: float) -> None:
        self._client = client
        self._timeout_seconds = timeout_seconds

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        client = Redis.from_url(
            str(settings.redis_url),
            decode_responses=True,
            socket_connect_timeout=settings.dependency_connect_timeout_seconds,
            socket_timeout=settings.dependency_connect_timeout_seconds,
        )
        return cls(client, settings.dependency_connect_timeout_seconds)

    async def check(self) -> DependencyHealth:
        started_at = perf_counter()
        try:
            async with asyncio.timeout(self._timeout_seconds):
                await self._client.ping()
        except (RedisError, OSError, TimeoutError):
            return DependencyHealth(
                name=self.name,
                status="error",
                latency_ms=_elapsed_ms(started_at),
                detail="Redis is unavailable",
            )
        return DependencyHealth(name=self.name, status="ok", latency_ms=_elapsed_ms(started_at))

    async def close(self) -> None:
        await self._client.aclose()


def _elapsed_ms(started_at: float) -> float:
    return round((perf_counter() - started_at) * 1_000, 2)


class HealthService:
    def __init__(self, settings: Settings, probes: Sequence[HealthProbe]) -> None:
        self._settings = settings
        self._probes = tuple(probes)

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(
            settings,
            (PostgreSQLProbe.from_settings(settings), RedisProbe.from_settings(settings)),
        )

    async def readiness(self) -> ReadinessResponse:
        dependencies = list(await asyncio.gather(*(probe.check() for probe in self._probes)))
        overall_status: Literal["ok", "degraded"] = (
            "ok" if all(item.status == "ok" for item in dependencies) else "degraded"
        )
        return ReadinessResponse(
            status=overall_status,
            service=self._settings.app_name,
            version=__version__,
            environment=self._settings.app_environment,
            timestamp=datetime.now(UTC),
            dependencies=dependencies,
        )

    async def close(self) -> None:
        await asyncio.gather(*(probe.close() for probe in self._probes))
