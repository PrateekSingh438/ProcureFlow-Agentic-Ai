"""ProcureFlow FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.middleware import CorrelationIdMiddleware
from app.schemas.health import ApiRootResponse
from app.services.health import HealthService


def create_app(settings: Settings | None = None) -> FastAPI:
    runtime_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        health_service = HealthService.from_settings(runtime_settings)
        application.state.settings = runtime_settings
        application.state.health_service = health_service
        yield
        await health_service.close()

    application = FastAPI(
        title=runtime_settings.app_name,
        version=__version__,
        description="Evidence-first procurement intelligence API",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=runtime_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Correlation middleware is added last so it wraps CORS-generated preflight responses.
    application.add_middleware(CorrelationIdMiddleware)
    application.include_router(health_router)

    @application.get("/", response_model=ApiRootResponse, tags=["meta"])
    async def api_root() -> ApiRootResponse:
        return ApiRootResponse(
            name=runtime_settings.app_name,
            version=__version__,
            docs_url="/docs",
            health_url="/health/ready",
        )

    return application


app = create_app()
