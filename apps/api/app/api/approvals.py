"""Human approval and post-approval purchase-order draft APIs."""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.dependencies import get_session
from app.models import User
from app.schemas.workflow import (
    ApprovalCreatedResponse,
    ApprovalCreateRequest,
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalResponse,
    PurchaseOrderDraftResponse,
)
from app.security.dependencies import get_current_user
from app.services.approvals import (
    ApprovalConflictError,
    ApprovalError,
    ApprovalNotFoundError,
    ApprovalPermissionError,
    ApprovalService,
    CreatedApproval,
)

router = APIRouter(prefix="/api/v1", tags=["approvals"])

SessionDependency = Annotated[AsyncSession, Depends(get_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]


def _raise_approval_http_error(error: ApprovalError) -> NoReturn:
    if isinstance(error, ApprovalNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if isinstance(error, ApprovalPermissionError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    if isinstance(error, ApprovalConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
    ) from error


def _created_response(created: CreatedApproval) -> ApprovalCreatedResponse:
    return ApprovalCreatedResponse(
        id=created.approval.id,
        status=created.approval.status,
        expires_at=created.approval.expires_at,
        approval_token=created.token,
        payload_hash=created.approval.payload_hash,
    )


@router.post(
    "/workflows/{workflow_id}/approvals",
    response_model=ApprovalCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_approval(
    workflow_id: uuid.UUID,
    payload: ApprovalCreateRequest,
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> ApprovalCreatedResponse:
    try:
        created = await ApprovalService(session).create(
            workflow_id=workflow_id,
            actor=current_user,
            payload=payload,
        )
    except ApprovalError as exc:
        _raise_approval_http_error(exc)
    return _created_response(created)


@router.get("/approvals/pending", response_model=list[ApprovalResponse])
async def pending_approvals(
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> list[ApprovalResponse]:
    items = await ApprovalService(session).list_pending(current_user.organization_id)
    return [ApprovalResponse.model_validate(item) for item in items]


@router.get("/approvals/{approval_id}", response_model=ApprovalResponse)
async def get_approval(
    approval_id: uuid.UUID,
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> ApprovalResponse:
    try:
        approval = await ApprovalService(session).get(
            approval_id, current_user.organization_id
        )
    except ApprovalError as exc:
        _raise_approval_http_error(exc)
    return ApprovalResponse.model_validate(approval)


@router.post("/approvals/{approval_id}/decision", response_model=ApprovalDecisionResponse)
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> ApprovalDecisionResponse:
    try:
        decision = await ApprovalService(session).decide(
            approval_id=approval_id,
            actor=current_user,
            payload=payload,
        )
    except ApprovalError as exc:
        _raise_approval_http_error(exc)
    return ApprovalDecisionResponse(
        approval=ApprovalResponse.model_validate(decision.approval),
        replacement_approval=(
            _created_response(decision.replacement) if decision.replacement else None
        ),
        purchase_order_id=(decision.purchase_order.id if decision.purchase_order else None),
    )


@router.get("/purchase-orders", response_model=list[PurchaseOrderDraftResponse])
async def list_purchase_orders(
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> list[PurchaseOrderDraftResponse]:
    items = await ApprovalService(session).purchase_orders(current_user.organization_id)
    return [PurchaseOrderDraftResponse.model_validate(item) for item in items]
