"""Strict JWT creation and validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import jwt
from jwt import InvalidTokenError

from app.core.config import Settings
from app.models import User, UserRole

TokenType = Literal["access", "refresh"]

_REQUIRED_CLAIMS = frozenset(
    {"sub", "organization_id", "role", "type", "iss", "aud", "iat", "nbf", "exp", "jti"}
)


class TokenError(ValueError):
    """Raised for every unsafe, expired, malformed, or wrong-purpose token."""


@dataclass(frozen=True, slots=True)
class TokenPayload:
    """Validated claims used by authentication dependencies."""

    user_id: UUID
    organization_id: UUID
    role: UserRole
    token_type: TokenType
    jti: UUID
    expires_at: datetime


def _secret(settings: Settings) -> str:
    secret = settings.jwt_secret_key.get_secret_value()
    if not secret:
        raise TokenError("JWT signing secret is not configured")
    return secret


def _algorithm(settings: Settings) -> str:
    algorithm = settings.jwt_algorithm.strip()
    if not algorithm or algorithm.lower() == "none":
        raise TokenError("JWT signing algorithm is not permitted")
    return algorithm


def _create_token(user: User, settings: Settings, token_type: TokenType) -> str:
    now = datetime.now(UTC)
    if token_type == "access":
        expires_at = now + timedelta(minutes=settings.access_token_expire_minutes)
    else:
        expires_at = now + timedelta(days=settings.refresh_token_expire_days)

    role = user.role if isinstance(user.role, UserRole) else UserRole(user.role)
    claims: dict[str, object] = {
        "sub": str(user.id),
        "organization_id": str(user.organization_id),
        "role": role.value,
        "type": token_type,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "nbf": now,
        "exp": expires_at,
        "jti": str(uuid4()),
    }
    try:
        return jwt.encode(
            claims,
            _secret(settings),
            algorithm=_algorithm(settings),
            headers={"typ": "JWT"},
        )
    except (InvalidTokenError, TypeError, ValueError) as exc:
        raise TokenError("Token could not be created") from exc


def create_access_token(user: User, settings: Settings) -> str:
    """Create a short-lived access token for a persisted user."""

    return _create_token(user, settings, "access")


def create_refresh_token(user: User, settings: Settings) -> str:
    """Create a refresh token that cannot be used as an access token."""

    return _create_token(user, settings, "refresh")


def _as_uuid(claims: dict[str, Any], key: str) -> UUID:
    value = claims.get(key)
    if not isinstance(value, str):
        raise TokenError("Token contains invalid claims")
    try:
        return UUID(value)
    except ValueError as exc:
        raise TokenError("Token contains invalid claims") from exc


def _as_expiration(claims: dict[str, Any]) -> datetime:
    value = claims.get("exp")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TokenError("Token contains invalid claims")
    return datetime.fromtimestamp(value, tz=UTC)


def decode_token(token: str, settings: Settings, expected_type: TokenType) -> TokenPayload:
    """Validate a JWT's signature, registered claims, purpose, and typed claims."""

    if not token or len(token) > 8192:
        raise TokenError("Token is invalid")

    algorithm = _algorithm(settings)
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != algorithm or header.get("typ") != "JWT":
            raise TokenError("Token header is invalid")

        raw_claims = jwt.decode(
            token,
            _secret(settings),
            algorithms=[algorithm],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={
                "require": sorted(_REQUIRED_CLAIMS),
                "verify_signature": True,
                "verify_aud": True,
                "verify_iss": True,
                "verify_exp": True,
                "verify_iat": True,
                "verify_nbf": True,
                "strict_aud": True,
            },
        )
    except TokenError:
        raise
    except (InvalidTokenError, TypeError, ValueError) as exc:
        raise TokenError("Token is invalid") from exc

    claims: dict[str, Any] = raw_claims
    token_type = claims.get("type")
    if token_type != expected_type:
        raise TokenError("Token purpose is invalid")
    if claims.get("iss") != settings.jwt_issuer or claims.get("aud") != settings.jwt_audience:
        raise TokenError("Token issuer or audience is invalid")

    role_value = claims.get("role")
    if not isinstance(role_value, str):
        raise TokenError("Token contains invalid claims")
    try:
        role = UserRole(role_value)
    except ValueError as exc:
        raise TokenError("Token contains invalid claims") from exc

    return TokenPayload(
        user_id=_as_uuid(claims, "sub"),
        organization_id=_as_uuid(claims, "organization_id"),
        role=role,
        token_type=expected_type,
        jti=_as_uuid(claims, "jti"),
        expires_at=_as_expiration(claims),
    )
