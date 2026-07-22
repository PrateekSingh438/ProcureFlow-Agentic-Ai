"""Transactional procurement MCP server with validated state transitions."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field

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
    DomainFailure,
    IdempotencyStore,
    ToolRuntime,
    response_dict,
)


class WorkflowStatus(StrEnum):
    DRAFT = "draft"
    EVALUATING = "evaluating"
    APPROVAL_PENDING = "approval_pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    PURCHASE_ORDER_DRAFTED = "purchase_order_drafted"


class CreateProcurementRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    category: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0, le=1_000_000)
    budget: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    deadline: datetime
    idempotency_key: str = Field(min_length=8, max_length=128)


class ProcurementRequestIdInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID


class SaveVendorEvaluationInput(ProcurementRequestIdInput):
    vendor_id: UUID
    evaluation: dict[str, Any]
    idempotency_key: str = Field(min_length=8, max_length=128)


class RecommendationInput(ProcurementRequestIdInput):
    selected_vendor_id: UUID
    rationale: str = Field(min_length=10, max_length=5000)
    confidence: float = Field(ge=0, le=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class PurchaseOrderDraftInput(ProcurementRequestIdInput):
    vendor_id: UUID
    idempotency_key: str = Field(min_length=8, max_length=128)


class ProcurementRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    organization_id: str
    created_by: str
    title: str
    description: str
    category: str
    quantity: int
    budget: Decimal
    currency: str
    deadline: datetime
    status: WorkflowStatus
    evaluations: dict[str, dict[str, Any]] = Field(default_factory=dict)
    recommendation: dict[str, Any] | None = None
    purchase_order_draft: dict[str, Any] | None = None
    timeline: list[dict[str, Any]] = Field(default_factory=list)


class ProcurementStore:
    def __init__(self) -> None:
        self.requests: dict[UUID, ProcurementRecord] = {}
        self.available = True
        self.lock = asyncio.Lock()


class ProcurementService:
    def __init__(
        self,
        *,
        runtime: ToolRuntime | None = None,
        store: ProcurementStore | None = None,
        idempotency: IdempotencyStore | None = None,
    ) -> None:
        self.runtime = runtime or ToolRuntime("procurement-mcp")
        self.store = store or ProcurementStore()
        self.idempotency = idempotency or IdempotencyStore()

    def _record(self, request_id: UUID, organization_id: str) -> ProcurementRecord:
        record = self.store.requests.get(request_id)
        if record is None or record.organization_id != organization_id:
            raise DomainFailure(
                ErrorCode.RESOURCE_NOT_FOUND, "Procurement request not found"
            )
        return record

    @staticmethod
    def _event(action: str, actor_id: str, **details: Any) -> dict[str, Any]:
        return {
            "action": action,
            "actor_id": actor_id,
            "occurred_at": datetime.now(UTC).isoformat(),
            **details,
        }

    async def create_procurement_request(
        self,
        payload: CreateProcurementRequestInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: CreateProcurementRequestInput, identity: Any
        ) -> dict[str, Any]:
            if request.deadline.tzinfo is None or request.deadline.utcoffset() is None:
                raise DomainFailure(
                    ErrorCode.INVALID_ARGUMENT,
                    "deadline must include a timezone offset",
                )
            if request.deadline <= datetime.now(UTC):
                raise DomainFailure(
                    ErrorCode.INVALID_ARGUMENT, "deadline must be in the future"
                )
            scope = (
                identity.organization_id,
                "create_procurement_request",
                request.idempotency_key,
            )
            fingerprint = self.idempotency.fingerprint(request)
            async with self.store.lock:
                prior = await self.idempotency.get(scope, fingerprint)
                if prior is not None:
                    return {**prior, "duplicate": True}
                record = ProcurementRecord(
                    id=uuid4(),
                    organization_id=identity.organization_id,
                    created_by=identity.user_id,
                    title=request.title,
                    description=request.description,
                    category=request.category,
                    quantity=request.quantity,
                    budget=request.budget,
                    currency=request.currency,
                    deadline=request.deadline,
                    status=WorkflowStatus.DRAFT,
                    timeline=[self._event("request_created", identity.user_id)],
                )
                self.store.requests[record.id] = record
                result = {
                    "request_id": str(record.id),
                    "status": record.status.value,
                    "duplicate": False,
                }
                await self.idempotency.save(scope, fingerprint, result)
                return result

        return await self.runtime.invoke(
            "create_procurement_request",
            CreateProcurementRequestInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def get_procurement_request(
        self,
        payload: ProcurementRequestIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: ProcurementRequestIdInput, identity: Any
        ) -> dict[str, Any]:
            return self._record(
                request.request_id, identity.organization_id
            ).model_dump(mode="json")

        return await self.runtime.invoke(
            "get_procurement_request",
            ProcurementRequestIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def save_vendor_evaluation(
        self,
        payload: SaveVendorEvaluationInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: SaveVendorEvaluationInput, identity: Any
        ) -> dict[str, Any]:
            if not request.evaluation:
                raise DomainFailure(
                    ErrorCode.INVALID_ARGUMENT, "evaluation cannot be empty"
                )
            scope = (
                identity.organization_id,
                "save_vendor_evaluation",
                request.idempotency_key,
            )
            fingerprint = self.idempotency.fingerprint(request)
            async with self.store.lock:
                prior = await self.idempotency.get(scope, fingerprint)
                if prior is not None:
                    return {**prior, "duplicate": True}
                record = self._record(request.request_id, identity.organization_id)
                if record.status not in {
                    WorkflowStatus.DRAFT,
                    WorkflowStatus.EVALUATING,
                }:
                    raise DomainFailure(
                        ErrorCode.CONFLICT,
                        "Vendor evaluations cannot be changed in the current state",
                        details={"status": record.status.value},
                    )
                record.evaluations[str(request.vendor_id)] = dict(request.evaluation)
                record.status = WorkflowStatus.EVALUATING
                record.timeline.append(
                    self._event(
                        "vendor_evaluation_saved",
                        identity.user_id,
                        vendor_id=str(request.vendor_id),
                    )
                )
                result = {
                    "request_id": str(record.id),
                    "vendor_id": str(request.vendor_id),
                    "status": record.status.value,
                    "duplicate": False,
                }
                await self.idempotency.save(scope, fingerprint, result)
                return result

        return await self.runtime.invoke(
            "save_vendor_evaluation",
            SaveVendorEvaluationInput,
            payload,
            credential,
            WRITE_ROLES,
            handler,
        )

    async def submit_for_approval(
        self,
        payload: RecommendationInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: RecommendationInput, identity: Any
        ) -> dict[str, Any]:
            scope = (
                identity.organization_id,
                "submit_for_approval",
                request.idempotency_key,
            )
            fingerprint = self.idempotency.fingerprint(request)
            async with self.store.lock:
                prior = await self.idempotency.get(scope, fingerprint)
                if prior is not None:
                    return {**prior, "duplicate": True}
                record = self._record(request.request_id, identity.organization_id)
                if record.status != WorkflowStatus.EVALUATING:
                    raise DomainFailure(
                        ErrorCode.CONFLICT,
                        "Only an evaluating request can be submitted for approval",
                        details={"status": record.status.value},
                    )
                if str(request.selected_vendor_id) not in record.evaluations:
                    raise DomainFailure(
                        ErrorCode.INVALID_ARGUMENT,
                        "The selected vendor does not have a saved evaluation",
                    )
                record.recommendation = {
                    "selected_vendor_id": str(request.selected_vendor_id),
                    "rationale": request.rationale,
                    "confidence": request.confidence,
                }
                record.status = WorkflowStatus.APPROVAL_PENDING
                record.timeline.append(
                    self._event("submitted_for_approval", identity.user_id)
                )
                result = {
                    "request_id": str(record.id),
                    "status": record.status.value,
                    "duplicate": False,
                }
                await self.idempotency.save(scope, fingerprint, result)
                return result

        return await self.runtime.invoke(
            "submit_for_approval",
            RecommendationInput,
            payload,
            credential,
            WRITE_ROLES,
            handler,
        )

    async def create_purchase_order_draft(
        self,
        payload: PurchaseOrderDraftInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: PurchaseOrderDraftInput, identity: Any
        ) -> dict[str, Any]:
            scope = (
                identity.organization_id,
                "create_purchase_order_draft",
                request.idempotency_key,
            )
            fingerprint = self.idempotency.fingerprint(request)
            async with self.store.lock:
                prior = await self.idempotency.get(scope, fingerprint)
                if prior is not None:
                    return {**prior, "duplicate": True}
                record = self._record(request.request_id, identity.organization_id)
                if record.status != WorkflowStatus.APPROVED:
                    raise DomainFailure(
                        ErrorCode.CONFLICT,
                        "A purchase-order draft requires an approved request",
                        details={"status": record.status.value},
                    )
                selected = (record.recommendation or {}).get("selected_vendor_id")
                if selected != str(request.vendor_id):
                    raise DomainFailure(
                        ErrorCode.INVALID_ARGUMENT,
                        "vendor_id must match the approved recommendation",
                    )
                purchase_order_id = f"PO-DRAFT-{str(record.id)[:8].upper()}"
                record.purchase_order_draft = {
                    "purchase_order_id": purchase_order_id,
                    "vendor_id": str(request.vendor_id),
                    "amount": str(record.budget),
                    "currency": record.currency,
                    "external_side_effect": False,
                }
                record.status = WorkflowStatus.PURCHASE_ORDER_DRAFTED
                record.timeline.append(
                    self._event("purchase_order_drafted", identity.user_id)
                )
                result = {
                    **record.purchase_order_draft,
                    "request_id": str(record.id),
                    "status": record.status.value,
                    "duplicate": False,
                }
                await self.idempotency.save(scope, fingerprint, result)
                return result

        return await self.runtime.invoke(
            "create_purchase_order_draft",
            PurchaseOrderDraftInput,
            payload,
            credential,
            APPROVER_ROLES,
            handler,
        )

    async def get_workflow_status(
        self,
        payload: ProcurementRequestIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: ProcurementRequestIdInput, identity: Any
        ) -> dict[str, Any]:
            record = self._record(request.request_id, identity.organization_id)
            return {
                "request_id": str(record.id),
                "status": record.status.value,
                "timeline": record.timeline,
                "evaluation_count": len(record.evaluations),
            }

        return await self.runtime.invoke(
            "get_workflow_status",
            ProcurementRequestIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )


def build_server(service: ProcurementService | None = None) -> FastMCP:
    implementation = service or ProcurementService()
    server = FastMCP(
        "ProcureFlow Procurement MCP", json_response=True, stateless_http=True
    )

    @server.tool()
    async def health(request: HealthInput) -> dict[str, Any]:
        """Report the transactional request-store health."""
        dependencies = (
            {"procurement_store": implementation.store.available}
            if request.include_dependencies
            else {}
        )
        return response_dict(implementation.runtime.health(dependencies=dependencies))

    @server.tool()
    async def create_procurement_request(
        request: CreateProcurementRequestInput, credential: Credential
    ) -> dict[str, Any]:
        """Create an organization-scoped request with an idempotency key."""
        return response_dict(
            await implementation.create_procurement_request(request, credential)
        )

    @server.tool()
    async def get_procurement_request(
        request: ProcurementRequestIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Get an organization-scoped procurement request."""
        return response_dict(
            await implementation.get_procurement_request(request, credential)
        )

    @server.tool()
    async def save_vendor_evaluation(
        request: SaveVendorEvaluationInput, credential: Credential
    ) -> dict[str, Any]:
        """Save one vendor evaluation within a valid workflow state."""
        return response_dict(
            await implementation.save_vendor_evaluation(request, credential)
        )

    @server.tool()
    async def submit_for_approval(
        request: RecommendationInput, credential: Credential
    ) -> dict[str, Any]:
        """Submit an evaluated recommendation for human approval."""
        return response_dict(
            await implementation.submit_for_approval(request, credential)
        )

    @server.tool()
    async def create_purchase_order_draft(
        request: PurchaseOrderDraftInput, credential: Credential
    ) -> dict[str, Any]:
        """Create a side-effect-free PO draft after approval."""
        return response_dict(
            await implementation.create_purchase_order_draft(request, credential)
        )

    @server.tool()
    async def get_workflow_status(
        request: ProcurementRequestIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Get current state and audit timeline."""
        return response_dict(
            await implementation.get_workflow_status(request, credential)
        )

    return server


procurement_service = ProcurementService()
mcp = build_server(procurement_service)


if __name__ == "__main__":
    mcp.run(transport="stdio")
