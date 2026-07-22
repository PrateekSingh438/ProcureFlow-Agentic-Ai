"""Authentication, execution boundaries, idempotency, and failure mapping."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from .contracts import Credential, ErrorCode, Identity, Role, ToolResponse

LOGGER = logging.getLogger("procureflow.mcp.audit")
InputT = TypeVar("InputT", bound=BaseModel)


class DomainFailure(Exception):
    """Expected tool failure that is safe to expose to clients."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details or {}


class DependencyUnavailable(DomainFailure):
    def __init__(
        self, dependency: str, *, details: dict[str, Any] | None = None
    ) -> None:
        merged_details: dict[str, Any] = {"dependency": dependency}
        if details:
            merged_details.update(details)
        super().__init__(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            f"{dependency} is temporarily unavailable",
            retryable=True,
            details=merged_details,
        )


class Authenticator:
    """Constant-time-ish hashed lookup for pre-verified service credentials."""

    def __init__(self, tokens: Mapping[str, Identity]) -> None:
        self._identities = {
            self._digest(token): identity for token, identity in tokens.items()
        }

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @classmethod
    def demo(cls) -> Authenticator:
        """Return isolated demo identities; never grants cross-organization access."""
        return cls(
            {
                "demo-requester-token": Identity(
                    user_id="user-requester",
                    organization_id="org-demo",
                    role=Role.REQUESTER,
                ),
                "demo-officer-token": Identity(
                    user_id="user-officer",
                    organization_id="org-demo",
                    role=Role.PROCUREMENT_OFFICER,
                ),
                "demo-manager-token": Identity(
                    user_id="user-manager",
                    organization_id="org-demo",
                    role=Role.PROCUREMENT_MANAGER,
                ),
                "demo-finance-token": Identity(
                    user_id="user-finance",
                    organization_id="org-demo",
                    role=Role.FINANCE_APPROVER,
                ),
                "demo-admin-token": Identity(
                    user_id="user-admin",
                    organization_id="org-demo",
                    role=Role.ADMIN,
                ),
                "other-org-admin-token": Identity(
                    user_id="other-admin",
                    organization_id="org-other",
                    role=Role.ADMIN,
                ),
            }
        )

    def authenticate(self, credential: Credential) -> Identity:
        raw_token = credential.bearer_token.get_secret_value()
        identity = self._identities.get(self._digest(raw_token))
        if identity is None:
            raise DomainFailure(
                ErrorCode.UNAUTHORIZED,
                "Authentication is required",
                details={"reason": "invalid_or_missing_token"},
            )
        return identity


@dataclass(frozen=True)
class IdempotencyRecord:
    fingerprint: str
    value: dict[str, Any]


class IdempotencyStore:
    """Concurrency-safe in-memory idempotency ledger for demo services."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, str, str], IdempotencyRecord] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def fingerprint(payload: BaseModel | Mapping[str, Any]) -> str:
        raw = (
            payload.model_dump(mode="json")
            if isinstance(payload, BaseModel)
            else dict(payload)
        )
        canonical = json.dumps(raw, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    async def get(
        self, scope: tuple[str, str, str], fingerprint: str
    ) -> dict[str, Any] | None:
        async with self._lock:
            existing = self._records.get(scope)
            if existing is None:
                return None
            if existing.fingerprint != fingerprint:
                raise DomainFailure(
                    ErrorCode.CONFLICT,
                    "Idempotency key was already used with a different payload",
                    details={"idempotency_key": scope[-1]},
                )
            return dict(existing.value)

    async def save(
        self,
        scope: tuple[str, str, str],
        fingerprint: str,
        value: Mapping[str, Any],
    ) -> None:
        async with self._lock:
            self._records[scope] = IdempotencyRecord(fingerprint, dict(value))


class SlidingWindowRateLimiter:
    """Small deterministic limiter suitable for the mock communication server."""

    def __init__(
        self, limit: int = 5, window: timedelta = timedelta(minutes=1)
    ) -> None:
        self.limit = limit
        self.window = window
        self._events: defaultdict[str, deque[datetime]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def consume(self, key: str) -> None:
        now = datetime.now(UTC)
        threshold = now - self.window
        async with self._lock:
            events = self._events[key]
            while events and events[0] <= threshold:
                events.popleft()
            if len(events) >= self.limit:
                retry_after = max(
                    1, int((events[0] + self.window - now).total_seconds())
                )
                raise DomainFailure(
                    ErrorCode.RATE_LIMITED,
                    "Communication rate limit exceeded",
                    retryable=True,
                    details={"retry_after_seconds": retry_after},
                )
            events.append(now)


Handler = Callable[[InputT, Identity], Awaitable[dict[str, Any]]]


class ToolRuntime:
    """Runs tool handlers inside a bounded, auditable, structured boundary."""

    def __init__(
        self,
        service_name: str,
        *,
        authenticator: Authenticator | None = None,
        timeout_seconds: float = 3.0,
    ) -> None:
        self.service_name = service_name
        self.authenticator = authenticator or Authenticator.demo()
        self.timeout_seconds = timeout_seconds

    async def invoke(
        self,
        operation: str,
        model_type: type[InputT],
        payload: InputT | Mapping[str, Any],
        credential: Credential | Mapping[str, Any],
        allowed_roles: frozenset[Role],
        handler: Handler[InputT],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolResponse:
        correlation_id = uuid4()
        identity: Identity | None = None
        stage = "credential"
        try:
            parsed_credential = Credential.model_validate(credential)
            identity = self.authenticator.authenticate(parsed_credential)
            if identity.role not in allowed_roles:
                raise DomainFailure(
                    ErrorCode.FORBIDDEN,
                    "The authenticated role cannot perform this operation",
                    details={
                        "required_roles": sorted(role.value for role in allowed_roles)
                    },
                )
            stage = "input"
            parsed_payload = model_type.model_validate(payload)
            deadline = (
                timeout_seconds if timeout_seconds is not None else self.timeout_seconds
            )
            if deadline <= 0:
                raise ValueError("timeout must be positive")
            stage = "handler"
            async with asyncio.timeout(deadline):
                data = await handler(parsed_payload, identity)
            if not isinstance(data, dict):
                raise TypeError("handler output must be an object")
            json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
            LOGGER.info(
                "mcp_tool_completed service=%s operation=%s subject=%s correlation_id=%s",
                self.service_name,
                operation,
                identity.user_id,
                correlation_id,
            )
            return ToolResponse.ok(data, correlation_id=correlation_id)
        except ValidationError as exc:
            if stage == "credential":
                return ToolResponse.fail(
                    ErrorCode.UNAUTHORIZED,
                    "Authentication is required",
                    retryable=False,
                    correlation_id=correlation_id,
                    details={"reason": "invalid_credential_contract"},
                )
            if stage == "handler":
                return ToolResponse.fail(
                    ErrorCode.INTERNAL_ERROR,
                    "Tool returned an invalid response schema",
                    retryable=False,
                    correlation_id=correlation_id,
                )
            return ToolResponse.fail(
                ErrorCode.INVALID_ARGUMENT,
                "Tool input did not match the required schema",
                retryable=False,
                correlation_id=correlation_id,
                details={
                    "validation_errors": exc.errors(
                        include_url=False, include_context=False, include_input=False
                    )
                },
            )
        except TimeoutError:
            return ToolResponse.fail(
                ErrorCode.TIMEOUT,
                "Tool execution exceeded its deadline",
                retryable=True,
                correlation_id=correlation_id,
                details={"service": self.service_name, "operation": operation},
            )
        except DomainFailure as exc:
            return ToolResponse.fail(
                exc.code,
                exc.message,
                retryable=exc.retryable,
                correlation_id=correlation_id,
                details=exc.details,
            )
        except (TypeError, ValueError) as exc:
            if stage == "handler":
                LOGGER.error(
                    "mcp_invalid_output service=%s operation=%s correlation_id=%s",
                    self.service_name,
                    operation,
                    correlation_id,
                )
                return ToolResponse.fail(
                    ErrorCode.INTERNAL_ERROR,
                    "Tool returned an invalid response schema",
                    retryable=False,
                    correlation_id=correlation_id,
                )
            return ToolResponse.fail(
                ErrorCode.INVALID_ARGUMENT,
                str(exc) or "Invalid argument",
                retryable=False,
                correlation_id=correlation_id,
            )
        except Exception:
            LOGGER.exception(
                "mcp_tool_failed service=%s operation=%s subject=%s correlation_id=%s",
                self.service_name,
                operation,
                identity.user_id if identity else "anonymous",
                correlation_id,
            )
            return ToolResponse.fail(
                ErrorCode.INTERNAL_ERROR,
                "An unexpected internal error occurred",
                retryable=False,
                correlation_id=correlation_id,
            )

    def health(self, *, dependencies: Mapping[str, bool] | None = None) -> ToolResponse:
        checks = dict(dependencies or {})
        unavailable = sorted(
            name for name, available in checks.items() if not available
        )
        return ToolResponse.ok(
            {
                "service": self.service_name,
                "status": "degraded" if unavailable else "healthy",
                "dependencies": checks,
                "unavailable_dependencies": unavailable,
            },
            warnings=[f"Unavailable dependency: {name}" for name in unavailable],
        )


def response_dict(response: ToolResponse) -> dict[str, Any]:
    """Serialize with JSON-native UUIDs and datetimes for FastMCP."""
    return response.model_dump(mode="json")
