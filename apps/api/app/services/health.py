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
from app.db import normalize_async_url
from app.schemas.health import DependencyHealth, ReadinessResponse
from app.storage.base import DocumentStorage
from app.storage.factory import build_document_storage
from app.storage.local import StorageError


class HealthProbe(Protocol):
    name: str

    async def check(self) -> DependencyHealth: ...

    async def close(self) -> None: ...


class PostgreSQLProbe:
    def __init__(
        self,
        engine: AsyncEngine,
        timeout_seconds: float,
        *,
        name: str = "postgresql",
    ) -> None:
        self._engine = engine
        self._timeout_seconds = timeout_seconds
        self.name = name

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        database_url = normalize_async_url(str(settings.database_url)).render_as_string(
            hide_password=False
        )
        if database_url.startswith("sqlite+"):
            engine = create_async_engine(database_url)
            return cls(engine, settings.dependency_connect_timeout_seconds, name="sqlite")
        engine = create_async_engine(
            database_url,
            pool_pre_ping=True,
            pool_timeout=settings.dependency_connect_timeout_seconds,
            connect_args={"command_timeout": settings.dependency_connect_timeout_seconds},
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
                detail=f"{self.name.title()} is unavailable",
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


class InMemoryCacheProbe:
    """Always-ready process-local cache used by the no-Docker demo profile."""

    name = "memory-cache"

    async def check(self) -> DependencyHealth:
        return DependencyHealth(name=self.name, status="ok", latency_ms=0)

    async def close(self) -> None:
        return None


class DocumentStorageProbe:
    """Readiness probe for local or S3-compatible document persistence."""

    name = "document-storage"

    def __init__(self, storage: DocumentStorage, timeout_seconds: float) -> None:
        self._storage = storage
        self._timeout_seconds = timeout_seconds

    async def check(self) -> DependencyHealth:
        started_at = perf_counter()
        try:
            async with asyncio.timeout(self._timeout_seconds):
                await asyncio.to_thread(self._storage.healthcheck)
        except (OSError, StorageError, TimeoutError):
            return DependencyHealth(
                name=self.name,
                status="error",
                latency_ms=_elapsed_ms(started_at),
                detail="Document storage is unavailable",
            )
        return DependencyHealth(name=self.name, status="ok", latency_ms=_elapsed_ms(started_at))

    async def close(self) -> None:
        return None


def _elapsed_ms(started_at: float) -> float:
    return round((perf_counter() - started_at) * 1_000, 2)


class HealthService:
    def __init__(self, settings: Settings, probes: Sequence[HealthProbe]) -> None:
        self._settings = settings
        self._probes = tuple(probes)

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        storage: DocumentStorage | None = None,
    ) -> Self:
        cache_probe: HealthProbe
        if str(settings.redis_url).startswith("memory:"):
            cache_probe = InMemoryCacheProbe()
        else:
            cache_probe = RedisProbe.from_settings(settings)
        return cls(
            settings,
            (
                PostgreSQLProbe.from_settings(settings),
                cache_probe,
                DocumentStorageProbe(
                    storage or build_document_storage(settings),
                    settings.dependency_connect_timeout_seconds,
                ),
            ),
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
