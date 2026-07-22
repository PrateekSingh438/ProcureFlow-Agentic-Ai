"""Organization-scoped evaluation, ranking, audit, and report APIs."""

from __future__ import annotations

from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.dependencies import get_session
from app.models import (
    AuditEvent,
    ProcurementRequest,
    Quotation,
    Requirement,
    User,
    WorkflowRun,
)
from app.schemas.procurement import ProcurementRequestResponse
from app.schemas.quotation import QuotationResponse
from app.schemas.reports import (
    AuditEventListResponse,
    EvaluationListResponse,
    ProcurementReportResponse,
    RankingResponse,
    RecommendationResponse,
)
from app.schemas.requirements import RequirementResponse
from app.schemas.workflow import AuditEventResponse, WorkflowResponse
from app.security.dependencies import get_current_user
from app.services.workflows import verify_audit_chain

router = APIRouter(prefix="/api/v1", tags=["reports"])
Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]


async def _request(
    session: AsyncSession,
    request_id: UUID,
    current_user: User,
) -> ProcurementRequest:
    item = await session.scalar(
        select(ProcurementRequest).where(
            ProcurementRequest.id == request_id,
            ProcurementRequest.organization_id == current_user.organization_id,
        )
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Procurement request not found",
        )
    return item


async def _workflow(
    session: AsyncSession,
    request_id: UUID,
    current_user: User,
) -> WorkflowRun | None:
    return cast(
        WorkflowRun | None,
        await session.scalar(
            select(WorkflowRun)
            .where(
                WorkflowRun.procurement_request_id == request_id,
                WorkflowRun.organization_id == current_user.organization_id,
            )
            .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
            .limit(1)
        ),
    )


def _evaluation_items(workflow: WorkflowRun | None) -> list[dict[str, Any]]:
    if workflow is None:
        return []
    evaluations = workflow.state.get("vendor_evaluations", {})
    if not isinstance(evaluations, dict):
        return []
    return [
        {"vendor_id": str(vendor_id), **value}
        for vendor_id, value in sorted(evaluations.items())
        if isinstance(value, dict)
    ]


@router.get(
    "/procurement-requests/{request_id}/evaluations",
    response_model=EvaluationListResponse,
)
async def evaluations(
    request_id: UUID,
    session: Session,
    current_user: CurrentUser,
) -> EvaluationListResponse:
    await _request(session, request_id, current_user)
    workflow = await _workflow(session, request_id, current_user)
    return EvaluationListResponse(
        procurement_request_id=request_id,
        workflow_id=workflow.id if workflow else None,
        items=_evaluation_items(workflow),
    )


@router.get(
    "/procurement-requests/{request_id}/ranking",
    response_model=RankingResponse,
)
async def ranking(
    request_id: UUID,
    session: Session,
    current_user: CurrentUser,
) -> RankingResponse:
    await _request(session, request_id, current_user)
    workflow = await _workflow(session, request_id, current_user)
    items = workflow.state.get("ranking", []) if workflow else []
    return RankingResponse(
        procurement_request_id=request_id,
        workflow_id=workflow.id if workflow else None,
        items=items if isinstance(items, list) else [],
    )


@router.get(
    "/procurement-requests/{request_id}/recommendation",
    response_model=RecommendationResponse,
)
async def recommendation(
    request_id: UUID,
    session: Session,
    current_user: CurrentUser,
) -> RecommendationResponse:
    await _request(session, request_id, current_user)
    workflow = await _workflow(session, request_id, current_user)
    value = workflow.state.get("recommendation") if workflow else None
    return RecommendationResponse(
        procurement_request_id=request_id,
        workflow_id=workflow.id if workflow else None,
        recommendation=value if isinstance(value, dict) else None,
    )


@router.get("/audit-events", response_model=AuditEventListResponse)
async def audit_events(
    session: Session,
    current_user: CurrentUser,
    workflow_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditEventListResponse:
    filters: list[Any] = [AuditEvent.organization_id == current_user.organization_id]
    if workflow_id is not None:
        filters.append(AuditEvent.workflow_id == workflow_id)
    items = (
        await session.scalars(
            select(AuditEvent)
            .where(*filters)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    total = await session.scalar(select(func.count(AuditEvent.id)).where(*filters))
    return AuditEventListResponse(
        items=[AuditEventResponse.model_validate(item) for item in items],
        total=int(total or 0),
        limit=limit,
        offset=offset,
    )


@router.get("/reports/{request_id}", response_model=ProcurementReportResponse)
async def procurement_report(
    request_id: UUID,
    session: Session,
    current_user: CurrentUser,
) -> ProcurementReportResponse:
    procurement_request = await _request(session, request_id, current_user)
    requirements = (
        await session.scalars(
            select(Requirement)
            .where(Requirement.procurement_request_id == request_id)
            .order_by(Requirement.created_at, Requirement.id)
        )
    ).all()
    quotations = (
        await session.scalars(
            select(Quotation)
            .where(
                Quotation.procurement_request_id == request_id,
                Quotation.organization_id == current_user.organization_id,
            )
            .order_by(Quotation.created_at, Quotation.id)
        )
    ).all()
    workflow = await _workflow(session, request_id, current_user)
    ranking_items = workflow.state.get("ranking", []) if workflow else []
    recommendation_value = workflow.state.get("recommendation") if workflow else None
    integrity: bool | None = None
    if workflow is not None:
        integrity = await verify_audit_chain(
            session,
            organization_id=current_user.organization_id,
            workflow_id=workflow.id,
        )
    return ProcurementReportResponse(
        request=ProcurementRequestResponse.model_validate(procurement_request),
        requirements=[RequirementResponse.model_validate(item) for item in requirements],
        quotations=[QuotationResponse.model_validate(item) for item in quotations],
        workflow=WorkflowResponse.model_validate(workflow) if workflow else None,
        evaluations=_evaluation_items(workflow),
        ranking=ranking_items if isinstance(ranking_items, list) else [],
        recommendation=(
            recommendation_value if isinstance(recommendation_value, dict) else None
        ),
        audit_integrity_verified=integrity,
    )
