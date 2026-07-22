"""Organization-scoped persistence for procurement requests."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from app.models import ProcurementRequest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class ProcurementRequestRepository:
    """Keep organization isolation in every procurement-request read query."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, procurement_request: ProcurementRequest) -> ProcurementRequest:
        self._session.add(procurement_request)
        await self._session.commit()
        await self._session.refresh(procurement_request)
        return procurement_request

    async def list_for_organization(
        self,
        organization_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> Sequence[ProcurementRequest]:
        statement = (
            select(ProcurementRequest)
            .where(ProcurementRequest.organization_id == organization_id)
            .order_by(ProcurementRequest.created_at.desc(), ProcurementRequest.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(statement)
        return result.scalars().all()

    async def count_for_organization(self, organization_id: UUID) -> int:
        statement = select(func.count(ProcurementRequest.id)).where(
            ProcurementRequest.organization_id == organization_id
        )
        result = await self._session.execute(statement)
        return int(result.scalar_one())

    async def get_for_organization(
        self,
        request_id: UUID,
        organization_id: UUID,
    ) -> ProcurementRequest | None:
        statement = select(ProcurementRequest).where(
            ProcurementRequest.id == request_id,
            ProcurementRequest.organization_id == organization_id,
        )
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def save(self, procurement_request: ProcurementRequest) -> ProcurementRequest:
        await self._session.commit()
        await self._session.refresh(procurement_request)
        return procurement_request
