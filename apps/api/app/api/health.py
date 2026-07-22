"""Liveness and readiness routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request, Response, status

from app import __version__
from app.core.config import Settings
from app.schemas.health import LivenessResponse, ReadinessResponse
from app.services.health import HealthService

router = APIRouter(tags=["health"])


def get_health_service(request: Request) -> HealthService:
    return cast(HealthService, request.app.state.health_service)


def get_runtime_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


@router.get("/health/live", response_model=LivenessResponse)
async def liveness(
    settings: Annotated[Settings, Depends(get_runtime_settings)],
) -> LivenessResponse:
    return LivenessResponse(
        service=settings.app_name,
        version=__version__,
        environment=settings.app_environment,
        timestamp=datetime.now(UTC),
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "A dependency is unavailable"}},
)
async def readiness(
    response: Response,
    health_service: Annotated[HealthService, Depends(get_health_service)],
) -> ReadinessResponse:
    report = await health_service.readiness()
    if report.status == "degraded":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report


@router.get("/health", response_model=ReadinessResponse, include_in_schema=False)
async def readiness_alias(
    response: Response,
    health_service: Annotated[HealthService, Depends(get_health_service)],
) -> ReadinessResponse:
    return await readiness(response, health_service)
