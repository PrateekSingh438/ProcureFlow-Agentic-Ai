"""Frontend-facing, tenant-scoped workspace projection and decisions.

The core APIs intentionally expose normalized resources.  This adapter keeps the
browser thin by projecting those resources into the read model used by the web
application; it never returns credentials or approval challenges.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal, NoReturn, cast

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, utc_now
from app.models import Organization, ProcurementRequest, User, UserRole
from app.models.extracted_field import ExtractedField, VerificationState
from app.models.quotation import Quotation, QuotationExtractionStatus
from app.models.requirement import Requirement, RequirementPriority
from app.models.vendor import ClarificationRequest, ClarificationStatus, Vendor, VendorEvaluation
from app.models.workflow import AuditEvent, WorkflowRun
from app.security.dependencies import get_current_user, require_roles
from app.services.approvals import (
    ApprovalConflictError,
    ApprovalError,
    ApprovalNotFoundError,
    ApprovalPermissionError,
    ApprovalService,
)

router = APIRouter(prefix="/api/v1", tags=["workspace"])

SessionDependency = Annotated[AsyncSession, Depends(get_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]
ApproverDependency = Annotated[
    User,
    Depends(require_roles(UserRole.manager, UserRole.director, UserRole.admin)),
]

UiRequestStatus = Literal[
    "draft",
    "collecting_quotes",
    "evaluating",
    "needs_clarification",
    "awaiting_approval",
    "approved",
    "rejected",
    "manual_review",
    "failed",
]


class WorkspaceUser(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    email: str
    role: str
    organization: str


class WorkspaceRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    value: str
    importance: Literal["required", "preferred"]


class WorkspaceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    value: str
    page: int = Field(gt=0)
    confidence: float = Field(ge=0, le=1)
    excerpt: str


class WorkspaceQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    vendorId: str | None = None
    vendor: str
    isRecommended: bool
    total: float
    score: float = Field(ge=0, le=100)
    deliveryDays: int = Field(gt=0)
    paymentTerms: str
    warranty: str
    status: Literal["verified", "review_needed", "processing", "failed"]
    strengths: list[str]
    risks: list[str]
    evidence: list[WorkspaceEvidence]


class WorkspaceRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["recommend_vendor", "insufficient_evidence"]
    vendorId: str | None
    vendor: str | None
    quotationId: str | None
    amount: float | None
    currency: str | None
    finalScore: float | None
    confidence: Literal["low", "medium", "high"]
    reason: str
    approvalStatus: str | None


class WorkspaceTimelineEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    description: str
    timestamp: datetime
    stage: Literal["complete", "active", "waiting", "warning"]
    actor: str


class WorkspaceClarification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    question: str
    context: str
    requestedAt: datetime
    status: Literal["open", "answered"]
    answer: str | None = None


class WorkspaceAuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    actor: str
    action: str
    object: str
    timestamp: datetime
    detail: str
    tone: Literal["neutral", "success", "warning"]


class WorkspaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    reference: str
    title: str
    category: str
    owner: str
    budget: float = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    status: UiRequestStatus
    progress: float = Field(ge=0, le=100)
    dueDate: datetime
    createdAt: datetime
    description: str
    requirements: list[WorkspaceRequirement]
    quotes: list[WorkspaceQuote]
    timeline: list[WorkspaceTimelineEvent]
    clarifications: list[WorkspaceClarification]
    audit: list[WorkspaceAuditEvent]
    recommendation: WorkspaceRecommendation | None


class WorkspaceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: WorkspaceUser
    requests: list[WorkspaceRequest]


class WorkspaceApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=2_000)


class WorkspaceApprovalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requestId: str
    decision: Literal["approved", "rejected"]
    note: str
    recordedAt: datetime


_STATUS: dict[str, tuple[UiRequestStatus, float]] = {
    "draft": ("draft", 12),
    "validating": ("collecting_quotes", 24),
    "awaiting_documents": ("collecting_quotes", 35),
    "evaluating": ("evaluating", 62),
    "clarification_required": ("needs_clarification", 72),
    "awaiting_approval": ("awaiting_approval", 88),
    "approved": ("approved", 100),
    "completed": ("manual_review", 92),
    "rejected": ("rejected", 100),
    "failed": ("failed", 100),
}


def _display_value(value: Any, unit: str | None = None) -> str:
    if isinstance(value, list):
        text = ", ".join(str(item) for item in value)
    elif isinstance(value, bool):
        text = "Yes" if value else "No"
    elif value is None:
        text = "Not specified"
    else:
        text = str(value)
    return f"{text} {unit}".strip() if unit else text


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        converted = float(Decimal(str(value)))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return converted if converted == converted and abs(converted) != float("inf") else None


def _safe_detail(event: AuditEvent) -> str:
    summary = event.output_summary or event.input_payload
    if not summary:
        return "Workflow event recorded."
    return json.dumps(summary, sort_keys=True, default=str, separators=(", ", ": "))[:500]


def _event_tone(event: AuditEvent) -> Literal["neutral", "success", "warning"]:
    material = f"{event.status} {event.event_type}".casefold()
    if any(word in material for word in ("failed", "reject", "error", "conflict")):
        return "warning"
    if any(word in material for word in ("complete", "approve", "created")):
        return "success"
    return "neutral"


def _user_name(
    user_names: dict[uuid.UUID, str],
    user_id: uuid.UUID | None,
    fallback: str,
) -> str:
    return user_names.get(user_id, fallback) if user_id is not None else fallback


def _quote_status(
    quotation: Quotation,
) -> Literal["verified", "review_needed", "processing", "failed"]:
    if quotation.extraction_status == QuotationExtractionStatus.failed:
        return "failed"
    if quotation.extraction_status in {
        QuotationExtractionStatus.pending,
        QuotationExtractionStatus.extracting,
    }:
        return "processing"
    if (
        quotation.extraction_status == QuotationExtractionStatus.completed
        and quotation.extraction_confidence >= 0.8
    ):
        return "verified"
    return "review_needed"


def _raise_approval_error(error: ApprovalError) -> NoReturn:
    if isinstance(error, ApprovalNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if isinstance(error, ApprovalPermissionError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    if isinstance(error, ApprovalConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=str(error),
    ) from error


@router.get("/workspace", response_model=WorkspaceResponse)
async def get_workspace(
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> WorkspaceResponse:
    """Return a credential-free projection containing only the caller's tenant."""

    organization = await session.scalar(
        select(Organization).where(Organization.id == current_user.organization_id)
    )
    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Organization unavailable",
        )

    request_rows = list(
        (
            await session.scalars(
                select(ProcurementRequest)
                .where(ProcurementRequest.organization_id == current_user.organization_id)
                .order_by(ProcurementRequest.created_at.desc(), ProcurementRequest.id.desc())
            )
        ).all()
    )
    request_ids = [item.id for item in request_rows]
    if not request_ids:
        return WorkspaceResponse(
            user=WorkspaceUser(
                name=current_user.name,
                email=current_user.email,
                role=current_user.role.value.replace("_", " ").title(),
                organization=organization.name,
            ),
            requests=[],
        )

    users = list(
        (
            await session.scalars(
                select(User).where(User.organization_id == current_user.organization_id)
            )
        ).all()
    )
    user_names = {item.id: item.name for item in users}
    requirements = list(
        (
            await session.scalars(
                select(Requirement).where(Requirement.procurement_request_id.in_(request_ids))
            )
        ).all()
    )
    quotations = list(
        (
            await session.scalars(
                select(Quotation).where(
                    Quotation.organization_id == current_user.organization_id,
                    Quotation.procurement_request_id.in_(request_ids),
                )
            )
        ).all()
    )
    quotation_ids = [item.id for item in quotations]
    vendor_ids = [item.vendor_id for item in quotations if item.vendor_id is not None]
    vendors = list(
        (
            await session.scalars(
                select(Vendor).where(
                    Vendor.organization_id == current_user.organization_id,
                    Vendor.id.in_(vendor_ids),
                )
            )
        ).all()
    ) if vendor_ids else []
    evaluations = list(
        (
            await session.scalars(
                select(VendorEvaluation).where(
                    VendorEvaluation.organization_id == current_user.organization_id,
                    VendorEvaluation.procurement_request_id.in_(request_ids),
                )
            )
        ).all()
    )
    fields = list(
        (
            await session.scalars(
                select(ExtractedField).where(ExtractedField.quotation_id.in_(quotation_ids))
            )
        ).all()
    ) if quotation_ids else []
    clarifications = list(
        (
            await session.scalars(
                select(ClarificationRequest).where(
                    ClarificationRequest.organization_id == current_user.organization_id,
                    ClarificationRequest.procurement_request_id.in_(request_ids),
                )
            )
        ).all()
    )
    workflows = list(
        (
            await session.scalars(
                select(WorkflowRun).where(
                    WorkflowRun.organization_id == current_user.organization_id,
                    WorkflowRun.procurement_request_id.in_(request_ids),
                )
            )
        ).all()
    )
    workflow_ids = [item.id for item in workflows]
    audit_events = list(
        (
            await session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.organization_id == current_user.organization_id,
                    AuditEvent.workflow_id.in_(workflow_ids),
                )
                .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            )
        ).all()
    ) if workflow_ids else []

    requirements_by_request: defaultdict[uuid.UUID, list[Requirement]] = defaultdict(list)
    quotes_by_request: defaultdict[uuid.UUID, list[Quotation]] = defaultdict(list)
    clarifications_by_request: defaultdict[
        uuid.UUID, list[ClarificationRequest]
    ] = defaultdict(list)
    events_by_workflow: defaultdict[uuid.UUID, list[AuditEvent]] = defaultdict(list)
    for requirement in requirements:
        requirements_by_request[requirement.procurement_request_id].append(requirement)
    for quotation in quotations:
        quotes_by_request[quotation.procurement_request_id].append(quotation)
    for clarification in clarifications:
        clarifications_by_request[clarification.procurement_request_id].append(clarification)
    for event in audit_events:
        if event.workflow_id is not None:
            events_by_workflow[event.workflow_id].append(event)

    vendors_by_id = {item.id: item for item in vendors}
    evaluations_by_pair = {
        (item.procurement_request_id, item.vendor_id): item for item in evaluations
    }
    fields_by_quote: defaultdict[uuid.UUID, list[ExtractedField]] = defaultdict(list)
    for extracted_field in fields:
        fields_by_quote[extracted_field.quotation_id].append(extracted_field)
    workflow_by_request = {
        item.procurement_request_id: item
        for item in sorted(workflows, key=lambda row: (row.created_at, row.id))
    }

    projected: list[WorkspaceRequest] = []
    for procurement_request in request_rows:
        ui_status, progress = _STATUS[procurement_request.status.value]
        workflow = workflow_by_request.get(procurement_request.id)
        request_events = events_by_workflow.get(workflow.id, []) if workflow else []
        recommendation_model: WorkspaceRecommendation | None = None
        recommended_quotation_id: str | None = None
        if workflow is not None:
            raw_recommendation = workflow.state.get("recommendation")
            if isinstance(raw_recommendation, dict) and raw_recommendation.get("outcome") in {
                "recommend_vendor",
                "insufficient_evidence",
            }:
                raw_action = raw_recommendation.get("approval_action")
                action = raw_action if isinstance(raw_action, dict) else raw_recommendation
                vendor_id = action.get("vendor_id")
                quotation_id = action.get("quotation_id")
                recommended_vendor_name: str | None = None
                if vendor_id is not None:
                    try:
                        vendor_row = vendors_by_id.get(uuid.UUID(str(vendor_id)))
                    except ValueError:
                        vendor_row = None
                    recommended_vendor_name = (
                        vendor_row.name if vendor_row is not None else None
                    )
                outcome = cast(
                    Literal["recommend_vendor", "insufficient_evidence"],
                    raw_recommendation["outcome"],
                )
                raw_confidence = str(raw_recommendation.get("confidence", "low"))
                confidence = cast(
                    Literal["low", "medium", "high"],
                    raw_confidence if raw_confidence in {"low", "medium", "high"} else "low",
                )
                recommendation_model = WorkspaceRecommendation(
                    outcome=outcome,
                    vendorId=str(vendor_id) if vendor_id is not None else None,
                    vendor=recommended_vendor_name
                    or (
                        str(raw_recommendation["vendor_name"])
                        if raw_recommendation.get("vendor_name") is not None
                        else None
                    ),
                    quotationId=(
                        str(quotation_id) if quotation_id is not None else None
                    ),
                    amount=_optional_float(action.get("amount")),
                    currency=(
                        str(action["currency"]) if action.get("currency") is not None else None
                    ),
                    finalScore=_optional_float(action.get("final_score")),
                    confidence=confidence,
                    reason=str(
                        raw_recommendation.get(
                            "reason", "No recommendation explanation was recorded."
                        )
                    ),
                    approvalStatus=(
                        str(workflow.state["approval_status"])
                        if workflow.state.get("approval_status") is not None
                        else None
                    ),
                )
                if outcome == "recommend_vendor" and quotation_id is not None:
                    recommended_quotation_id = str(quotation_id)
                elif (
                    outcome == "insufficient_evidence"
                    and procurement_request.status.value == "completed"
                ):
                    # A completed analysis with no executable action is not an
                    # approved procurement outcome; keep it visibly in review.
                    ui_status = "manual_review"
                    progress = 92
        quote_models: list[WorkspaceQuote] = []
        for quotation in quotes_by_request[procurement_request.id]:
            vendor = vendors_by_id.get(quotation.vendor_id) if quotation.vendor_id else None
            evaluation = (
                evaluations_by_pair.get((procurement_request.id, quotation.vendor_id))
                if quotation.vendor_id
                else None
            )
            evidence = [
                WorkspaceEvidence(
                    field=field.field_name.replace("_", " ").title(),
                    value=_display_value(field.normalized_value, field.unit),
                    page=field.source_page,
                    confidence=field.confidence,
                    excerpt=field.source_excerpt or field.raw_value or "Source value recorded.",
                )
                for field in fields_by_quote[quotation.id]
                if field.source_page is not None and field.source_page > 0
            ]
            risks: list[str] = []
            strengths: list[str] = []
            if evaluation is not None:
                strengths = [
                    f"{len(evaluation.mandatory_requirements_passed)} mandatory requirements passed"
                ]
                risks = [
                    *[str(value) for value in evaluation.mandatory_requirements_failed],
                    *[f"Missing: {value}" for value in evaluation.missing_fields],
                    *[f"Disputed: {value}" for value in evaluation.disputed_fields],
                ]
            if not strengths:
                strengths = ["Quotation evidence captured"] if evidence else []
            if not risks and any(
                field.verification_state
                in {
                    VerificationState.disputed,
                    VerificationState.missing,
                    VerificationState.low_confidence,
                }
                for field in fields_by_quote[quotation.id]
            ):
                risks = ["One or more extracted fields require review"]
            score = (
                float(evaluation.final_score)
                if evaluation is not None
                and str(evaluation.explanation.get("quotation_id")) == str(quotation.id)
                else round(quotation.extraction_confidence * 100, 2)
            )
            quote_models.append(
                WorkspaceQuote(
                    id=str(quotation.id),
                    vendorId=(str(quotation.vendor_id) if quotation.vendor_id else None),
                    vendor=vendor.name if vendor else "Unassigned vendor",
                    isRecommended=str(quotation.id) == recommended_quotation_id,
                    total=float(quotation.total or Decimal("0")),
                    score=max(0, min(100, score)),
                    deliveryDays=max(1, quotation.delivery_days or 1),
                    paymentTerms=quotation.payment_terms or "Not specified",
                    warranty=(
                        f"{quotation.warranty_months} months"
                        if quotation.warranty_months is not None
                        else "Not specified"
                    ),
                    status=_quote_status(quotation),
                    strengths=strengths,
                    risks=risks,
                    evidence=evidence,
                )
            )
        quote_models.sort(
            key=lambda item: (not item.isRecommended, -item.score, item.vendor.casefold(), item.id)
        )

        requirement_models = [
            WorkspaceRequirement(
                id=str(item.id),
                label=item.name,
                value=_display_value(item.expected_value, item.unit),
                importance=(
                    "required" if item.priority == RequirementPriority.mandatory else "preferred"
                ),
            )
            for item in sorted(
                requirements_by_request[procurement_request.id],
                key=lambda row: (row.created_at, row.id),
            )
        ]
        clarification_models = [
            WorkspaceClarification(
                id=str(item.id),
                question=item.question,
                context=item.related_field,
                requestedAt=item.created_at,
                status=(
                    "answered"
                    if item.status == ClarificationStatus.responded and item.response
                    else "open"
                ),
                answer=item.response,
            )
            for item in clarifications_by_request[procurement_request.id]
        ]
        audit_models = [
            WorkspaceAuditEvent(
                id=str(item.id),
                actor=_user_name(user_names, item.user_id, "ProcureFlow agent"),
                action=item.event_type.replace("_", " ").title(),
                object=procurement_request.title,
                timestamp=item.created_at,
                detail=_safe_detail(item),
                tone=_event_tone(item),
            )
            for item in request_events
        ]
        timeline_models = [
            WorkspaceTimelineEvent(
                id=str(item.id),
                title=item.event_type.replace("_", " ").title(),
                description=_safe_detail(item),
                timestamp=item.created_at,
                stage=("warning" if _event_tone(item) == "warning" else "complete"),
                actor=_user_name(user_names, item.user_id, "ProcureFlow agent"),
            )
            for item in reversed(request_events)
        ]
        if not timeline_models:
            timeline_models.append(
                WorkspaceTimelineEvent(
                    id=f"created-{procurement_request.id}",
                    title="Request created",
                    description="The procurement request was securely saved.",
                    timestamp=procurement_request.created_at,
                    stage="complete",
                    actor=user_names.get(procurement_request.created_by, "Procurement user"),
                )
            )

        projected.append(
            WorkspaceRequest(
                id=str(procurement_request.id),
                reference=f"PF-{str(procurement_request.id)[:8].upper()}",
                title=procurement_request.title,
                category=procurement_request.category,
                owner=user_names.get(procurement_request.created_by, "Procurement user"),
                budget=float(procurement_request.budget_amount),
                currency=procurement_request.budget_currency,
                status=ui_status,
                progress=progress,
                dueDate=(
                    procurement_request.submission_deadline
                    or procurement_request.evaluation_deadline
                    or procurement_request.created_at
                ),
                createdAt=procurement_request.created_at,
                description=procurement_request.description,
                requirements=requirement_models,
                quotes=quote_models,
                timeline=timeline_models,
                clarifications=clarification_models,
                audit=audit_models,
                recommendation=recommendation_model,
            )
        )

    return WorkspaceResponse(
        user=WorkspaceUser(
            name=current_user.name,
            email=current_user.email,
            role=current_user.role.value.replace("_", " ").title(),
            organization=organization.name,
        ),
        requests=projected,
    )


@router.post(
    "/procurement-requests/{request_id}/approval",
    response_model=WorkspaceApprovalResponse,
)
async def decide_workspace_approval(
    request_id: uuid.UUID,
    payload: WorkspaceApprovalRequest,
    session: SessionDependency,
    current_user: ApproverDependency,
) -> WorkspaceApprovalResponse:
    """Issue and consume an opaque, one-use approval challenge without exposing it."""

    if payload.decision == "rejected" and not payload.note.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A rejection reason is required",
        )
    try:
        await ApprovalService(session).issue_and_decide_for_request(
            request_id=request_id,
            actor=current_user,
            decision=payload.decision,
            reason=payload.note.strip() or None,
        )
    except ApprovalError as exc:
        _raise_approval_error(exc)
    return WorkspaceApprovalResponse(
        requestId=str(request_id),
        decision=payload.decision,
        note=payload.note.strip(),
        recordedAt=utc_now(),
    )
