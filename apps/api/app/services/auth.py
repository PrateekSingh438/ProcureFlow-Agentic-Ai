"""Transactional registration, login, and token-refresh operations."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Organization, User, UserRole
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserResponse
from app.security.passwords import hash_password, verify_and_update_password
from app.security.tokens import TokenError, create_access_token, create_refresh_token, decode_token


class AuthenticationError(ValueError):
    """Base error for failures that are safe to map to authentication responses."""


class InvalidCredentialsError(AuthenticationError):
    """Credentials or account state did not identify an active user."""


class RegistrationConflictError(AuthenticationError):
    """A registration conflicts with existing tenant or identity data."""


# Verifying an indistinguishable hash for unknown emails reduces account-discovery
# timing differences. It is generated once per worker and is never used by an account.
_DUMMY_PASSWORD_HASH = hash_password("procureflow-dummy-password-not-an-account")


def _token_response(user: User, settings: Settings) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user, settings),
        refresh_token=create_refresh_token(user, settings),
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserResponse.from_user(user),
    )


async def register_user(
    session: AsyncSession,
    payload: RegisterRequest,
    settings: Settings,
) -> TokenResponse:
    """Atomically create an organization and its initial admin account."""

    existing_user_id = await session.scalar(select(User.id).where(User.email == payload.email))
    if existing_user_id is not None:
        raise RegistrationConflictError("Registration could not be completed")

    organization = Organization(name=payload.organization_name)
    session.add(organization)
    try:
        await session.flush()
        user = User(
            name=payload.name,
            email=payload.email,
            password_hash=hash_password(payload.password),
            role=UserRole.admin,
            organization_id=organization.id,
            is_active=True,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    except IntegrityError as exc:
        await session.rollback()
        raise RegistrationConflictError("Registration could not be completed") from exc
    return _token_response(user, settings)


async def authenticate_user(
    session: AsyncSession,
    payload: LoginRequest,
    settings: Settings,
) -> TokenResponse:
    """Authenticate with a generic failure for unknown, inactive, or invalid accounts."""

    statement = (
        select(User)
        .join(Organization, Organization.id == User.organization_id)
        .where(User.email == payload.email)
    )
    user = await session.scalar(statement)
    candidate_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_matches, replacement_hash = verify_and_update_password(
        payload.password,
        candidate_hash,
    )
    if user is None or not user.is_active or not password_matches:
        raise InvalidCredentialsError("Invalid email or password")

    if replacement_hash is not None:
        user.password_hash = replacement_hash
        await session.commit()
        await session.refresh(user)
    return _token_response(user, settings)


async def refresh_tokens(
    session: AsyncSession,
    refresh_token: str,
    settings: Settings,
) -> TokenResponse:
    """Validate a refresh token against current user and organization state."""

    try:
        payload = decode_token(refresh_token, settings, expected_type="refresh")
    except TokenError as exc:
        raise InvalidCredentialsError("Could not refresh credentials") from exc

    statement = (
        select(User)
        .join(Organization, Organization.id == User.organization_id)
        .where(User.id == payload.user_id, User.is_active.is_(True))
    )
    user = await session.scalar(statement)
    if user is None or user.organization_id != payload.organization_id:
        raise InvalidCredentialsError("Could not refresh credentials")
    return _token_response(user, settings)
