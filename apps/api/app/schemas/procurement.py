"""Validation and response contracts for procurement requests."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.models import ProcurementStatus

# Procurement budgets must use an active ISO 4217 currency. Fund, precious-metal,
# testing, and "no currency" codes are intentionally excluded.
SUPPORTED_CURRENCIES = frozenset(
    {
        "AED",
        "AFN",
        "ALL",
        "AMD",
        "ANG",
        "AOA",
        "ARS",
        "AUD",
        "AWG",
        "AZN",
        "BAM",
        "BBD",
        "BDT",
        "BGN",
        "BHD",
        "BIF",
        "BMD",
        "BND",
        "BOB",
        "BRL",
        "BSD",
        "BTN",
        "BWP",
        "BYN",
        "BZD",
        "CAD",
        "CDF",
        "CHF",
        "CLP",
        "CNY",
        "COP",
        "CRC",
        "CUP",
        "CVE",
        "CZK",
        "DJF",
        "DKK",
        "DOP",
        "DZD",
        "EGP",
        "ERN",
        "ETB",
        "EUR",
        "FJD",
        "FKP",
        "GBP",
        "GEL",
        "GHS",
        "GIP",
        "GMD",
        "GNF",
        "GTQ",
        "GYD",
        "HKD",
        "HNL",
        "HTG",
        "HUF",
        "IDR",
        "ILS",
        "INR",
        "IQD",
        "IRR",
        "ISK",
        "JMD",
        "JOD",
        "JPY",
        "KES",
        "KGS",
        "KHR",
        "KMF",
        "KPW",
        "KRW",
        "KWD",
        "KYD",
        "KZT",
        "LAK",
        "LBP",
        "LKR",
        "LRD",
        "LSL",
        "LYD",
        "MAD",
        "MDL",
        "MGA",
        "MKD",
        "MMK",
        "MNT",
        "MOP",
        "MRU",
        "MUR",
        "MVR",
        "MWK",
        "MXN",
        "MYR",
        "MZN",
        "NAD",
        "NGN",
        "NIO",
        "NOK",
        "NPR",
        "NZD",
        "OMR",
        "PAB",
        "PEN",
        "PGK",
        "PHP",
        "PKR",
        "PLN",
        "PYG",
        "QAR",
        "RON",
        "RSD",
        "RUB",
        "RWF",
        "SAR",
        "SBD",
        "SCR",
        "SDG",
        "SEK",
        "SGD",
        "SHP",
        "SLE",
        "SOS",
        "SRD",
        "SSP",
        "STN",
        "SYP",
        "SZL",
        "THB",
        "TJS",
        "TMT",
        "TND",
        "TOP",
        "TRY",
        "TTD",
        "TWD",
        "TZS",
        "UAH",
        "UGX",
        "USD",
        "UYU",
        "UZS",
        "VES",
        "VND",
        "VUV",
        "WST",
        "XAF",
        "XCD",
        "XOF",
        "XPF",
        "YER",
        "ZAR",
        "ZMW",
        "ZWG",
    }
)


def _validate_budget_input(value: Any) -> Decimal:
    """Reject booleans and numeric strings instead of silently coercing them."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("budget_amount must be a JSON number")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("budget_amount must be finite")
        return Decimal(str(value))
    return Decimal(value)


def _validate_currency(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("budget_currency must be a string")
    if value not in SUPPORTED_CURRENCIES:
        raise ValueError("budget_currency must be a supported uppercase ISO 4217 code")
    return value


def _parse_deadline(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise ValueError("deadline must be an ISO 8601 datetime")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("deadline must be an ISO 8601 datetime") from exc


def _validate_future_aware_deadline(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("deadline must include a timezone offset")
    if value <= datetime.now(UTC):
        raise ValueError("deadline must be in the future")
    return value


NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, strict=True, min_length=1),
]
Title = Annotated[NonEmptyText, Field(max_length=200)]
Description = Annotated[NonEmptyText, Field(max_length=20_000)]
Category = Annotated[NonEmptyText, Field(max_length=100)]
PositiveQuantity = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]
PositiveBudget = Annotated[
    Decimal,
    BeforeValidator(_validate_budget_input),
    Field(strict=True, gt=0, max_digits=18, decimal_places=2),
]
CurrencyCode = Annotated[str, BeforeValidator(_validate_currency), Field(strict=True)]
FutureAwareDeadline = Annotated[
    datetime,
    BeforeValidator(_parse_deadline),
    AfterValidator(_validate_future_aware_deadline),
]
ScoringWeights = Annotated[dict[str, float], Field(default_factory=dict)]


class ProcurementRequestCreate(BaseModel):
    """Fields accepted when a requester creates a draft procurement request."""

    model_config = ConfigDict(extra="forbid")

    title: Title
    description: Description
    category: Category
    quantity: PositiveQuantity
    budget_amount: PositiveBudget
    budget_currency: CurrencyCode
    submission_deadline: FutureAwareDeadline | None = None
    evaluation_deadline: FutureAwareDeadline | None = None
    scoring_weights: ScoringWeights

    @model_validator(mode="after")
    def validate_deadline_order(self) -> Self:
        if self.evaluation_deadline is not None and self.submission_deadline is None:
            raise ValueError("submission_deadline is required when evaluation_deadline is set")
        if (
            self.submission_deadline is not None
            and self.evaluation_deadline is not None
            and self.evaluation_deadline < self.submission_deadline
        ):
            raise ValueError("evaluation_deadline must not be before submission_deadline")
        return self


class ProcurementRequestUpdate(BaseModel):
    """Mutable procurement request fields; organization and ownership are immutable."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    description: Description | None = None
    category: Category | None = None
    quantity: PositiveQuantity | None = None
    budget_amount: PositiveBudget | None = None
    budget_currency: CurrencyCode | None = None
    status: ProcurementStatus | None = None
    submission_deadline: FutureAwareDeadline | None = None
    evaluation_deadline: FutureAwareDeadline | None = None
    scoring_weights: dict[str, float] | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")

        nullable_fields = {"submission_deadline", "evaluation_deadline"}
        null_fields = {
            field_name
            for field_name in self.model_fields_set
            if getattr(self, field_name) is None and field_name not in nullable_fields
        }
        if null_fields:
            joined_fields = ", ".join(sorted(null_fields))
            raise ValueError(f"fields may not be null: {joined_fields}")

        if (
            "submission_deadline" in self.model_fields_set
            and "evaluation_deadline" in self.model_fields_set
            and self.submission_deadline is not None
            and self.evaluation_deadline is not None
            and self.evaluation_deadline < self.submission_deadline
        ):
            raise ValueError("evaluation_deadline must not be before submission_deadline")
        return self


class ProcurementRequestResponse(BaseModel):
    """Public representation of an organization-scoped procurement request."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    organization_id: UUID
    title: str
    description: str
    category: str
    quantity: int
    budget_amount: Decimal
    budget_currency: str
    status: ProcurementStatus
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    submission_deadline: datetime | None
    evaluation_deadline: datetime | None
    scoring_weights: dict[str, float]
    current_workflow_id: UUID | None


class ProcurementRequestListResponse(BaseModel):
    """Stable offset-based pagination envelope."""

    model_config = ConfigDict(extra="forbid")

    items: list[ProcurementRequestResponse]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
