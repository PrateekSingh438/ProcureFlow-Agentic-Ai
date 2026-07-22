"""Async SQLAlchemy engine and session lifecycle helpers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings


def normalize_async_url(database_url: str | URL) -> URL:
    """Normalize common sync URLs to their async SQLAlchemy equivalents."""

    url = make_url(database_url) if isinstance(database_url, str) else database_url
    if url.drivername == "postgresql":
        return url.set(drivername="postgresql+asyncpg")
    if url.drivername == "sqlite":
        return url.set(drivername="sqlite+aiosqlite")
    return url


class Database:
    """Own an async engine and an expire-safe session factory."""

    def __init__(
        self,
        database_url: str | URL,
        *,
        echo: bool = False,
        engine_options: dict[str, Any] | None = None,
    ) -> None:
        url = normalize_async_url(database_url)
        options: dict[str, Any] = {"echo": echo}
        options.update(engine_options or {})

        if url.get_backend_name() == "sqlite":
            connect_args = dict(options.get("connect_args", {}))
            connect_args.setdefault("check_same_thread", False)
            options["connect_args"] = connect_args
            if url.database in {None, "", ":memory:"}:
                options.setdefault("poolclass", StaticPool)
        else:
            options.setdefault("pool_pre_ping", True)

        self.engine: AsyncEngine = create_async_engine(url, **options)
        self.session_factory = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    def session(self) -> AsyncSession:
        """Create a new session; the caller is responsible for closing it."""

        return self.session_factory()

    @asynccontextmanager
    async def session_scope(self) -> AsyncIterator[AsyncSession]:
        """Commit a unit of work, rolling it back if the unit fails."""

        async with self.session_factory() as session:
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def dispose(self) -> None:
        """Release all connections owned by the engine."""

        await self.engine.dispose()


def build_database(
    database_url: str | URL,
    *,
    echo: bool = False,
    engine_options: dict[str, Any] | None = None,
) -> Database:
    """Build a database service without consulting process configuration."""

    return Database(database_url, echo=echo, engine_options=engine_options)


@lru_cache(maxsize=1)
def get_database() -> Database:
    """Return the lazily configured process-wide database service."""

    settings = get_settings()
    return build_database(str(settings.database_url))


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency providing a request-scoped async session."""

    async with get_database().session_factory() as session:
        try:
            yield session
        except BaseException:
            await session.rollback()
            raise


get_db = get_session
