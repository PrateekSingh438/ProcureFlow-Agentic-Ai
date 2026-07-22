"""Phase 1 authentication, authorization, and tenant-isolation tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import httpx
import jwt
import pytest
import pytest_asyncio
from app.core.config import Settings, get_settings
from app.db import Base, Database, build_database, get_session
from app.main import app, create_app
from app.models import Organization, User, UserRole
from app.security.dependencies import require_roles
from app.security.tokens import decode_token
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession


@pytest_asyncio.fixture
async def api_context(tmp_path: Path) -> AsyncIterator[tuple[httpx.AsyncClient, Database]]:
    database = build_database(f"sqlite+aiosqlite:///{(tmp_path / 'phase1.db').as_posix()}")
    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async def test_session() -> AsyncIterator[AsyncSession]:
        async with database.session_factory() as session:
            try:
                yield session
            except BaseException:
                await session.rollback()
                raise

    previous_override = app.dependency_overrides.get(get_session)
    app.dependency_overrides[get_session] = test_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, database
    if previous_override is None:
        app.dependency_overrides.pop(get_session, None)
    else:
        app.dependency_overrides[get_session] = previous_override
    await database.dispose()


async def register(
    client: httpx.AsyncClient,
    *,
    email: str = "admin@acme.example",
    organization: str = "Acme",
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": organization,
            "name": "Admin User",
            "email": email,
            "password": "correct horse battery staple",
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_register_login_refresh_and_duplicate_email(
    api_context: tuple[httpx.AsyncClient, Database],
) -> None:
    client, _ = api_context
    registered = await register(client)
    assert registered["user"]["role"] == "admin"
    assert registered["token_type"] == "bearer"

    duplicate = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Other",
            "name": "Duplicate",
            "email": "ADMIN@ACME.EXAMPLE",
            "password": "another secure password",
        },
    )
    assert duplicate.status_code == 409

    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin@acme.example", "password": "wrong"},
    )
    assert bad_login.status_code == 401

    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "admin@acme.example",
            "password": "correct horse battery staple",
        },
    )
    assert login.status_code == 200
    tokens = login.json()
    me = await client.get("/api/v1/auth/me", headers=authorization(tokens["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == "admin@acme.example"

    refreshed = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200
    wrong_purpose = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["access_token"]},
    )
    assert wrong_purpose.status_code == 401


@pytest.mark.asyncio
async def test_application_factory_uses_its_supplied_settings() -> None:
    settings = Settings.model_validate(
        {
            "app_environment": "test",
            "database_url": "sqlite+aiosqlite:///:memory:",
            "redis_url": "memory://",
            "jwt_secret_key": "factory-specific-secret-key-that-is-not-the-global-test-key",
        }
    )
    application = create_app(settings)

    async with application.router.lifespan_context(application):
        database = cast(Database, application.state.database)
        async with database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            registered = await register(client, email="factory@example.com")

    payload = decode_token(
        cast(str, registered["access_token"]),
        settings,
        expected_type="access",
    )
    assert payload.organization_id


@pytest.mark.asyncio
async def test_protected_routes_reject_missing_invalid_and_expired_tokens(
    api_context: tuple[httpx.AsyncClient, Database],
) -> None:
    client, _ = api_context
    registered = await register(client)
    token = registered["access_token"]

    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (
        await client.get("/api/v1/auth/me", headers=authorization(f"{token[:-1]}x"))
    ).status_code == 401

    settings = get_settings()
    claims = jwt.decode(token, options={"verify_signature": False})
    claims["exp"] = datetime.now(UTC) - timedelta(seconds=1)
    expired = jwt.encode(
        claims,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    assert (await client.get("/api/v1/auth/me", headers=authorization(expired))).status_code == 401


@pytest.mark.asyncio
async def test_inactive_user_and_missing_organization_are_rejected(
    api_context: tuple[httpx.AsyncClient, Database],
) -> None:
    client, database = api_context
    first = await register(client)
    async with database.session_scope() as session:
        user = await session.scalar(select(User).where(User.email == "admin@acme.example"))
        assert user is not None
        user.is_active = False
    assert (
        await client.get(
            "/api/v1/auth/me",
            headers=authorization(first["access_token"]),
        )
    ).status_code == 401

    second = await register(client, email="admin@orphan.example", organization="Orphan")
    async with database.session_scope() as session:
        user = await session.scalar(select(User).where(User.email == "admin@orphan.example"))
        assert user is not None
        await session.execute(delete(Organization).where(Organization.id == user.organization_id))
    assert (
        await client.get(
            "/api/v1/auth/me",
            headers=authorization(second["access_token"]),
        )
    ).status_code == 401


@pytest.mark.asyncio
async def test_role_dependency_allows_only_configured_roles() -> None:
    role_guard = require_roles(UserRole.manager, UserRole.director)
    allowed = User(
        name="Manager",
        email="manager@example.com",
        password_hash="unused",
        role=UserRole.manager,
        organization_id=UUID("00000000-0000-0000-0000-000000000001"),
    )
    denied = User(
        name="Requester",
        email="requester@example.com",
        password_hash="unused",
        role=UserRole.requester,
        organization_id=UUID("00000000-0000-0000-0000-000000000001"),
    )
    assert await role_guard(allowed) is allowed
    with pytest.raises(HTTPException) as raised:
        await role_guard(denied)
    assert getattr(raised.value, "status_code", None) == 403


@pytest.mark.asyncio
async def test_procurement_crud_pagination_and_organization_isolation(
    api_context: tuple[httpx.AsyncClient, Database],
) -> None:
    client, _ = api_context
    acme = await register(client)
    headers = authorization(acme["access_token"])
    deadline = datetime.now(UTC) + timedelta(days=5)
    evaluation = deadline + timedelta(days=2)
    created = await client.post(
        "/api/v1/procurement-requests",
        headers=headers,
        json={
            "title": "Developer laptops",
            "description": "Procure laptops for the engineering team",
            "category": "IT hardware",
            "quantity": 20,
            "budget_amount": 30000,
            "budget_currency": "USD",
            "submission_deadline": deadline.isoformat(),
            "evaluation_deadline": evaluation.isoformat(),
            "scoring_weights": {"technical": 0.5, "commercial": 0.5},
        },
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]

    listed = await client.get(
        "/api/v1/procurement-requests?limit=1&offset=0",
        headers=headers,
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == request_id

    updated = await client.patch(
        f"/api/v1/procurement-requests/{request_id}",
        headers=headers,
        json={"title": "Engineering laptops"},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Engineering laptops"

    other = await register(client, email="admin@other.example", organization="Other")
    cross_tenant = await client.get(
        f"/api/v1/procurement-requests/{request_id}",
        headers=authorization(other["access_token"]),
    )
    assert cross_tenant.status_code == 404
    assert (
        await client.patch(
            f"/api/v1/procurement-requests/{request_id}",
            headers=authorization(other["access_token"]),
            json={"title": "Stolen"},
        )
    ).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", 0),
        ("quantity", -1),
        ("budget_amount", 0),
        ("budget_amount", -1),
        ("budget_currency", "usd"),
        ("budget_currency", "ZZZ"),
        ("submission_deadline", "2020-01-01T00:00:00Z"),
        ("submission_deadline", "2030-01-01T00:00:00"),
    ],
)
async def test_invalid_procurement_inputs_are_rejected(
    api_context: tuple[httpx.AsyncClient, Database],
    field: str,
    value: Any,
) -> None:
    client, _ = api_context
    registered = await register(client)
    payload: dict[str, Any] = {
        "title": "Laptops",
        "description": "Purchase laptops",
        "category": "IT",
        "quantity": 10,
        "budget_amount": 10000,
        "budget_currency": "USD",
        "scoring_weights": {},
    }
    payload[field] = value
    response = await client.post(
        "/api/v1/procurement-requests",
        headers=authorization(registered["access_token"]),
        json=payload,
    )
    assert response.status_code == 422
