"""Safe mock communication MCP server with explicit human approval."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .contracts import (
    APPROVER_ROLES,
    READ_ROLES,
    WRITE_ROLES,
    Credential,
    ErrorCode,
    HealthInput,
    ToolResponse,
)
from .runtime import (
    DependencyUnavailable,
    DomainFailure,
    IdempotencyStore,
    SlidingWindowRateLimiter,
    ToolRuntime,
    response_dict,
)


class CreateClarificationDraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: UUID
    questions: list[str] = Field(min_length=1, max_length=20)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @field_validator("questions")
    @classmethod
    def questions_are_actionable(cls, value: list[str]) -> list[str]:
        normalized = [question.strip() for question in value]
        if any(len(question) < 3 or len(question) > 500 for question in normalized):
            raise ValueError("each question must contain between 3 and 500 characters")
        if len(set(normalized)) != len(normalized):
            raise ValueError("questions must be unique")
        return normalized


class SendClarificationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_id: UUID
    human_approved: bool
    idempotency_key: str = Field(min_length=8, max_length=128)


class VendorResponsesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: UUID
    request_id: UUID


class AttachResponseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    response_id: UUID
    request_id: UUID
    idempotency_key: str = Field(min_length=8, max_length=128)


class ClarificationDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    organization_id: str
    vendor_id: UUID
    questions: list[str]
    status: str
    created_by: str
    approved_by: str | None = None
    sent_at: datetime | None = None


class VendorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    organization_id: str
    vendor_id: UUID
    request_id: UUID
    body: str
    received_at: datetime
    attached_request_id: UUID | None = None


class CommunicationStore:
    def __init__(self) -> None:
        self.drafts: dict[UUID, ClarificationDraft] = {}
        demo_response_id = UUID("40000000-0000-4000-8000-000000000001")
        self.responses: dict[UUID, VendorResponse] = {
            demo_response_id: VendorResponse(
                id=demo_response_id,
                organization_id="org-demo",
                vendor_id=UUID("10000000-0000-4000-8000-000000000001"),
                request_id=UUID("20000000-0000-4000-8000-000000000001"),
                body="Warranty is 24 months and delivery is available within 14 days.",
                received_at=datetime.now(UTC),
            )
        }
        self.mock_inbox: list[dict[str, Any]] = []
        self.delivery_available = True
        self.lock = asyncio.Lock()


class CommunicationService:
    def __init__(
        self,
        *,
        runtime: ToolRuntime | None = None,
        store: CommunicationStore | None = None,
        idempotency: IdempotencyStore | None = None,
        limiter: SlidingWindowRateLimiter | None = None,
    ) -> None:
        self.runtime = runtime or ToolRuntime("communication-mcp")
        self.store = store or CommunicationStore()
        self.idempotency = idempotency or IdempotencyStore()
        self.limiter = limiter or SlidingWindowRateLimiter(limit=5)

    def _draft(self, draft_id: UUID, organization_id: str) -> ClarificationDraft:
        draft = self.store.drafts.get(draft_id)
        if draft is None or draft.organization_id != organization_id:
            raise DomainFailure(
                ErrorCode.RESOURCE_NOT_FOUND, "Clarification draft not found"
            )
        return draft

    async def create_clarification_draft(
        self,
        payload: CreateClarificationDraftInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: CreateClarificationDraftInput, identity: Any
        ) -> dict[str, Any]:
            scope = (
                identity.organization_id,
                "create_clarification_draft",
                request.idempotency_key,
            )
            fingerprint = self.idempotency.fingerprint(request)
            async with self.store.lock:
                prior = await self.idempotency.get(scope, fingerprint)
                if prior is not None:
                    return {**prior, "duplicate": True}
                draft = ClarificationDraft(
                    id=uuid4(),
                    organization_id=identity.organization_id,
                    vendor_id=request.vendor_id,
                    questions=request.questions,
                    status="draft",
                    created_by=identity.user_id,
                )
                self.store.drafts[draft.id] = draft
                result = {
                    "draft_id": str(draft.id),
                    "status": draft.status,
                    "delivery_mode": "mock_inbox",
                    "duplicate": False,
                }
                await self.idempotency.save(scope, fingerprint, result)
                return result

        return await self.runtime.invoke(
            "create_clarification_draft",
            CreateClarificationDraftInput,
            payload,
            credential,
            WRITE_ROLES,
            handler,
        )

    async def send_clarification_request(
        self,
        payload: SendClarificationInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: SendClarificationInput, identity: Any
        ) -> dict[str, Any]:
            if not request.human_approved:
                raise DomainFailure(
                    ErrorCode.FORBIDDEN,
                    "Human approval is required before external communication",
                    details={"approval_required": True},
                )
            scope = (
                identity.organization_id,
                "send_clarification_request",
                request.idempotency_key,
            )
            fingerprint = self.idempotency.fingerprint(request)
            async with self.store.lock:
                prior = await self.idempotency.get(scope, fingerprint)
                if prior is not None:
                    return {**prior, "duplicate": True}
                draft = self._draft(request.draft_id, identity.organization_id)
                if draft.status == "sent":
                    raise DomainFailure(
                        ErrorCode.CONFLICT,
                        "Clarification draft has already been sent",
                        details={"draft_id": str(draft.id)},
                    )
                await self.limiter.consume(identity.organization_id)
                draft.approved_by = identity.user_id
                if not self.store.delivery_available:
                    draft.status = "approved_not_sent"
                    raise DependencyUnavailable(
                        "mock_inbox",
                        details={
                            "partial_result": "human_approval_recorded",
                            "draft_id": str(draft.id),
                        },
                    )
                draft.status = "sent"
                draft.sent_at = datetime.now(UTC)
                self.store.mock_inbox.append(
                    {
                        "draft_id": str(draft.id),
                        "vendor_id": str(draft.vendor_id),
                        "questions": list(draft.questions),
                        "sent_at": draft.sent_at.isoformat(),
                    }
                )
                result = {
                    "draft_id": str(draft.id),
                    "status": draft.status,
                    "delivery_mode": "mock_inbox",
                    "duplicate": False,
                }
                await self.idempotency.save(scope, fingerprint, result)
                return result

        return await self.runtime.invoke(
            "send_clarification_request",
            SendClarificationInput,
            payload,
            credential,
            APPROVER_ROLES,
            handler,
        )

    async def get_vendor_responses(
        self,
        payload: VendorResponsesInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: VendorResponsesInput, identity: Any
        ) -> dict[str, Any]:
            matches = [
                response.model_dump(mode="json")
                for response in self.store.responses.values()
                if response.organization_id == identity.organization_id
                and response.vendor_id == request.vendor_id
                and response.request_id == request.request_id
            ]
            return {
                "items": matches,
                "total": len(matches),
                "delivery_mode": "mock_inbox",
            }

        return await self.runtime.invoke(
            "get_vendor_responses",
            VendorResponsesInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def attach_response_to_request(
        self,
        payload: AttachResponseInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: AttachResponseInput, identity: Any
        ) -> dict[str, Any]:
            scope = (
                identity.organization_id,
                "attach_response_to_request",
                request.idempotency_key,
            )
            fingerprint = self.idempotency.fingerprint(request)
            async with self.store.lock:
                prior = await self.idempotency.get(scope, fingerprint)
                if prior is not None:
                    return {**prior, "duplicate": True}
                response = self.store.responses.get(request.response_id)
                if (
                    response is None
                    or response.organization_id != identity.organization_id
                ):
                    raise DomainFailure(
                        ErrorCode.RESOURCE_NOT_FOUND, "Vendor response not found"
                    )
                if response.request_id != request.request_id:
                    raise DomainFailure(
                        ErrorCode.INVALID_ARGUMENT,
                        "Response belongs to a different procurement request",
                    )
                response.attached_request_id = request.request_id
                result = {
                    "response_id": str(response.id),
                    "request_id": str(request.request_id),
                    "attached": True,
                    "duplicate": False,
                }
                await self.idempotency.save(scope, fingerprint, result)
                return result

        return await self.runtime.invoke(
            "attach_response_to_request",
            AttachResponseInput,
            payload,
            credential,
            WRITE_ROLES,
            handler,
        )


def build_server(service: CommunicationService | None = None) -> FastMCP:
    implementation = service or CommunicationService()
    server = FastMCP(
        "ProcureFlow Communication MCP", json_response=True, stateless_http=True
    )

    @server.tool()
    async def health(request: HealthInput) -> dict[str, Any]:
        """Report the mocked inbox health without exposing credentials."""
        dependencies = (
            {"mock_inbox": implementation.store.delivery_available}
            if request.include_dependencies
            else {}
        )
        return response_dict(implementation.runtime.health(dependencies=dependencies))

    @server.tool()
    async def create_clarification_draft(
        request: CreateClarificationDraftInput, credential: Credential
    ) -> dict[str, Any]:
        """Create a draft; this never sends external communication."""
        return response_dict(
            await implementation.create_clarification_draft(request, credential)
        )

    @server.tool()
    async def send_clarification_request(
        request: SendClarificationInput, credential: Credential
    ) -> dict[str, Any]:
        """Send to the mock inbox only after an approver explicitly approves."""
        return response_dict(
            await implementation.send_clarification_request(request, credential)
        )

    @server.tool()
    async def get_vendor_responses(
        request: VendorResponsesInput, credential: Credential
    ) -> dict[str, Any]:
        """Get organization-scoped mock inbox responses."""
        return response_dict(
            await implementation.get_vendor_responses(request, credential)
        )

    @server.tool()
    async def attach_response_to_request(
        request: AttachResponseInput, credential: Credential
    ) -> dict[str, Any]:
        """Attach a received response idempotently to its request."""
        return response_dict(
            await implementation.attach_response_to_request(request, credential)
        )

    return server


communication_service = CommunicationService()
mcp = build_server(communication_service)


if __name__ == "__main__":
    mcp.run(transport="stdio")
