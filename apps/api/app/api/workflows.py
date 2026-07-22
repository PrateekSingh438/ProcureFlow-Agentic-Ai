"""Authenticated APIs for workflow lifecycle, audit SSE, and clarifications."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from time import monotonic
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.dependencies import get_session
from app.models import User, UserRole
from app.schemas.workflow import (
    AuditEventResponse,
    AuditTrailResponse,
    ClarificationDecisionRequest,
    ClarificationResponse,
    ClarificationVendorReply,
    WorkflowListResponse,
    WorkflowResponse,
    WorkflowStartRequest,
)
from app.security.dependencies import get_current_user
from app.services.workflows import (
    ProcurementWorkflowService,
    WorkflowConflictError,
    WorkflowError,
    WorkflowNotFoundError,
    WorkflowPermissionError,
    verify_audit_chain,
)

router = APIRouter(prefix="/api/v1", tags=["workflows"])

SessionDependency = Annotated[AsyncSession, Depends(get_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]
SettingsDependency = Annotated[Settings, Depends(get_settings)]


def _raise_workflow_http_error(error: WorkflowError) -> NoReturn:
    if isinstance(error, WorkflowNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if isinstance(error, WorkflowPermissionError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    if isinstance(error, WorkflowConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
    ) from error


@router.post(
    "/procurement-requests/{request_id}/workflows",
    response_model=WorkflowResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_workflow(
    request_id: uuid.UUID,
    payload: WorkflowStartRequest,
    session: SessionDependency,
    current_user: CurrentUserDependency,
    response: Response,
) -> WorkflowResponse:
    service = ProcurementWorkflowService(session)
    try:
        workflow, created = await service.start(
            request_id=request_id,
            actor=current_user,
            payload=payload,
        )
        if created:
            workflow = await service.advance(
                workflow.id,
                current_user.organization_id,
                concurrency_limit=payload.concurrency_limit,
            )
        else:
            response.status_code = status.HTTP_200_OK
        return WorkflowResponse.model_validate(workflow)
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)

@router.get(
    "/procurement-requests/{request_id}/workflows",
    response_model=WorkflowListResponse,
)
async def list_workflows(
    request_id: uuid.UUID,
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> WorkflowListResponse:
    items = await ProcurementWorkflowService(session).list_for_request(
        request_id, current_user.organization_id
    )
    return WorkflowListResponse(items=[WorkflowResponse.model_validate(item) for item in items])


@router.get("/workflows/{workflow_id}", response_model=WorkflowResponse)
async def get_workflow(
    workflow_id: uuid.UUID,
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> WorkflowResponse:
    try:
        workflow = await ProcurementWorkflowService(session).get(
            workflow_id, current_user.organization_id
        )
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)
    return WorkflowResponse.model_validate(workflow)


@router.post("/workflows/{workflow_id}/resume", response_model=WorkflowResponse)
async def resume_workflow(
    workflow_id: uuid.UUID,
    session: SessionDependency,
    current_user: CurrentUserDependency,
    concurrency_limit: Annotated[int, Query(ge=1, le=10)] = 4,
) -> WorkflowResponse:
    try:
        workflow = await ProcurementWorkflowService(session).resume(
            workflow_id,
            current_user,
            concurrency_limit=concurrency_limit,
        )
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)
    return WorkflowResponse.model_validate(workflow)


@router.post("/workflows/{workflow_id}/cancel", response_model=WorkflowResponse)
async def cancel_workflow(
    workflow_id: uuid.UUID,
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> WorkflowResponse:
    service = ProcurementWorkflowService(session)
    try:
        workflow = await service.get(workflow_id, current_user.organization_id)
        privileged = current_user.role in {UserRole.manager, UserRole.director, UserRole.admin}
        if workflow.started_by != current_user.id and not privileged:
            raise WorkflowPermissionError("Only the initiator or a manager can cancel")
        workflow = await service.cancel(
            workflow_id,
            current_user.organization_id,
            user_id=current_user.id,
        )
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)
    return WorkflowResponse.model_validate(workflow)


@router.get("/workflows/{workflow_id}/audit", response_model=AuditTrailResponse)
async def workflow_audit(
    workflow_id: uuid.UUID,
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> AuditTrailResponse:
    service = ProcurementWorkflowService(session)
    try:
        events = await service.audit_events(workflow_id, current_user.organization_id)
        verified = await verify_audit_chain(
            session,
            organization_id=current_user.organization_id,
            workflow_id=workflow_id,
        )
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)
    return AuditTrailResponse(
        events=[AuditEventResponse.model_validate(event) for event in events],
        integrity_verified=verified,
    )


@router.get("/workflows/{workflow_id}/events")
async def workflow_events(
    workflow_id: uuid.UUID,
    session: SessionDependency,
    current_user: CurrentUserDependency,
    follow: bool = False,
    follow_seconds: Annotated[int, Query(ge=1, le=300)] = 30,
) -> StreamingResponse:
    service = ProcurementWorkflowService(session)
    try:
        await service.get(workflow_id, current_user.organization_id)
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)

    async def stream() -> AsyncIterator[str]:
        last_id: uuid.UUID | None = None
        deadline = monotonic() + follow_seconds
        while True:
            events = await service.audit_events(
                workflow_id,
                current_user.organization_id,
                after_id=last_id,
            )
            for event in events:
                last_id = event.id
                body = AuditEventResponse.model_validate(event).model_dump_json()
                yield f"id: {event.id}\nevent: workflow\ndata: {body}\n\n"
            if not follow or monotonic() >= deadline:
                break
            if not events:
                yield ": keepalive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/clarifications/{clarification_id}/decision",
    response_model=ClarificationResponse,
)
async def decide_clarification(
    clarification_id: uuid.UUID,
    payload: ClarificationDecisionRequest,
    session: SessionDependency,
    current_user: CurrentUserDependency,
) -> ClarificationResponse:
    try:
        clarification = await ProcurementWorkflowService(session).decide_clarification(
            clarification_id,
            current_user,
            approved=payload.approved,
            reason=payload.reason,
        )
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)
    return ClarificationResponse.model_validate(clarification)


@router.get("/vendors/{vendor_id}/mock-inbox", response_model=list[ClarificationResponse])
async def vendor_mock_inbox(
    vendor_id: uuid.UUID,
    session: SessionDependency,
    current_user: CurrentUserDependency,
    settings: SettingsDependency,
) -> list[ClarificationResponse]:
    try:
        items = await ProcurementWorkflowService(session).mock_inbox(
            vendor_id,
            current_user,
            demo_channel_enabled=settings.enable_demo_vendor_channel,
        )
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)
    return [ClarificationResponse.model_validate(item) for item in items]


@router.post(
    "/clarifications/{clarification_id}/responses",
    response_model=WorkflowResponse,
)
async def receive_mock_vendor_response(
    clarification_id: uuid.UUID,
    payload: ClarificationVendorReply,
    session: SessionDependency,
    current_user: CurrentUserDependency,
    settings: SettingsDependency,
) -> WorkflowResponse:
    try:
        workflow = await ProcurementWorkflowService(session).receive_mock_clarification_response(
            clarification_id,
            current_user,
            response=payload.response,
            value=payload.value,
            demo_channel_enabled=settings.enable_demo_vendor_channel,
        )
    except WorkflowError as exc:
        _raise_workflow_http_error(exc)
    return WorkflowResponse.model_validate(workflow)
