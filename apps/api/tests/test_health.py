from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

import httpx
from app.api.health import get_health_service
from app.main import app
from app.schemas.health import DependencyHealth, ReadinessResponse


class StubHealthService:
    def __init__(self, dependencies: list[DependencyHealth]) -> None:
        self._dependencies = dependencies

    async def readiness(self) -> ReadinessResponse:
        overall: Literal["ok", "degraded"] = (
            "ok" if all(item.status == "ok" for item in self._dependencies) else "degraded"
        )
        return ReadinessResponse(
            status=overall,
            service="ProcureFlow API",
            version="0.1.0",
            environment="test",
            timestamp=datetime.now(UTC),
            dependencies=self._dependencies,
        )


async def test_liveness_does_not_probe_dependencies(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/live")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert "dependencies" not in response.json()


async def test_readiness_reports_healthy_dependencies(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_health_service] = lambda: StubHealthService(
        [
            DependencyHealth(name="postgresql", status="ok", latency_ms=1.2),
            DependencyHealth(name="redis", status="ok", latency_ms=0.3),
        ]
    )

    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert {item["name"] for item in response.json()["dependencies"]} == {"postgresql", "redis"}


async def test_database_unavailable_returns_sanitized_503(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_health_service] = lambda: StubHealthService(
        [
            DependencyHealth(
                name="postgresql",
                status="error",
                latency_ms=2.1,
                detail="PostgreSQL is unavailable",
            ),
            DependencyHealth(name="redis", status="ok", latency_ms=0.4),
        ]
    )

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert "password" not in response.text.lower()


async def test_redis_unavailable_returns_503_from_alias(client: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_health_service] = lambda: StubHealthService(
        [
            DependencyHealth(name="postgresql", status="ok", latency_ms=1.1),
            DependencyHealth(
                name="redis",
                status="error",
                latency_ms=2.4,
                detail="Redis is unavailable",
            ),
        ]
    )

    response = await client.get("/health")

    assert response.status_code == 503
    assert response.json()["dependencies"][1]["status"] == "error"


async def test_correlation_id_is_preserved_when_valid(client: httpx.AsyncClient) -> None:
    correlation_id = str(uuid4())

    response = await client.get("/health/live", headers={"X-Correlation-ID": correlation_id})

    assert response.headers["X-Correlation-ID"] == correlation_id


async def test_invalid_correlation_id_is_replaced(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/live", headers={"X-Correlation-ID": "not-a-uuid"})

    assert str(UUID(response.headers["X-Correlation-ID"])) == response.headers["X-Correlation-ID"]


async def test_cors_preflight_has_a_correlation_id(client: httpx.AsyncClient) -> None:
    response = await client.options(
        "/health/live",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert str(UUID(response.headers["X-Correlation-ID"])) == response.headers["X-Correlation-ID"]


async def test_openapi_documents_degraded_readiness(client: httpx.AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert "503" in response.json()["paths"]["/health/ready"]["get"]["responses"]
