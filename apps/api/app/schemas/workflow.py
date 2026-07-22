"""Public contracts for durable procurement workflows and human approvals."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.vendor import ClarificationStatus
from app.models.workflow import ApprovalStatus, WorkflowStatus

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class WorkflowStartRequest(BaseModel):
    """Immutable identifiers needed to start a bounded evaluation run.

    Scores, requirement claims, vendor attributes, and evidence are deliberately
    absent.  The service reconstructs those inputs from tenant-owned SQL rows.
    """

    model_config = ConfigDict(extra="forbid")

    idempotency_key: ShortText
    quotation_ids: list[UUID] = Field(min_length=1, max_length=25)
    vendor_ids: list[UUID] = Field(min_length=1, max_length=25)
    max_iterations: int = Field(default=8, strict=True, ge=1, le=20)
    concurrency_limit: int = Field(default=4, strict=True, ge=1, le=10)

    @model_validator(mode="after")
    def validate_unique_identifiers(self) -> Self:
        if len(self.vendor_ids) != len(set(self.vendor_ids)):
            raise ValueError("vendor_id values must be unique")
        if len(self.quotation_ids) != len(set(self.quotation_ids)):
            raise ValueError("quotation_id values must be unique")
        return self


class WorkflowResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    organization_id: UUID
    procurement_request_id: UUID
    started_by: UUID
    status: WorkflowStatus
    state: dict[str, Any]
    state_version: int
    idempotency_key: str
    cancelled: bool
    failure_code: str | None
    failure_message: str | None
    created_at: datetime
    updated_at: datetime
    cancelled_at: datetime | None
    completed_at: datetime | None


class WorkflowListResponse(BaseModel):
    items: list[WorkflowResponse]


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    workflow_id: UUID | None
    user_id: UUID | None
    event_type: str
    node_name: str | None
    tool_name: str | None
    input_payload: dict[str, Any]
    output_summary: dict[str, Any]
    status: str
    duration_ms: int
    retry_count: int
    previous_hash: str
    event_hash: str
    created_at: datetime


class AuditTrailResponse(BaseModel):
    events: list[AuditEventResponse]
    integrity_verified: bool


class ClarificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    procurement_request_id: UUID
    vendor_id: UUID
    question: str
    related_field: str
    status: ClarificationStatus
    response: str | None
    attempt_count: int
    approved_by: UUID | None
    sent_at: datetime | None
    responded_at: datetime | None
    expires_at: datetime | None


class ClarificationDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool
    reason: str | None = Field(default=None, max_length=2_000)


class ClarificationVendorReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    response: str = Field(min_length=1, max_length=10_000)
    value: Any | None = None


class ApprovalCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_type: Literal["create_purchase_order"]
    action_payload: dict[str, Any]
    approver_id: UUID | None = None
    expires_in_minutes: int = Field(default=60, strict=True, ge=1, le=10_080)


class ApprovalCreatedResponse(BaseModel):
    id: UUID
    status: ApprovalStatus
    expires_at: datetime
    approval_token: str
    payload_hash: str


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "reject", "edit"]
    approval_token: str = Field(min_length=32, max_length=512)
    reason: str | None = Field(default=None, max_length=2_000)
    edited_payload: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_action_fields(self) -> Self:
        if self.action == "edit" and self.edited_payload is None:
            raise ValueError("edited_payload is required for edit")
        if self.action != "edit" and self.edited_payload is not None:
            raise ValueError("edited_payload is only valid for edit")
        if self.action == "reject" and not self.reason:
            raise ValueError("reason is required for rejection")
        return self


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    organization_id: UUID
    procurement_request_id: UUID
    workflow_id: UUID
    requested_by: UUID
    approver_id: UUID | None
    action_type: str
    action_payload: dict[str, Any]
    payload_hash: str
    status: ApprovalStatus
    reason: str | None
    expires_at: datetime
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ApprovalDecisionResponse(BaseModel):
    approval: ApprovalResponse
    replacement_approval: ApprovalCreatedResponse | None = None
    purchase_order_id: UUID | None = None


class PurchaseOrderDraftResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    organization_id: UUID
    procurement_request_id: UUID
    approval_id: UUID
    po_number: str
    payload: dict[str, Any]
    executed: bool
    created_at: datetime
    updated_at: datetime
