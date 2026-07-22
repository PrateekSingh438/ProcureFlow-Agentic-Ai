"""Vendor records MCP server with organization isolation and audit logging."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field

from .contracts import (
    READ_ROLES,
    WRITE_ROLES,
    Credential,
    ErrorCode,
    HealthInput,
    PaginationInput,
    ToolResponse,
)
from .runtime import DomainFailure, ToolRuntime, response_dict

DEMO_VENDOR_ID = UUID("10000000-0000-4000-8000-000000000001")
DEMO_REQUEST_ID = UUID("20000000-0000-4000-8000-000000000001")


class VendorStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    BLOCKED = "blocked"


class SearchVendorsInput(PaginationInput):
    category: str | None = Field(default=None, min_length=1, max_length=100)
    location: str | None = Field(default=None, min_length=1, max_length=100)
    status: VendorStatus | None = None


class VendorIdInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: UUID


class VendorEligibilityInput(VendorIdInput):
    procurement_request_id: UUID


class UpdateVendorStatusInput(VendorIdInput):
    status: VendorStatus
    reason: str = Field(min_length=3, max_length=500)


class VendorRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    organization_id: str
    name: str
    category: str
    location: str
    status: VendorStatus
    performance_score: float = Field(ge=0, le=100)
    on_time_delivery_rate: float = Field(ge=0, le=1)
    completed_orders: int = Field(ge=0)


class VendorStore:
    def __init__(self) -> None:
        self.vendors: dict[UUID, VendorRecord] = {
            DEMO_VENDOR_ID: VendorRecord(
                id=DEMO_VENDOR_ID,
                organization_id="org-demo",
                name="Northstar Office Systems",
                category="office-equipment",
                location="Bengaluru",
                status=VendorStatus.ACTIVE,
                performance_score=92.5,
                on_time_delivery_rate=0.96,
                completed_orders=18,
            )
        }
        self.orders: dict[UUID, list[dict[str, Any]]] = {
            DEMO_VENDOR_ID: [
                {
                    "order_id": "PO-DEMO-001",
                    "total": "145000.00",
                    "currency": "INR",
                    "status": "completed",
                }
            ]
        }
        self.history: dict[UUID, list[dict[str, Any]]] = {DEMO_VENDOR_ID: []}
        self.request_categories = {DEMO_REQUEST_ID: ("org-demo", "office-equipment")}


class VendorService:
    def __init__(
        self, *, runtime: ToolRuntime | None = None, store: VendorStore | None = None
    ) -> None:
        self.runtime = runtime or ToolRuntime("vendor-mcp")
        self.store = store or VendorStore()

    def _vendor(self, vendor_id: UUID, organization_id: str) -> VendorRecord:
        vendor = self.store.vendors.get(vendor_id)
        if vendor is None or vendor.organization_id != organization_id:
            raise DomainFailure(ErrorCode.RESOURCE_NOT_FOUND, "Vendor not found")
        return vendor

    async def search_vendors(
        self,
        payload: SearchVendorsInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: SearchVendorsInput, identity: Any) -> dict[str, Any]:
            category = request.category.casefold() if request.category else None
            location = request.location.casefold() if request.location else None
            matches = [
                vendor
                for vendor in self.store.vendors.values()
                if vendor.organization_id == identity.organization_id
                and (category is None or vendor.category.casefold() == category)
                and (location is None or location in vendor.location.casefold())
                and (request.status is None or vendor.status == request.status)
            ]
            page = matches[request.offset : request.offset + request.limit]
            return {
                "items": [item.model_dump(mode="json") for item in page],
                "total": len(matches),
                "limit": request.limit,
                "offset": request.offset,
            }

        return await self.runtime.invoke(
            "search_vendors",
            SearchVendorsInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def get_vendor_profile(
        self,
        payload: VendorIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: VendorIdInput, identity: Any) -> dict[str, Any]:
            return self._vendor(request.vendor_id, identity.organization_id).model_dump(
                mode="json"
            )

        return await self.runtime.invoke(
            "get_vendor_profile",
            VendorIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def get_vendor_history(
        self,
        payload: VendorIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: VendorIdInput, identity: Any) -> dict[str, Any]:
            self._vendor(request.vendor_id, identity.organization_id)
            return {"items": self.store.history.get(request.vendor_id, [])}

        return await self.runtime.invoke(
            "get_vendor_history",
            VendorIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def get_previous_orders(
        self,
        payload: VendorIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: VendorIdInput, identity: Any) -> dict[str, Any]:
            self._vendor(request.vendor_id, identity.organization_id)
            return {"items": self.store.orders.get(request.vendor_id, [])}

        return await self.runtime.invoke(
            "get_previous_orders",
            VendorIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def get_vendor_performance(
        self,
        payload: VendorIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: VendorIdInput, identity: Any) -> dict[str, Any]:
            vendor = self._vendor(request.vendor_id, identity.organization_id)
            return {
                "vendor_id": str(vendor.id),
                "performance_score": vendor.performance_score,
                "on_time_delivery_rate": vendor.on_time_delivery_rate,
                "completed_orders": vendor.completed_orders,
            }

        return await self.runtime.invoke(
            "get_vendor_performance",
            VendorIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def check_vendor_eligibility(
        self,
        payload: VendorEligibilityInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: VendorEligibilityInput, identity: Any
        ) -> dict[str, Any]:
            vendor = self._vendor(request.vendor_id, identity.organization_id)
            request_context = self.store.request_categories.get(
                request.procurement_request_id
            )
            if (
                request_context is None
                or request_context[0] != identity.organization_id
            ):
                raise DomainFailure(
                    ErrorCode.RESOURCE_NOT_FOUND, "Procurement request not found"
                )
            reasons: list[str] = []
            if vendor.status != VendorStatus.ACTIVE:
                reasons.append(f"vendor status is {vendor.status.value}")
            if vendor.category != request_context[1]:
                reasons.append("vendor category does not match the request")
            return {
                "vendor_id": str(vendor.id),
                "procurement_request_id": str(request.procurement_request_id),
                "eligible": not reasons,
                "reasons": reasons,
            }

        return await self.runtime.invoke(
            "check_vendor_eligibility",
            VendorEligibilityInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def update_vendor_status(
        self,
        payload: UpdateVendorStatusInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: UpdateVendorStatusInput, identity: Any
        ) -> dict[str, Any]:
            vendor = self._vendor(request.vendor_id, identity.organization_id)
            previous = vendor.status
            vendor.status = request.status
            self.store.history.setdefault(vendor.id, []).append(
                {
                    "action": "status_changed",
                    "previous": previous.value,
                    "current": request.status.value,
                    "reason": request.reason,
                    "actor_id": identity.user_id,
                    "occurred_at": datetime.now(UTC).isoformat(),
                }
            )
            return {
                "vendor_id": str(vendor.id),
                "previous_status": previous.value,
                "status": vendor.status.value,
            }

        return await self.runtime.invoke(
            "update_vendor_status",
            UpdateVendorStatusInput,
            payload,
            credential,
            WRITE_ROLES,
            handler,
        )


def build_server(service: VendorService | None = None) -> FastMCP:
    implementation = service or VendorService()
    server = FastMCP("ProcureFlow Vendor MCP", json_response=True, stateless_http=True)

    @server.tool()
    async def health(request: HealthInput) -> dict[str, Any]:
        """Report service and demo-store availability."""
        dependencies = {"vendor_store": True} if request.include_dependencies else {}
        return response_dict(implementation.runtime.health(dependencies=dependencies))

    @server.tool()
    async def search_vendors(
        request: SearchVendorsInput, credential: Credential
    ) -> dict[str, Any]:
        """Search organization vendors with validated filters and pagination."""
        return response_dict(await implementation.search_vendors(request, credential))

    @server.tool()
    async def get_vendor_profile(
        request: VendorIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Get one organization-scoped vendor profile."""
        return response_dict(
            await implementation.get_vendor_profile(request, credential)
        )

    @server.tool()
    async def get_vendor_history(
        request: VendorIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Get immutable vendor audit history."""
        return response_dict(
            await implementation.get_vendor_history(request, credential)
        )

    @server.tool()
    async def get_previous_orders(
        request: VendorIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Get previous purchase orders for a vendor."""
        return response_dict(
            await implementation.get_previous_orders(request, credential)
        )

    @server.tool()
    async def get_vendor_performance(
        request: VendorIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Get aggregate vendor performance metrics."""
        return response_dict(
            await implementation.get_vendor_performance(request, credential)
        )

    @server.tool()
    async def check_vendor_eligibility(
        request: VendorEligibilityInput, credential: Credential
    ) -> dict[str, Any]:
        """Check status and category eligibility for a procurement request."""
        return response_dict(
            await implementation.check_vendor_eligibility(request, credential)
        )

    @server.tool()
    async def update_vendor_status(
        request: UpdateVendorStatusInput, credential: Credential
    ) -> dict[str, Any]:
        """Update vendor status and append an audit event."""
        return response_dict(
            await implementation.update_vendor_status(request, credential)
        )

    return server


vendor_service = VendorService()
mcp = build_server(vendor_service)


if __name__ == "__main__":
    mcp.run(transport="stdio")
