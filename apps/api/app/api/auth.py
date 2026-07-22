"""Authentication endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.dependencies import get_session
from app.models import User
from app.schemas.auth import (
    LoginRequest,
    RefreshTokenRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.security.dependencies import get_current_user, require_role, require_roles
from app.services.auth import (
    InvalidCredentialsError,
    RegistrationConflictError,
    authenticate_user,
    refresh_tokens,
    register_user,
)

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])

SessionDependency = Annotated[AsyncSession, Depends(get_session)]
SettingsDependency = Annotated[Settings, Depends(get_settings)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]

# Re-exported here for route modules that conventionally import API dependencies.
__all__ = ["get_current_user", "require_role", "require_roles", "router"]


def _invalid_credentials_error(detail: str = "Invalid email or password") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    session: SessionDependency,
    settings: SettingsDependency,
) -> TokenResponse:
    """Create a new tenant and its initial administrator."""

    try:
        return await register_user(session, payload, settings)
    except RegistrationConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Registration could not be completed",
        ) from exc


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    session: SessionDependency,
    settings: SettingsDependency,
) -> TokenResponse:
    """Exchange local credentials for an access and refresh token pair."""

    try:
        return await authenticate_user(session, payload, settings)
    except InvalidCredentialsError as exc:
        raise _invalid_credentials_error() from exc


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    payload: RefreshTokenRequest,
    session: SessionDependency,
    settings: SettingsDependency,
) -> TokenResponse:
    """Rotate a valid refresh token into a new token pair."""

    try:
        return await refresh_tokens(session, payload.refresh_token, settings)
    except InvalidCredentialsError as exc:
        raise _invalid_credentials_error("Could not refresh credentials") from exc


@router.get("/me", response_model=UserResponse)
async def me(current_user: CurrentUserDependency) -> UserResponse:
    """Return the profile represented by the access token."""

    return UserResponse.from_user(current_user)
