"""Validated authentication API schemas."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import User, UserRole

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_email(value: str) -> str:
    email = value.strip().casefold()
    if not _EMAIL_PATTERN.fullmatch(email):
        raise ValueError("Enter a valid email address")
    return email


def _strip_required(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Value must not be blank")
    return value


class RegisterRequest(BaseModel):
    """Create a new organization and its initial administrator."""

    model_config = ConfigDict(extra="forbid")

    organization_name: str = Field(min_length=2, max_length=200)
    name: str = Field(min_length=2, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)

    _validate_organization_name = field_validator("organization_name")(_strip_required)
    _validate_name = field_validator("name")(_strip_required)
    _validate_email = field_validator("email")(_normalize_email)


class LoginRequest(BaseModel):
    """Local account credentials."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    _validate_email = field_validator("email")(_normalize_email)


class RefreshTokenRequest(BaseModel):
    """A refresh token to exchange for a fresh token pair."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(min_length=20, max_length=8192)


class UserResponse(BaseModel):
    """Safe user fields returned to an authenticated client."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    email: str
    role: UserRole
    organization_id: UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_user(cls, user: User) -> Self:
        return cls.model_validate(user)


class TokenResponse(BaseModel):
    """Bearer credentials plus the authenticated user's safe profile."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(gt=0, description="Access-token lifetime in seconds")
    user: UserResponse
