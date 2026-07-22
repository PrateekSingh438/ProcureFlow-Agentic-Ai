"""Deterministic quotation extraction with evidence and arithmetic checks."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.extracted_field import ExtractedField, ExtractionMethod, VerificationState
from app.models.quotation import Quotation, QuotationExtractionStatus
from app.schemas.procurement import SUPPORTED_CURRENCIES
from app.services.documents import ParsedPage

LOW_CONFIDENCE_THRESHOLD = 0.75
VERIFIED_CONFIDENCE_THRESHOLD = 0.85
EXPECTED_FIELDS = (
    "quotation_number",
    "issue_date",
    "expiry_date",
    "currency",
    "subtotal",
    "tax",
    "tax_included",
    "shipping",
    "discount",
    "total",
    "quantity",
    "product_description",
    "technical_specifications",
    "delivery_days",
    "payment_terms",
    "warranty_months",
)

_CURRENCY_SYMBOLS = {
    "$": "USD",
    "US$": "USD",
    "₹": "INR",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "A$": "AUD",
    "C$": "CAD",
}
_MONEY_RE = re.compile(
    r"(?P<prefix>US\$|A\$|C\$|[$₹€£¥]|[A-Za-z]{3})?\s*"
    r"(?P<amount>\(?-?\d{1,3}(?:[,.\s]\d{3})*(?:[.,]\d{1,2})?\)?)"
    r"(?:\s*(?P<suffix>[A-Za-z]{3}))?",
)
_AMOUNT_LABELS: dict[str, re.Pattern[str]] = {
    "subtotal": re.compile(r"\b(?:sub\s*total|net\s+amount)\b", re.IGNORECASE),
    "tax": re.compile(r"\b(?:tax|gst|vat)\s*(?:amount)?\b", re.IGNORECASE),
    "shipping": re.compile(
        r"\b(?:shipping|freight|delivery\s+(?:fee|charge)|carriage)\b",
        re.IGNORECASE,
    ),
    "discount": re.compile(r"\b(?:discount|rebate)\b", re.IGNORECASE),
    "total": re.compile(
        r"\b(?:grand\s+total|amount\s+due|total\s+amount|invoice\s+total|total)\b",
        re.IGNORECASE,
    ),
}
_DATE_LABELS: dict[str, re.Pattern[str]] = {
    "issue_date": re.compile(
        r"\b(?:quotation|quote|issue|issued)\s*date\b|\bdate\s+of\s+issue\b",
        re.IGNORECASE,
    ),
    "expiry_date": re.compile(
        r"\b(?:expiry|expiration|valid\s+until|validity\s+date)\b",
        re.IGNORECASE,
    ),
}
_DATE_VALUE_RE = re.compile(
    r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
    r"\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{2,4})"
)


@dataclass(frozen=True, slots=True)
class _Candidate:
    field_name: str
    normalized_value: Any
    raw_value: str
    unit: str | None
    page_number: int
    excerpt: str
    confidence: float
    method: ExtractionMethod


@dataclass(frozen=True, slots=True)
class ExtractedClaim:
    """A normalized field carrying evidence or an explicit missing marker."""

    field_name: str
    normalized_value: Any | None
    raw_value: str | None
    unit: str | None
    source_document_id: UUID
    source_page: int | None
    source_excerpt: str | None
    confidence: float
    verification_state: VerificationState
    extraction_method: ExtractionMethod


@dataclass(frozen=True, slots=True)
class ArithmeticValidation:
    """Reproducible total validation result."""

    valid: bool | None
    expected_total: Decimal | None
    stated_total: Decimal | None
    difference: Decimal | None
    explanation: str


@dataclass(frozen=True, slots=True)
class QuotationExtractionResult:
    """Complete extraction result, including all expected fields."""

    fields: tuple[ExtractedClaim, ...]
    arithmetic: ArithmeticValidation
    confidence: float
    status: QuotationExtractionStatus
    issues: tuple[str, ...]

    def field(self, field_name: str) -> ExtractedClaim:
        for claim in self.fields:
            if claim.field_name == field_name:
                return claim
        raise KeyError(field_name)


class DeterministicQuotationExtractor:
    """Extract conservative claims from page-aligned text without executing content."""

    def extract(
        self,
        *,
        document_id: UUID,
        pages: Sequence[ParsedPage],
    ) -> QuotationExtractionResult:
        candidates: dict[str, list[_Candidate]] = {name: [] for name in EXPECTED_FIELDS}
        for page in pages:
            self._extract_page(page, candidates)

        claims: list[ExtractedClaim] = []
        for field_name in EXPECTED_FIELDS:
            claims.append(self._resolve(document_id, field_name, candidates[field_name]))

        arithmetic = validate_quotation_arithmetic(claims)
        issues = self._issues(claims, arithmetic)
        supported_confidences = [
            claim.confidence
            for claim in claims
            if claim.verification_state is not VerificationState.missing
        ]
        confidence = (
            round(sum(supported_confidences) / len(supported_confidences), 4)
            if supported_confidences
            else 0.0
        )
        review_states = {
            VerificationState.missing,
            VerificationState.disputed,
            VerificationState.low_confidence,
        }
        status = (
            QuotationExtractionStatus.needs_review
            if arithmetic.valid is False
            or any(claim.verification_state in review_states for claim in claims)
            else QuotationExtractionStatus.completed
        )
        return QuotationExtractionResult(
            fields=tuple(claims),
            arithmetic=arithmetic,
            confidence=confidence,
            status=status,
            issues=tuple(issues),
        )

    def _extract_page(
        self,
        page: ParsedPage,
        candidates: dict[str, list[_Candidate]],
    ) -> None:
        method = (
            ExtractionMethod.deterministic_ocr
            if page.method.startswith("ocr_")
            else ExtractionMethod.deterministic_text
        )
        page_factor = max(0.0, min(1.0, page.confidence))
        lines = [self._clean_excerpt(line) for line in page.text.splitlines() if line.strip()]
        for line in lines:
            self._extract_money_line(line, page, page_factor, method, candidates)
            self._extract_date_line(line, page, page_factor, method, candidates)
            self._extract_contract_line(line, page, page_factor, method, candidates)
            self._extract_identity_line(line, page, page_factor, method, candidates)
        self._extract_page_currency(lines, page, page_factor, method, candidates)

    def _extract_money_line(
        self,
        line: str,
        page: ParsedPage,
        page_factor: float,
        method: ExtractionMethod,
        candidates: dict[str, list[_Candidate]],
    ) -> None:
        for field_name, label_pattern in _AMOUNT_LABELS.items():
            label_match = label_pattern.search(line)
            if label_match is None:
                continue
            if field_name == "total" and re.search(r"\bsub\s*total\b", line, re.IGNORECASE):
                continue
            tail = line[label_match.end() :].lstrip(" :-\t")
            money_match = _MONEY_RE.search(tail)
            if money_match is None:
                continue
            try:
                amount = _normalize_decimal(money_match.group("amount"))
            except InvalidOperation:
                continue
            currency_token = money_match.group("prefix") or money_match.group("suffix")
            currency = _normalize_currency_token(currency_token) if currency_token else None
            raw_value = money_match.group(0).strip()
            confidence = 0.96 if currency is not None else 0.91
            candidates[field_name].append(
                _Candidate(
                    field_name,
                    format(amount, "f"),
                    raw_value,
                    currency,
                    page.page_number,
                    line,
                    confidence * page_factor,
                    method,
                )
            )
            if currency is not None:
                currency_confidence = 0.96 if currency_token and currency_token.isalpha() else 0.82
                candidates["currency"].append(
                    _Candidate(
                        "currency",
                        currency,
                        str(currency_token),
                        None,
                        page.page_number,
                        line,
                        currency_confidence * page_factor,
                        method,
                    )
                )

        if re.search(r"\b(?:tax|gst|vat)\s+(?:is\s+)?included\b", line, re.IGNORECASE):
            candidates["tax_included"].append(
                _Candidate(
                    "tax_included",
                    True,
                    line,
                    None,
                    page.page_number,
                    line,
                    0.94 * page_factor,
                    method,
                )
            )
        elif re.search(r"\b(?:tax|gst|vat)\s+(?:is\s+)?excluded\b", line, re.IGNORECASE):
            candidates["tax_included"].append(
                _Candidate(
                    "tax_included",
                    False,
                    line,
                    None,
                    page.page_number,
                    line,
                    0.94 * page_factor,
                    method,
                )
            )

    def _extract_date_line(
        self,
        line: str,
        page: ParsedPage,
        page_factor: float,
        method: ExtractionMethod,
        candidates: dict[str, list[_Candidate]],
    ) -> None:
        for field_name, label_pattern in _DATE_LABELS.items():
            label = label_pattern.search(line)
            if label is None:
                continue
            value_match = _DATE_VALUE_RE.search(line[label.end() :])
            if value_match is None:
                continue
            normalized, certainty = _normalize_date(value_match.group(0))
            if normalized is None:
                continue
            candidates[field_name].append(
                _Candidate(
                    field_name,
                    normalized,
                    value_match.group(0),
                    None,
                    page.page_number,
                    line,
                    certainty * page_factor,
                    method,
                )
            )

    def _extract_contract_line(
        self,
        line: str,
        page: ParsedPage,
        page_factor: float,
        method: ExtractionMethod,
        candidates: dict[str, list[_Candidate]],
    ) -> None:
        delivery = re.search(
            r"\bdelivery(?:\s+(?:period|lead\s*time))?\s*[:\-]?\s*"
            r"(?:within\s+)?(?P<number>\d+)\s*(?P<unit>business\s+days?|days?|weeks?)",
            line,
            re.IGNORECASE,
        )
        if delivery:
            number = int(delivery.group("number"))
            days = number * 7 if "week" in delivery.group("unit").lower() else number
            candidates["delivery_days"].append(
                _Candidate(
                    "delivery_days",
                    days,
                    delivery.group(0),
                    "days",
                    page.page_number,
                    line,
                    0.93 * page_factor,
                    method,
                )
            )

        warranty = re.search(
            r"\bwarranty\s*[:\-]?\s*(?P<number>\d+)\s*(?P<unit>months?|years?)",
            line,
            re.IGNORECASE,
        )
        if warranty:
            number = int(warranty.group("number"))
            months = number * 12 if "year" in warranty.group("unit").lower() else number
            candidates["warranty_months"].append(
                _Candidate(
                    "warranty_months",
                    months,
                    warranty.group(0),
                    "months",
                    page.page_number,
                    line,
                    0.95 * page_factor,
                    method,
                )
            )
        elif re.search(r"\bwarranty\b", line, re.IGNORECASE):
            candidates["warranty_months"].append(
                _Candidate(
                    "warranty_months",
                    None,
                    line,
                    "months",
                    page.page_number,
                    line,
                    0.45 * page_factor,
                    method,
                )
            )

        payment = re.search(
            r"\bpayment\s+terms?\s*[:\-]\s*(?P<value>.+)$",
            line,
            re.IGNORECASE,
        )
        if payment and payment.group("value").strip():
            value = payment.group("value").strip()[:1000]
            candidates["payment_terms"].append(
                _Candidate(
                    "payment_terms",
                    value,
                    value,
                    None,
                    page.page_number,
                    line,
                    0.93 * page_factor,
                    method,
                )
            )

    def _extract_identity_line(
        self,
        line: str,
        page: ParsedPage,
        page_factor: float,
        method: ExtractionMethod,
        candidates: dict[str, list[_Candidate]],
    ) -> None:
        quotation_number = re.search(
            r"\b(?:quotation|quote)\s*(?:number|no\.?|#|ref(?:erence)?)?\s*[:#\-]\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9._/-]{1,63})",
            line,
            re.IGNORECASE,
        )
        if quotation_number:
            value = quotation_number.group("value")
            candidates["quotation_number"].append(
                _Candidate(
                    "quotation_number",
                    value,
                    value,
                    None,
                    page.page_number,
                    line,
                    0.97 * page_factor,
                    method,
                )
            )

        quantity = re.search(
            r"\b(?:quantity|qty)\s*[:\-]?\s*(?P<value>\d{1,9})\b",
            line,
            re.IGNORECASE,
        )
        if quantity:
            value = int(quantity.group("value"))
            candidates["quantity"].append(
                _Candidate(
                    "quantity",
                    value,
                    quantity.group("value"),
                    "units",
                    page.page_number,
                    line,
                    0.94 * page_factor,
                    method,
                )
            )

        for field_name, pattern in (
            (
                "product_description",
                re.compile(r"\b(?:product|item|description)\s*[:\-]\s*(?P<value>.+)$", re.I),
            ),
            (
                "technical_specifications",
                re.compile(
                    r"\b(?:technical\s+)?specifications?\s*[:\-]\s*(?P<value>.+)$",
                    re.I,
                ),
            ),
        ):
            match = pattern.search(line)
            if match and match.group("value").strip():
                value = match.group("value").strip()[:2000]
                candidates[field_name].append(
                    _Candidate(
                        field_name,
                        value,
                        value,
                        None,
                        page.page_number,
                        line,
                        0.88 * page_factor,
                        method,
                    )
                )

    def _extract_page_currency(
        self,
        lines: Sequence[str],
        page: ParsedPage,
        page_factor: float,
        method: ExtractionMethod,
        candidates: dict[str, list[_Candidate]],
    ) -> None:
        for line in lines:
            explicit = re.search(
                r"\bcurrency\s*[:\-]\s*(?P<currency>[A-Za-z]{3})\b",
                line,
                re.IGNORECASE,
            )
            if explicit is None:
                continue
            token = explicit.group("currency")
            normalized = _normalize_currency_token(token)
            if normalized is not None:
                candidates["currency"].append(
                    _Candidate(
                        "currency",
                        normalized,
                        token,
                        None,
                        page.page_number,
                        line,
                        0.98 * page_factor,
                        method,
                    )
                )

    @staticmethod
    def _resolve(
        document_id: UUID,
        field_name: str,
        candidates: Sequence[_Candidate],
    ) -> ExtractedClaim:
        if not candidates:
            return ExtractedClaim(
                field_name=field_name,
                normalized_value=None,
                raw_value=None,
                unit=None,
                source_document_id=document_id,
                source_page=None,
                source_excerpt=None,
                confidence=0.0,
                verification_state=VerificationState.missing,
                extraction_method=ExtractionMethod.missing,
            )

        grouped: dict[str, list[_Candidate]] = {}
        for candidate in candidates:
            comparison_key = _comparison_key(candidate.normalized_value)
            grouped.setdefault(comparison_key, []).append(candidate)
        best_per_value = [
            max(group, key=lambda item: item.confidence) for group in grouped.values()
        ]
        best = max(best_per_value, key=lambda item: item.confidence)
        if len(best_per_value) > 1:
            alternatives = [candidate.normalized_value for candidate in best_per_value]
            evidence = " | ".join(
                f"p{candidate.page_number}: {candidate.excerpt}" for candidate in best_per_value[:3]
            )
            return ExtractedClaim(
                field_name=field_name,
                normalized_value={"alternatives": alternatives},
                raw_value=" | ".join(candidate.raw_value for candidate in best_per_value[:3]),
                unit=best.unit,
                source_document_id=document_id,
                source_page=best.page_number,
                source_excerpt=evidence[:1000],
                confidence=round(min(best.confidence, 0.49), 4),
                verification_state=VerificationState.disputed,
                extraction_method=best.method,
            )

        confidence = round(max(0.0, min(1.0, best.confidence)), 4)
        if confidence >= VERIFIED_CONFIDENCE_THRESHOLD:
            state = VerificationState.verified
        elif confidence >= LOW_CONFIDENCE_THRESHOLD:
            state = VerificationState.inferred
        else:
            state = VerificationState.low_confidence
        return ExtractedClaim(
            field_name=field_name,
            normalized_value=best.normalized_value,
            raw_value=best.raw_value,
            unit=best.unit,
            source_document_id=document_id,
            source_page=best.page_number,
            source_excerpt=best.excerpt,
            confidence=confidence,
            verification_state=state,
            extraction_method=best.method,
        )

    @staticmethod
    def _issues(
        claims: Sequence[ExtractedClaim],
        arithmetic: ArithmeticValidation,
    ) -> list[str]:
        issues: list[str] = []
        for claim in claims:
            if claim.verification_state is VerificationState.missing:
                issues.append(f"missing:{claim.field_name}")
            elif claim.verification_state is VerificationState.disputed:
                issues.append(f"disputed:{claim.field_name}")
            elif claim.verification_state is VerificationState.low_confidence:
                issues.append(f"low_confidence:{claim.field_name}")
        if arithmetic.valid is False:
            issues.append("arithmetic_mismatch")
        elif arithmetic.valid is None:
            issues.append("arithmetic_not_verifiable")
        return issues

    @staticmethod
    def _clean_excerpt(value: str) -> str:
        return re.sub(r"\s+", " ", value).strip()[:1000]


class QuotationExtractionService:
    """Persist one quotation and replace its extracted evidence atomically."""

    _quotation_fields: ClassVar[frozenset[str]] = frozenset(
        {
            "quotation_number",
            "issue_date",
            "expiry_date",
            "currency",
            "subtotal",
            "tax",
            "shipping",
            "discount",
            "total",
            "delivery_days",
            "payment_terms",
            "warranty_months",
        }
    )

    def __init__(
        self,
        session: AsyncSession,
        extractor: DeterministicQuotationExtractor | None = None,
    ) -> None:
        self._session = session
        self._extractor = extractor or DeterministicQuotationExtractor()

    async def create_and_extract(
        self,
        document: Document,
        *,
        vendor_id: UUID | None,
    ) -> tuple[Quotation, QuotationExtractionResult]:
        quotation = Quotation(
            organization_id=document.organization_id,
            procurement_request_id=document.procurement_request_id,
            vendor_id=vendor_id,
            document_id=document.id,
            extraction_status=QuotationExtractionStatus.pending,
        )
        self._session.add(quotation)
        await self._session.flush()
        result = await self.extract(quotation, document)
        return quotation, result

    async def extract(
        self,
        quotation: Quotation,
        document: Document,
    ) -> QuotationExtractionResult:
        quotation.extraction_status = QuotationExtractionStatus.extracting
        await self._session.flush()
        pages = pages_from_json(document.page_text)
        try:
            result = await asyncio_to_thread_extract(self._extractor, document.id, pages)
        except Exception:
            quotation.extraction_status = QuotationExtractionStatus.failed
            await self._session.flush()
            raise

        await self._session.execute(
            delete(ExtractedField).where(ExtractedField.quotation_id == quotation.id)
        )
        for claim in result.fields:
            self._session.add(
                ExtractedField(
                    quotation_id=quotation.id,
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
            )
        self._apply_normalized_fields(quotation, result.fields)
        quotation.extraction_confidence = result.confidence
        quotation.extraction_status = result.status
        await self._session.flush()
        return result

    def _apply_normalized_fields(
        self,
        quotation: Quotation,
        claims: Sequence[ExtractedClaim],
    ) -> None:
        for claim in claims:
            if claim.field_name not in self._quotation_fields or claim.verification_state in {
                VerificationState.missing,
                VerificationState.disputed,
            }:
                continue
            value = claim.normalized_value
            if claim.field_name in {"issue_date", "expiry_date"} and isinstance(value, str):
                setattr(quotation, claim.field_name, date.fromisoformat(value))
            elif claim.field_name in {"subtotal", "tax", "shipping", "discount", "total"}:
                setattr(quotation, claim.field_name, Decimal(str(value)))
            elif claim.field_name in {"delivery_days", "warranty_months"} and value is not None:
                setattr(quotation, claim.field_name, int(value))
            elif value is not None:
                setattr(quotation, claim.field_name, str(value))


async def asyncio_to_thread_extract(
    extractor: DeterministicQuotationExtractor,
    document_id: UUID,
    pages: Sequence[ParsedPage],
) -> QuotationExtractionResult:
    """Isolate CPU-bound regex extraction from the async request loop."""

    import asyncio

    return await asyncio.to_thread(extractor.extract, document_id=document_id, pages=pages)


def pages_from_json(values: Iterable[Mapping[str, object]]) -> tuple[ParsedPage, ...]:
    """Rehydrate validated page metadata without trusting arbitrary JSON types."""

    pages: list[ParsedPage] = []
    for expected_page, value in enumerate(values, start=1):
        page_number = value.get("page_number")
        if not isinstance(page_number, int) or isinstance(page_number, bool):
            page_number = expected_page
        text = value.get("text")
        method = value.get("method")
        confidence = value.get("confidence")
        rotation = value.get("rotation")
        visual = value.get("has_visual_content")
        pages.append(
            ParsedPage(
                page_number=page_number,
                text=text if isinstance(text, str) else "",
                method=method if isinstance(method, str) else "unknown",
                confidence=float(confidence)
                if isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
                else 0.0,
                rotation=rotation
                if isinstance(rotation, int) and not isinstance(rotation, bool)
                else 0,
                has_visual_content=visual if isinstance(visual, bool) else False,
            )
        )
    return tuple(pages)


def validate_quotation_arithmetic(
    claims: Sequence[ExtractedClaim],
) -> ArithmeticValidation:
    """Validate subtotal + tax + shipping - discount against the stated total."""

    by_name = {claim.field_name: claim for claim in claims}
    subtotal = _claim_decimal(by_name.get("subtotal"))
    total = _claim_decimal(by_name.get("total"))
    if subtotal is None or total is None:
        return ArithmeticValidation(
            valid=None,
            expected_total=None,
            stated_total=total,
            difference=None,
            explanation="subtotal and total are required for arithmetic validation",
        )
    tax = _claim_decimal(by_name.get("tax")) or Decimal("0")
    shipping = _claim_decimal(by_name.get("shipping")) or Decimal("0")
    discount = _claim_decimal(by_name.get("discount")) or Decimal("0")
    expected = (subtotal + tax + shipping - discount).quantize(Decimal("0.01"))
    stated = total.quantize(Decimal("0.01"))
    difference = (stated - expected).quantize(Decimal("0.01"))
    tolerance = max(Decimal("0.02"), abs(stated) * Decimal("0.001"))
    valid = abs(difference) <= tolerance
    return ArithmeticValidation(
        valid=valid,
        expected_total=expected,
        stated_total=stated,
        difference=difference,
        explanation=(
            "stated total matches calculated total within tolerance"
            if valid
            else "stated total does not match subtotal + tax + shipping - discount"
        ),
    )


def _claim_decimal(claim: ExtractedClaim | None) -> Decimal | None:
    if claim is None or claim.verification_state in {
        VerificationState.missing,
        VerificationState.disputed,
    }:
        return None
    try:
        return Decimal(str(claim.normalized_value))
    except (InvalidOperation, ValueError):
        return None


def _normalize_decimal(raw: str) -> Decimal:
    value = raw.strip()
    negative = (value.startswith("(") and value.endswith(")")) or value.startswith("-")
    value = value.strip("()-+").replace(" ", "")
    if "," in value and "." in value:
        if value.rfind(",") > value.rfind("."):
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "")
    elif "," in value:
        tail = value.rsplit(",", 1)[-1]
        value = value.replace(",", ".") if len(tail) in {1, 2} else value.replace(",", "")
    normalized = Decimal(value)
    return -normalized if negative else normalized


def _normalize_currency_token(token: str | None) -> str | None:
    if token is None:
        return None
    cleaned = token.strip()
    if cleaned in _CURRENCY_SYMBOLS:
        return _CURRENCY_SYMBOLS[cleaned]
    uppercase = cleaned.upper()
    return uppercase if uppercase in SUPPORTED_CURRENCIES else None


def _normalize_date(raw: str) -> tuple[str | None, float]:
    value = re.sub(r"\s+", " ", raw.strip().replace(",", ""))
    formats = (
        ("%Y-%m-%d", 0.98),
        ("%Y/%m/%d", 0.98),
        ("%Y.%m.%d", 0.98),
        ("%d %B %Y", 0.96),
        ("%d %b %Y", 0.96),
        ("%B %d %Y", 0.96),
        ("%b %d %Y", 0.96),
        ("%d/%m/%Y", 0.82),
        ("%d-%m-%Y", 0.82),
        ("%d.%m.%Y", 0.82),
        ("%d/%m/%y", 0.78),
        ("%d-%m-%y", 0.78),
    )
    for date_format, confidence in formats:
        try:
            parsed = datetime.strptime(value, date_format).date()
            if date_format.startswith("%d"):
                parts = re.split(r"[-/\.]", value)
                if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                    if int(parts[0]) <= 12 and int(parts[1]) <= 12:
                        confidence = min(confidence, 0.7)
            return parsed.isoformat(), confidence
        except ValueError:
            continue
    return None, 0.0


def _comparison_key(value: Any) -> str:
    if isinstance(value, str):
        return value.strip().casefold()
    return repr(value)
