"""Public workflow-engine facade.

The import of the SQL service is intentionally lazy: workflow node modules can
be imported independently while the facade still offers one stable integration
point to API workers and background runners.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.workflows import ProcurementWorkflowService


class ProcurementWorkflowEngine:
    """Delegate graph lifecycle calls to the durable SQL-backed implementation."""

    def __init__(self, session: AsyncSession) -> None:
        from app.services.workflows import ProcurementWorkflowService

        self._service: ProcurementWorkflowService = ProcurementWorkflowService(session)

    @property
    def service(self) -> ProcurementWorkflowService:
        return self._service

    async def start_and_run(self, **kwargs: Any) -> Any:
        return await self._service.start_and_run(**kwargs)

    async def resume(self, *args: Any, **kwargs: Any) -> Any:
        return await self._service.resume(*args, **kwargs)
