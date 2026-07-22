"""Shared, transport-safe contracts for every ProcureFlow MCP server."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class ErrorCode(StrEnum):
    """Stable machine-readable errors shared by all MCP tools."""

    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"
    TIMEOUT = "TIMEOUT"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    MALFORMED_DOCUMENT = "MALFORMED_DOCUMENT"
    LOW_CONFIDENCE_EXTRACTION = "LOW_CONFIDENCE_EXTRACTION"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class Role(StrEnum):
    REQUESTER = "requester"
    PROCUREMENT_OFFICER = "procurement_officer"
    PROCUREMENT_MANAGER = "procurement_manager"
    FINANCE_APPROVER = "finance_approver"
    DIRECTOR = "director"
    ADMIN = "admin"


READ_ROLES = frozenset(Role)
WRITE_ROLES = frozenset(
    {Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.DIRECTOR, Role.ADMIN}
)
APPROVER_ROLES = frozenset(
    {Role.PROCUREMENT_MANAGER, Role.FINANCE_APPROVER, Role.DIRECTOR, Role.ADMIN}
)


class Credential(BaseModel):
    """Bearer credential supplied by a trusted MCP client.

    Production deployments should put the MCP server behind OAuth and map the
    verified transport identity to this contract. The built-in tokens are only
    for the deliberately isolated public demo.
    """

    model_config = ConfigDict(extra="forbid")

    bearer_token: SecretStr


class Identity(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: str
    organization_id: str
    role: Role


class StructuredError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ErrorCode
    message: str
    retryable: bool
    details: dict[str, Any] = Field(default_factory=dict)
    correlation_id: UUID


class ResponseMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correlation_id: UUID
    served_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    duplicate: bool = False
    warnings: list[str] = Field(default_factory=list)


class ToolResponse(BaseModel):
    """Uniform success/error envelope returned by every tool."""

    model_config = ConfigDict(extra="forbid")

    success: bool
    data: dict[str, Any] | None = None
    error: StructuredError | None = None
    meta: ResponseMeta

    @model_validator(mode="after")
    def response_shape_is_consistent(self) -> ToolResponse:
        if self.success == (self.error is not None):
            msg = "successful responses cannot have errors; failures must have one"
            raise ValueError(msg)
        return self

    @classmethod
    def ok(
        cls,
        data: dict[str, Any],
        *,
        correlation_id: UUID | None = None,
        duplicate: bool = False,
        warnings: list[str] | None = None,
    ) -> ToolResponse:
        return cls(
            success=True,
            data=data,
            meta=ResponseMeta(
                correlation_id=correlation_id or uuid4(),
                duplicate=duplicate,
                warnings=warnings or [],
            ),
        )

    @classmethod
    def fail(
        cls,
        code: ErrorCode,
        message: str,
        *,
        retryable: bool,
        correlation_id: UUID | None = None,
        details: dict[str, Any] | None = None,
    ) -> ToolResponse:
        resolved_id = correlation_id or uuid4()
        return cls(
            success=False,
            error=StructuredError(
                code=code,
                message=message,
                retryable=retryable,
                details=details or {},
                correlation_id=resolved_id,
            ),
            meta=ResponseMeta(correlation_id=resolved_id),
        )


class HealthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_dependencies: bool = True


class PaginationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
