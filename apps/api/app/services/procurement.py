"""Business rules for procurement-request CRUD."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.models import ProcurementRequest, User
from app.repositories.procurement import ProcurementRequestRepository
from app.schemas.procurement import ProcurementRequestCreate, ProcurementRequestUpdate


class ProcurementRequestNotFoundError(LookupError):
    """Raised for both absent and cross-organization request identifiers."""


class ProcurementRequestEditForbiddenError(PermissionError):
    """Raised when a user cannot modify an organization-visible request."""


class ProcurementRequestDeadlineError(ValueError):
    """Raised when a partial update would leave deadlines inconsistent."""


@dataclass(frozen=True, slots=True)
class ProcurementRequestPage:
    items: list[ProcurementRequest]
    total: int
    limit: int
    offset: int


class ProcurementRequestService:
    """Apply tenancy and ownership policy around procurement persistence."""

    _elevated_edit_roles = frozenset({"manager", "director", "admin"})

    def __init__(self, repository: ProcurementRequestRepository) -> None:
        self._repository = repository

    async def create(
        self,
        payload: ProcurementRequestCreate,
        current_user: User,
    ) -> ProcurementRequest:
        procurement_request = ProcurementRequest(
            **payload.model_dump(),
            organization_id=current_user.organization_id,
            created_by=current_user.id,
        )
        return await self._repository.create(procurement_request)

    async def list(
        self,
        current_user: User,
        *,
        limit: int,
        offset: int,
    ) -> ProcurementRequestPage:
        requests = await self._repository.list_for_organization(
            current_user.organization_id,
            limit=limit,
            offset=offset,
        )
        total = await self._repository.count_for_organization(current_user.organization_id)
        return ProcurementRequestPage(
            items=list(requests),
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get(self, request_id: UUID, current_user: User) -> ProcurementRequest:
        procurement_request = await self._repository.get_for_organization(
            request_id,
            current_user.organization_id,
        )
        if procurement_request is None:
            raise ProcurementRequestNotFoundError
        return procurement_request

    async def update(
        self,
        request_id: UUID,
        payload: ProcurementRequestUpdate,
        current_user: User,
    ) -> ProcurementRequest:
        procurement_request = await self.get(request_id, current_user)
        if not self._may_edit(procurement_request, current_user):
            raise ProcurementRequestEditForbiddenError

        updates = payload.model_dump(exclude_unset=True)
        submission_deadline = updates.get(
            "submission_deadline", procurement_request.submission_deadline
        )
        evaluation_deadline = updates.get(
            "evaluation_deadline", procurement_request.evaluation_deadline
        )
        self._validate_merged_deadlines(submission_deadline, evaluation_deadline)

        for field_name, value in updates.items():
            setattr(procurement_request, field_name, value)
        return await self._repository.save(procurement_request)

    @classmethod
    def _may_edit(cls, procurement_request: ProcurementRequest, current_user: User) -> bool:
        if procurement_request.created_by == current_user.id:
            return True
        role: Any = current_user.role
        role_value = getattr(role, "value", role)
        return str(role_value).lower() in cls._elevated_edit_roles

    @staticmethod
    def _validate_merged_deadlines(submission_deadline: Any, evaluation_deadline: Any) -> None:
        if evaluation_deadline is not None and submission_deadline is None:
            raise ProcurementRequestDeadlineError(
                "submission_deadline is required when evaluation_deadline is set"
            )
        if (
            submission_deadline is not None
            and evaluation_deadline is not None
            and evaluation_deadline < submission_deadline
        ):
            raise ProcurementRequestDeadlineError(
                "evaluation_deadline must not be before submission_deadline"
            )
