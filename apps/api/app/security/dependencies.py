"""FastAPI dependencies for authenticated users and role checks."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.dependencies import get_session
from app.models import Organization, User, UserRole
from app.security.tokens import TokenError, decode_token

_bearer_scheme = HTTPBearer(auto_error=False)

SessionDependency = Annotated[AsyncSession, Depends(get_session)]
SettingsDependency = Annotated[Settings, Depends(get_settings)]
CredentialsDependency = Annotated[
    HTTPAuthorizationCredentials | None,
    Depends(_bearer_scheme),
]


def _authentication_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    credentials: CredentialsDependency,
    session: SessionDependency,
    settings: SettingsDependency,
) -> User:
    """Return the active database user represented by a valid access token."""

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _authentication_error()
    try:
        payload = decode_token(credentials.credentials, settings, expected_type="access")
    except TokenError as exc:
        raise _authentication_error() from exc

    statement = (
        select(User)
        .join(Organization, Organization.id == User.organization_id)
        .where(User.id == payload.user_id, User.is_active.is_(True))
    )
    user = await session.scalar(statement)
    if user is None or user.organization_id != payload.organization_id:
        raise _authentication_error()
    return user


CurrentUserDependency = Annotated[User, Depends(get_current_user)]
RoleDependency = Callable[..., Awaitable[User]]


def require_roles(*allowed_roles: UserRole) -> RoleDependency:
    """Build a dependency that permits only the supplied database-backed roles."""

    if not allowed_roles:
        raise ValueError("At least one role is required")
    allowed = frozenset(allowed_roles)

    async def role_dependency(current_user: CurrentUserDependency) -> User:
        try:
            role = (
                current_user.role
                if isinstance(current_user.role, UserRole)
                else UserRole(current_user.role)
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            ) from exc
        if role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return current_user

    return role_dependency


def require_role(*allowed_roles: UserRole) -> RoleDependency:
    """Backward-compatible singular spelling for role-protected endpoints."""

    return require_roles(*allowed_roles)
