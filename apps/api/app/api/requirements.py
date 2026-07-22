"""Organization-scoped requirement extraction and manual-edit endpoints."""

from __future__ import annotations

from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.dependencies import get_session
from app.models.user import User
from app.schemas.requirements import (
    RequirementCreate,
    RequirementExtractionRequest,
    RequirementExtractionResponse,
    RequirementListResponse,
    RequirementResponse,
    RequirementUpdate,
)
from app.security.dependencies import get_current_user
from app.services.requirements import (
    DuplicateRequirementError,
    ProcurementRequestNotFoundError,
    RequirementEditForbiddenError,
    RequirementNotFoundError,
    RequirementService,
)

router = APIRouter(
    prefix="/api/v1/procurement-requests/{request_id}/requirements",
    tags=["requirements"],
)


def get_requirement_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RequirementService:
    return RequirementService(session)


CurrentUser = Annotated[User, Depends(get_current_user)]
RequirementServiceDependency = Annotated[
    RequirementService,
    Depends(get_requirement_service),
]


def _raise_service_error(error: Exception) -> NoReturn:
    if isinstance(error, (ProcurementRequestNotFoundError, RequirementNotFoundError)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Procurement request or requirement not found",
        ) from None
    if isinstance(error, RequirementEditForbiddenError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to edit these requirements",
        ) from None
    if isinstance(error, DuplicateRequirementError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An equivalent requirement already exists",
        ) from None
    if isinstance(error, ValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The edited fields are incompatible with the complete requirement",
        ) from None
    raise error


@router.get("", response_model=RequirementListResponse)
async def list_requirements(
    request_id: UUID,
    current_user: CurrentUser,
    service: RequirementServiceDependency,
) -> RequirementListResponse:
    try:
        requirements = await service.list(request_id, current_user)
    except ProcurementRequestNotFoundError as exc:
        _raise_service_error(exc)
    return RequirementListResponse(
        items=[RequirementResponse.model_validate(item) for item in requirements],
        total=len(requirements),
    )


@router.post("", response_model=RequirementResponse, status_code=status.HTTP_201_CREATED)
async def create_requirement(
    request_id: UUID,
    payload: RequirementCreate,
    current_user: CurrentUser,
    service: RequirementServiceDependency,
) -> RequirementResponse:
    try:
        requirement = await service.create(request_id, payload, current_user)
    except (
        ProcurementRequestNotFoundError,
        RequirementEditForbiddenError,
        DuplicateRequirementError,
    ) as exc:
        _raise_service_error(exc)
    return RequirementResponse.model_validate(requirement)


@router.post("/extract", response_model=RequirementExtractionResponse)
async def extract_requirements(
    request_id: UUID,
    payload: RequirementExtractionRequest,
    current_user: CurrentUser,
    service: RequirementServiceDependency,
) -> RequirementExtractionResponse:
    try:
        requirements, validation, warnings = await service.extract(
            request_id,
            payload,
            current_user,
        )
    except (ProcurementRequestNotFoundError, RequirementEditForbiddenError) as exc:
        _raise_service_error(exc)
    return RequirementExtractionResponse(
        items=[RequirementResponse.model_validate(item) for item in requirements],
        validation=validation,
        extraction_warnings=warnings,
    )


@router.get("/{requirement_id}", response_model=RequirementResponse)
async def get_requirement(
    request_id: UUID,
    requirement_id: UUID,
    current_user: CurrentUser,
    service: RequirementServiceDependency,
) -> RequirementResponse:
    try:
        requirement = await service.get(request_id, requirement_id, current_user)
    except (ProcurementRequestNotFoundError, RequirementNotFoundError) as exc:
        _raise_service_error(exc)
    return RequirementResponse.model_validate(requirement)


@router.patch("/{requirement_id}", response_model=RequirementResponse)
async def update_requirement(
    request_id: UUID,
    requirement_id: UUID,
    payload: RequirementUpdate,
    current_user: CurrentUser,
    service: RequirementServiceDependency,
) -> RequirementResponse:
    try:
        requirement = await service.update(
            request_id,
            requirement_id,
            payload,
            current_user,
        )
    except (
        ProcurementRequestNotFoundError,
        RequirementNotFoundError,
        RequirementEditForbiddenError,
        DuplicateRequirementError,
        ValidationError,
    ) as exc:
        _raise_service_error(exc)
    return RequirementResponse.model_validate(requirement)


@router.delete("/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_requirement(
    request_id: UUID,
    requirement_id: UUID,
    current_user: CurrentUser,
    service: RequirementServiceDependency,
) -> Response:
    try:
        await service.delete(request_id, requirement_id, current_user)
    except (
        ProcurementRequestNotFoundError,
        RequirementNotFoundError,
        RequirementEditForbiddenError,
    ) as exc:
        _raise_service_error(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
