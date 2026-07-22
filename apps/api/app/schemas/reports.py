"""Read-only evaluation, ranking, audit, and procurement report contracts."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.procurement import ProcurementRequestResponse
from app.schemas.quotation import QuotationResponse
from app.schemas.requirements import RequirementResponse
from app.schemas.workflow import AuditEventResponse, WorkflowResponse


class EvaluationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    procurement_request_id: UUID
    workflow_id: UUID | None
    items: list[dict[str, Any]]


class RankingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    procurement_request_id: UUID
    workflow_id: UUID | None
    items: list[dict[str, Any]]


class RecommendationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    procurement_request_id: UUID
    workflow_id: UUID | None
    recommendation: dict[str, Any] | None


class AuditEventListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AuditEventResponse]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)


class ProcurementReportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: ProcurementRequestResponse
    requirements: list[RequirementResponse]
    quotations: list[QuotationResponse]
    workflow: WorkflowResponse | None
    evaluations: list[dict[str, Any]]
    ranking: list[dict[str, Any]]
    recommendation: dict[str, Any] | None
    audit_integrity_verified: bool | None
