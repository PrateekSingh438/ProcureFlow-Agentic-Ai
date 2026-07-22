"""Benchmark-style deterministic quotation extraction unit coverage."""

from __future__ import annotations

from uuid import UUID, uuid4

from app.models.extracted_field import VerificationState
from app.models.quotation import QuotationExtractionStatus
from app.services.documents import ParsedPage
from app.services.quotation_extraction import (
    EXPECTED_FIELDS,
    DeterministicQuotationExtractor,
    QuotationExtractionResult,
)


def _extract(
    text: str,
    *,
    confidence: float = 1.0,
    document_id: UUID | None = None,
) -> QuotationExtractionResult:
    source_id = document_id or uuid4()
    return DeterministicQuotationExtractor().extract(
        document_id=source_id,
        pages=(ParsedPage(1, text, "pymupdf_text", confidence),),
    )


def test_complete_quotation_normalizes_fields_evidence_dates_currency_and_total() -> None:
    document_id = uuid4()
    result = _extract(
        """
        Quotation No: Q-2026-0042
        Issue Date: 2026-07-01
        Expiry Date: 31 July 2026
        Currency: USD
        Product: Rugged Laptop
        Specifications: 32 GB RAM, 1 TB SSD
        Qty: 10
        Subtotal: USD 10,000.00
        Tax: USD 1,800.00
        Tax excluded
        Shipping: USD 200.00
        Discount: USD 500.00
        Grand Total: USD 11,500.00
        Delivery: within 21 days
        Payment Terms: Net 30
        Warranty: 3 years
        """,
        document_id=document_id,
    )

    assert result.field("quotation_number").normalized_value == "Q-2026-0042"
    assert result.field("issue_date").normalized_value == "2026-07-01"
    assert result.field("expiry_date").normalized_value == "2026-07-31"
    assert result.field("currency").normalized_value == "USD"
    assert result.field("subtotal").normalized_value == "10000.00"
    assert result.field("tax").normalized_value == "1800.00"
    assert result.field("total").normalized_value == "11500.00"
    assert result.field("warranty_months").normalized_value == 36
    assert result.field("delivery_days").normalized_value == 21
    assert result.arithmetic.valid is True
    assert result.arithmetic.difference == 0
    assert result.status is QuotationExtractionStatus.completed
    assert len(result.fields) == len(EXPECTED_FIELDS)
    for field in result.fields:
        assert field.source_document_id == document_id
        assert field.verification_state is not VerificationState.missing
        assert field.source_page == 1
        assert field.source_excerpt


def test_every_unsupported_field_has_explicit_missing_state() -> None:
    document_id = uuid4()
    result = DeterministicQuotationExtractor().extract(
        document_id=document_id,
        pages=(ParsedPage(1, "Vendor says hello", "pymupdf_text", 1.0),),
    )

    assert {field.field_name for field in result.fields} == set(EXPECTED_FIELDS)
    assert all(field.verification_state is VerificationState.missing for field in result.fields)
    assert all(field.source_document_id == document_id for field in result.fields)
    assert all(field.source_page is None for field in result.fields)
    assert result.arithmetic.valid is None
    assert result.status is QuotationExtractionStatus.needs_review


def test_repeated_contradictory_values_are_disputed() -> None:
    result = _extract(
        """
        Currency: USD
        Currency: EUR
        Grand Total: USD 100.00
        Grand Total: USD 120.00
        Warranty: 1 year
        Warranty: 2 years
        """
    )

    for field_name in ("currency", "total", "warranty_months"):
        field = result.field(field_name)
        assert field.verification_state is VerificationState.disputed
        assert isinstance(field.normalized_value, dict)
        assert field.source_page == 1
        assert field.source_excerpt


def test_arithmetic_mismatch_is_flagged() -> None:
    result = _extract(
        """
        Subtotal: INR 1,000.00
        Tax: INR 180.00
        Shipping: INR 20.00
        Discount: INR 100.00
        Grand Total: INR 1,500.00
        """
    )

    assert result.arithmetic.valid is False
    assert result.arithmetic.expected_total == 1100
    assert result.arithmetic.stated_total == 1500
    assert result.arithmetic.difference == 400
    assert "arithmetic_mismatch" in result.issues


def test_tax_included_with_equal_subtotal_and_total_validates() -> None:
    result = _extract(
        """
        Currency: EUR
        Tax included in unit price
        Subtotal: EUR 999.99
        Grand Total: EUR 999.99
        """
    )

    assert result.field("tax_included").normalized_value is True
    assert result.arithmetic.valid is True


def test_low_ocr_confidence_propagates_to_field_state() -> None:
    result = DeterministicQuotationExtractor().extract(
        document_id=uuid4(),
        pages=(ParsedPage(4, "Grand Total: USD 500.00", "ocr_tesseract", 0.45),),
    )

    total = result.field("total")
    assert total.source_page == 4
    assert total.verification_state is VerificationState.low_confidence
    assert total.confidence < 0.75


def test_ambiguous_numeric_date_is_low_confidence_not_silently_verified() -> None:
    result = _extract("Issue Date: 05/06/2026")

    issue_date = result.field("issue_date")
    assert issue_date.normalized_value == "2026-06-05"
    assert issue_date.verification_state is VerificationState.low_confidence


def test_european_numeric_format_is_normalized() -> None:
    result = _extract(
        """
        Currency: EUR
        Subtotal: EUR 10.000,00
        Grand Total: EUR 10.000,00
        """
    )

    assert result.field("subtotal").normalized_value == "10000.00"
    assert result.field("total").normalized_value == "10000.00"
    assert result.arithmetic.valid is True
