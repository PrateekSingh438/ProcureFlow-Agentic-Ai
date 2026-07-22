"""Alembic environment supporting async PostgreSQL and SQLite test databases."""

from __future__ import annotations

import asyncio
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

import app.models  # noqa: E402, F401
from app.db import Base, normalize_async_url  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def database_url() -> str:
    """Resolve CLI, programmatic, then environment URL overrides."""

    cli_url = context.get_x_argument(as_dictionary=True).get("database_url", "").strip()
    configured_url = config.get_main_option("sqlalchemy.url", "").strip()
    environment_url = os.getenv("DATABASE_URL", "").strip()
    selected_url = cli_url or configured_url or environment_url
    if not selected_url:
        raise RuntimeError(
            "Database URL is required; set sqlalchemy.url, DATABASE_URL, "
            "or pass -x database_url=<url>."
        )
    return normalize_async_url(selected_url).render_as_string(hide_password=False)


def run_migrations_offline() -> None:
    """Run migrations without opening a database connection."""

    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def configure_and_run(connection: Connection) -> None:
    """Configure a synchronous Alembic context on an async connection bridge."""

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        render_as_batch=connection.dialect.name == "sqlite",
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and run migrations through its sync bridge."""

    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = database_url()
    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(configure_and_run)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
