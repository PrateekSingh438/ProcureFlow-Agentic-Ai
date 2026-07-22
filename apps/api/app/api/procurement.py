"""Authenticated procurement-request CRUD routes."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.dependencies import get_session
from app.models import User
from app.repositories.procurement import ProcurementRequestRepository
from app.schemas.procurement import (
    ProcurementRequestCreate,
    ProcurementRequestListResponse,
    ProcurementRequestResponse,
    ProcurementRequestUpdate,
)
from app.security.dependencies import get_current_user
from app.services.procurement import (
    ProcurementRequestDeadlineError,
    ProcurementRequestEditForbiddenError,
    ProcurementRequestNotFoundError,
    ProcurementRequestService,
)

router = APIRouter(prefix="/api/v1/procurement-requests", tags=["procurement requests"])


def get_procurement_request_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProcurementRequestService:
    return ProcurementRequestService(ProcurementRequestRepository(session))


CurrentUser = Annotated[User, Depends(get_current_user)]
ProcurementService = Annotated[
    ProcurementRequestService,
    Depends(get_procurement_request_service),
]


@router.post("", response_model=ProcurementRequestResponse, status_code=status.HTTP_201_CREATED)
async def create_procurement_request(
    payload: ProcurementRequestCreate,
    current_user: CurrentUser,
    service: ProcurementService,
) -> ProcurementRequestResponse:
    procurement_request = await service.create(payload, current_user)
    return ProcurementRequestResponse.model_validate(procurement_request)


@router.get("", response_model=ProcurementRequestListResponse)
async def list_procurement_requests(
    current_user: CurrentUser,
    service: ProcurementService,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProcurementRequestListResponse:
    page = await service.list(current_user, limit=limit, offset=offset)
    return ProcurementRequestListResponse(
        items=[ProcurementRequestResponse.model_validate(item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/{request_id}", response_model=ProcurementRequestResponse)
async def get_procurement_request(
    request_id: UUID,
    current_user: CurrentUser,
    service: ProcurementService,
) -> ProcurementRequestResponse:
    try:
        procurement_request = await service.get(request_id, current_user)
    except ProcurementRequestNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Procurement request not found",
        ) from None
    return ProcurementRequestResponse.model_validate(procurement_request)


@router.patch("/{request_id}", response_model=ProcurementRequestResponse)
async def update_procurement_request(
    request_id: UUID,
    payload: ProcurementRequestUpdate,
    current_user: CurrentUser,
    service: ProcurementService,
) -> ProcurementRequestResponse:
    try:
        procurement_request = await service.update(request_id, payload, current_user)
    except ProcurementRequestNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Procurement request not found",
        ) from None
    except ProcurementRequestEditForbiddenError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to edit this procurement request",
        ) from None
    except ProcurementRequestDeadlineError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None
    return ProcurementRequestResponse.model_validate(procurement_request)
