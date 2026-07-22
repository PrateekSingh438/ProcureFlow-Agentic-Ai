"""ProcureFlow FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.api.approvals import router as approvals_router
from app.api.auth import router as auth_router
from app.api.documents import router as documents_router
from app.api.health import router as health_router
from app.api.procurement import router as procurement_router
from app.api.quotations import get_document_storage
from app.api.quotations import router as quotations_router
from app.api.reports import router as reports_router
from app.api.requirements import router as requirements_router
from app.api.workflows import router as workflows_router
from app.api.workspace import router as workspace_router
from app.core.config import Settings, get_settings
from app.core.middleware import (
    CorrelationIdMiddleware,
    RateLimitMiddleware,
    RequestBodyLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.db import build_database, get_session
from app.schemas.health import ApiRootResponse
from app.services.health import HealthService
from app.storage.factory import build_document_storage


def create_app(settings: Settings | None = None) -> FastAPI:
    runtime_settings = settings or get_settings()
    database = build_database(str(runtime_settings.database_url))
    document_storage = build_document_storage(runtime_settings)

    async def application_session() -> AsyncIterator[AsyncSession]:
        async with database.session_factory() as session:
            try:
                yield session
            except BaseException:
                await session.rollback()
                raise

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        health_service = HealthService.from_settings(runtime_settings, document_storage)
        application.state.settings = runtime_settings
        application.state.health_service = health_service
        application.state.database = database
        application.state.document_storage = document_storage
        try:
            yield
        finally:
            await health_service.close()
            await database.dispose()

    application = FastAPI(
        title=runtime_settings.app_name,
        version=__version__,
        description="Evidence-first procurement intelligence API",
        lifespan=lifespan,
    )
    # Starlette installs user middleware from innermost to outermost. This order
    # keeps CORS and security headers on limiter-generated responses while the
    # correlation ID still wraps CORS preflights.
    application.add_middleware(
        RateLimitMiddleware,
        requests=runtime_settings.rate_limit_requests,
        window_seconds=runtime_settings.rate_limit_window_seconds,
    )
    application.add_middleware(
        RequestBodyLimitMiddleware,
        maximum_bytes=runtime_settings.max_request_body_bytes,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=runtime_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(CorrelationIdMiddleware)
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(procurement_router)
    application.include_router(requirements_router)
    application.include_router(reports_router)
    application.include_router(documents_router)
    application.include_router(quotations_router)
    application.include_router(workflows_router)
    application.include_router(approvals_router)
    application.include_router(workspace_router)
    application.dependency_overrides[get_session] = application_session
    application.dependency_overrides[get_settings] = lambda: runtime_settings
    application.dependency_overrides[get_document_storage] = lambda: document_storage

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
