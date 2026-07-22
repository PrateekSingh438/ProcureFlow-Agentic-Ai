"""Quotation MCP server with idempotency, extraction evidence, and total checks."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import (
    READ_ROLES,
    WRITE_ROLES,
    Credential,
    ErrorCode,
    HealthInput,
    ToolResponse,
)
from .runtime import (
    DependencyUnavailable,
    DomainFailure,
    IdempotencyStore,
    ToolRuntime,
    response_dict,
)


class RegisterQuotationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: UUID
    procurement_request_id: UUID
    document_id: UUID
    idempotency_key: str = Field(min_length=8, max_length=128)


class QuotationIdInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quotation_id: UUID


class QuotationEvidenceInput(QuotationIdInput):
    field_name: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")


class CompareQuotationsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quotation_ids: list[UUID] = Field(min_length=2, max_length=20)

    @model_validator(mode="after")
    def ids_are_unique(self) -> CompareQuotationsInput:
        if len(set(self.quotation_ids)) != len(self.quotation_ids):
            raise ValueError("quotation_ids must be unique")
        return self


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1)
    text: str
    bounding_box: tuple[float, float, float, float]
    confidence: float = Field(ge=0, le=1)
    source: str


class ExtractedValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str | int | Decimal | None
    evidence: Evidence | None


class QuotationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    organization_id: str
    vendor_id: UUID
    procurement_request_id: UUID
    document_id: UUID
    fields: dict[str, ExtractedValue]
    ocr_required: bool = False


def _demo_fields(source: str = "text_layer") -> dict[str, ExtractedValue]:
    def field(value: str | int | Decimal, text: str) -> ExtractedValue:
        return ExtractedValue(
            value=value,
            evidence=Evidence(
                page=1,
                text=text,
                bounding_box=(0.1, 0.1, 0.8, 0.16),
                confidence=0.97 if source == "text_layer" else 0.88,
                source=source,
            ),
        )

    return {
        "quantity": field(10, "Quantity: 10"),
        "unit_price": field(Decimal("12500.00"), "Unit price: INR 12,500.00"),
        "subtotal": field(Decimal("125000.00"), "Subtotal: INR 125,000.00"),
        "tax": field(Decimal("22500.00"), "GST 18%: INR 22,500.00"),
        "total": field(Decimal("147500.00"), "Grand total: INR 147,500.00"),
        "currency": field("INR", "Currency: INR"),
        "delivery_days": field(14, "Delivery within 14 days"),
        "warranty_months": field(24, "Warranty: 24 months"),
    }


class QuotationStore:
    def __init__(self) -> None:
        self.quotations: dict[UUID, QuotationRecord] = {}
        self.document_index: dict[tuple[str, UUID], UUID] = {}
        self.ocr_available = True
        self.document_store_available = True
        self.lock = asyncio.Lock()


class QuotationService:
    def __init__(
        self,
        *,
        runtime: ToolRuntime | None = None,
        store: QuotationStore | None = None,
        idempotency: IdempotencyStore | None = None,
    ) -> None:
        self.runtime = runtime or ToolRuntime("quotation-mcp", timeout_seconds=5.0)
        self.store = store or QuotationStore()
        self.idempotency = idempotency or IdempotencyStore()

    def _quotation(self, quotation_id: UUID, organization_id: str) -> QuotationRecord:
        quotation = self.store.quotations.get(quotation_id)
        if quotation is None or quotation.organization_id != organization_id:
            raise DomainFailure(ErrorCode.RESOURCE_NOT_FOUND, "Quotation not found")
        return quotation

    async def register_quotation(
        self,
        payload: RegisterQuotationInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: RegisterQuotationInput, identity: Any
        ) -> dict[str, Any]:
            scope = (
                identity.organization_id,
                "register_quotation",
                request.idempotency_key,
            )
            fingerprint = self.idempotency.fingerprint(request)
            async with self.store.lock:
                prior = await self.idempotency.get(scope, fingerprint)
                if prior is not None:
                    return {**prior, "duplicate": True}
                document_key = (identity.organization_id, request.document_id)
                existing_id = self.store.document_index.get(document_key)
                if existing_id is not None:
                    raise DomainFailure(
                        ErrorCode.CONFLICT,
                        "This document is already registered as a quotation",
                        details={
                            "quotation_id": str(existing_id),
                            "document_id": str(request.document_id),
                        },
                    )
                quotation = QuotationRecord(
                    id=uuid4(),
                    organization_id=identity.organization_id,
                    vendor_id=request.vendor_id,
                    procurement_request_id=request.procurement_request_id,
                    document_id=request.document_id,
                    fields=_demo_fields(),
                )
                self.store.quotations[quotation.id] = quotation
                self.store.document_index[document_key] = quotation.id
                result = {
                    "quotation_id": str(quotation.id),
                    "document_id": str(quotation.document_id),
                    "status": "registered",
                    "duplicate": False,
                }
                await self.idempotency.save(scope, fingerprint, result)
                return result

        return await self.runtime.invoke(
            "register_quotation",
            RegisterQuotationInput,
            payload,
            credential,
            WRITE_ROLES,
            handler,
        )

    async def get_quotation(
        self,
        payload: QuotationIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: QuotationIdInput, identity: Any) -> dict[str, Any]:
            quotation = self._quotation(request.quotation_id, identity.organization_id)
            return quotation.model_dump(mode="json")

        return await self.runtime.invoke(
            "get_quotation", QuotationIdInput, payload, credential, READ_ROLES, handler
        )

    async def extract_quotation_fields(
        self,
        payload: QuotationIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: QuotationIdInput, identity: Any) -> dict[str, Any]:
            if not self.store.document_store_available:
                raise DependencyUnavailable("document_store")
            quotation = self._quotation(request.quotation_id, identity.organization_id)
            if quotation.ocr_required and not self.store.ocr_available:
                raise DependencyUnavailable(
                    "ocr",
                    details={
                        "partial_result": "document_registered",
                        "failed_step": "ocr",
                    },
                )
            if quotation.ocr_required:
                quotation.fields = _demo_fields("ocr")
            return {
                "quotation_id": str(quotation.id),
                "fields": {
                    name: value.model_dump(mode="json")
                    for name, value in quotation.fields.items()
                },
                "ocr_used": quotation.ocr_required,
            }

        return await self.runtime.invoke(
            "extract_quotation_fields",
            QuotationIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def get_quotation_evidence(
        self,
        payload: QuotationEvidenceInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: QuotationEvidenceInput, identity: Any
        ) -> dict[str, Any]:
            quotation = self._quotation(request.quotation_id, identity.organization_id)
            extracted = quotation.fields.get(request.field_name)
            if extracted is None or extracted.evidence is None:
                raise DomainFailure(
                    ErrorCode.RESOURCE_NOT_FOUND,
                    "Evidence for the requested field was not found",
                    details={"field_name": request.field_name},
                )
            return {
                "quotation_id": str(quotation.id),
                "field_name": request.field_name,
                "value": extracted.model_dump(mode="json")["value"],
                "evidence": extracted.evidence.model_dump(mode="json"),
            }

        return await self.runtime.invoke(
            "get_quotation_evidence",
            QuotationEvidenceInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def compare_quotations(
        self,
        payload: CompareQuotationsInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: CompareQuotationsInput, identity: Any
        ) -> dict[str, Any]:
            quotations = [
                self._quotation(item, identity.organization_id)
                for item in request.quotation_ids
            ]
            comparison = []
            for quotation in quotations:
                comparison.append(
                    {
                        "quotation_id": str(quotation.id),
                        "vendor_id": str(quotation.vendor_id),
                        "total": quotation.fields.get(
                            "total", ExtractedValue(value=None, evidence=None)
                        ).model_dump(mode="json")["value"],
                        "currency": quotation.fields.get(
                            "currency", ExtractedValue(value=None, evidence=None)
                        ).value,
                    }
                )
            return {"items": comparison, "count": len(comparison)}

        return await self.runtime.invoke(
            "compare_quotations",
            CompareQuotationsInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def validate_quotation_totals(
        self,
        payload: QuotationIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: QuotationIdInput, identity: Any) -> dict[str, Any]:
            quotation = self._quotation(request.quotation_id, identity.organization_id)

            def decimal_field(name: str) -> Decimal | None:
                field = quotation.fields.get(name)
                return (
                    Decimal(str(field.value))
                    if field and field.value is not None
                    else None
                )

            subtotal = decimal_field("subtotal")
            tax = decimal_field("tax")
            total = decimal_field("total")
            if total is None:
                raise DomainFailure(
                    ErrorCode.MALFORMED_DOCUMENT,
                    "Quotation total is missing",
                    details={"missing_fields": ["total"]},
                )
            expected = (subtotal or Decimal(0)) + (tax or Decimal(0))
            difference = total - expected
            return {
                "quotation_id": str(quotation.id),
                "valid": difference.copy_abs() <= Decimal("0.01"),
                "expected_total": str(expected),
                "reported_total": str(total),
                "difference": str(difference),
            }

        return await self.runtime.invoke(
            "validate_quotation_totals",
            QuotationIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def flag_missing_fields(
        self,
        payload: QuotationIdInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: QuotationIdInput, identity: Any) -> dict[str, Any]:
            quotation = self._quotation(request.quotation_id, identity.organization_id)
            required = {
                "quantity",
                "unit_price",
                "subtotal",
                "tax",
                "total",
                "currency",
            }
            missing = sorted(
                name
                for name in required
                if name not in quotation.fields or quotation.fields[name].value is None
            )
            return {
                "quotation_id": str(quotation.id),
                "complete": not missing,
                "missing_fields": missing,
            }

        return await self.runtime.invoke(
            "flag_missing_fields",
            QuotationIdInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )


def build_server(service: QuotationService | None = None) -> FastMCP:
    implementation = service or QuotationService()
    server = FastMCP(
        "ProcureFlow Quotation MCP", json_response=True, stateless_http=True
    )

    @server.tool()
    async def health(request: HealthInput) -> dict[str, Any]:
        """Report quotation, document-store, and OCR dependency health."""
        dependencies = (
            {
                "quotation_store": True,
                "document_store": implementation.store.document_store_available,
                "ocr": implementation.store.ocr_available,
            }
            if request.include_dependencies
            else {}
        )
        return response_dict(implementation.runtime.health(dependencies=dependencies))

    @server.tool()
    async def register_quotation(
        request: RegisterQuotationInput, credential: Credential
    ) -> dict[str, Any]:
        """Register a document exactly once for a vendor and request."""
        return response_dict(
            await implementation.register_quotation(request, credential)
        )

    @server.tool()
    async def get_quotation(
        request: QuotationIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Get a quotation and all currently extracted fields."""
        return response_dict(await implementation.get_quotation(request, credential))

    @server.tool()
    async def extract_quotation_fields(
        request: QuotationIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Extract typed fields, falling back to OCR when required."""
        return response_dict(
            await implementation.extract_quotation_fields(request, credential)
        )

    @server.tool()
    async def get_quotation_evidence(
        request: QuotationEvidenceInput, credential: Credential
    ) -> dict[str, Any]:
        """Return page, text, bounding box, source, and confidence for one field."""
        return response_dict(
            await implementation.get_quotation_evidence(request, credential)
        )

    @server.tool()
    async def compare_quotations(
        request: CompareQuotationsInput, credential: Credential
    ) -> dict[str, Any]:
        """Compare totals and currencies for two or more quotations."""
        return response_dict(
            await implementation.compare_quotations(request, credential)
        )

    @server.tool()
    async def validate_quotation_totals(
        request: QuotationIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Validate subtotal plus tax against the reported total."""
        return response_dict(
            await implementation.validate_quotation_totals(request, credential)
        )

    @server.tool()
    async def flag_missing_fields(
        request: QuotationIdInput, credential: Credential
    ) -> dict[str, Any]:
        """Report missing required commercial fields."""
        return response_dict(
            await implementation.flag_missing_fields(request, credential)
        )

    return server


quotation_service = QuotationService()
mcp = build_server(quotation_service)


if __name__ == "__main__":
    mcp.run(transport="stdio")
