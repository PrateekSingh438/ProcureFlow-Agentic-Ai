"""API schemas for quotation registration and evidence-first extraction."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.extracted_field import ExtractionMethod, VerificationState
from app.models.quotation import QuotationExtractionStatus
from app.schemas.documents import DocumentResponse
from app.services.quotation_extraction import (
    ArithmeticValidation,
    ExtractedClaim,
    QuotationExtractionResult,
)


class ExtractedFieldResponse(BaseModel):
    """A claim that always includes evidence or an explicit missing state."""

    model_config = ConfigDict(extra="forbid")

    field_name: str
    normalized_value: Any | None
    raw_value: str | None
    unit: str | None
    source_document_id: UUID
    source_page: int | None
    source_excerpt: str | None
    confidence: float = Field(ge=0, le=1)
    verification_state: VerificationState
    extraction_method: ExtractionMethod

    @classmethod
    def from_claim(cls, claim: ExtractedClaim) -> ExtractedFieldResponse:
        return cls(
            field_name=claim.field_name,
            normalized_value=claim.normalized_value,
            raw_value=claim.raw_value,
            unit=claim.unit,
            source_document_id=claim.source_document_id,
            source_page=claim.source_page,
            source_excerpt=claim.source_excerpt,
            confidence=claim.confidence,
            verification_state=claim.verification_state,
            extraction_method=claim.extraction_method,
        )


class ArithmeticValidationResponse(BaseModel):
    """Deterministic reconstruction of the quotation total."""

    model_config = ConfigDict(extra="forbid")

    valid: bool | None
    expected_total: Decimal | None
    stated_total: Decimal | None
    difference: Decimal | None
    explanation: str

    @classmethod
    def from_result(cls, result: ArithmeticValidation) -> ArithmeticValidationResponse:
        return cls(
            valid=result.valid,
            expected_total=result.expected_total,
            stated_total=result.stated_total,
            difference=result.difference,
            explanation=result.explanation,
        )


class QuotationResponse(BaseModel):
    """Normalized quotation summary."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    organization_id: UUID
    procurement_request_id: UUID
    vendor_id: UUID | None
    document_id: UUID
    quotation_number: str | None
    issue_date: date | None
    expiry_date: date | None
    currency: str | None
    subtotal: Decimal | None
    tax: Decimal | None
    shipping: Decimal | None
    discount: Decimal | None
    total: Decimal | None
    delivery_days: int | None
    payment_terms: str | None
    warranty_months: int | None
    extraction_status: QuotationExtractionStatus
    extraction_confidence: float = Field(ge=0, le=1)
    created_at: datetime
    updated_at: datetime


class QuotationExtractionResponse(BaseModel):
    """Complete extraction and review information returned after processing."""

    model_config = ConfigDict(extra="forbid")

    fields: list[ExtractedFieldResponse]
    arithmetic: ArithmeticValidationResponse
    confidence: float = Field(ge=0, le=1)
    status: QuotationExtractionStatus
    issues: list[str]

    @classmethod
    def from_result(cls, result: QuotationExtractionResult) -> QuotationExtractionResponse:
        return cls(
            fields=[ExtractedFieldResponse.from_claim(claim) for claim in result.fields],
            arithmetic=ArithmeticValidationResponse.from_result(result.arithmetic),
            confidence=result.confidence,
            status=result.status,
            issues=list(result.issues),
        )


class QuotationUploadResponse(BaseModel):
    """Document registration and extraction outcome from a single upload."""

    model_config = ConfigDict(extra="forbid")

    document: DocumentResponse
    quotation: QuotationResponse
    extraction: QuotationExtractionResponse


class QuotationDetailResponse(BaseModel):
    """Persisted quotation with every current evidence record."""

    model_config = ConfigDict(extra="forbid")

    quotation: QuotationResponse
    fields: list[ExtractedFieldResponse]


class QuotationListResponse(BaseModel):
    """Stable pagination envelope for request quotations."""

    model_config = ConfigDict(extra="forbid")

    items: list[QuotationResponse]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
