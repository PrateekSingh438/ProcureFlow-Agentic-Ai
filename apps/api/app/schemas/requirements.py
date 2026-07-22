"""Strict API contracts for procurement requirements."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.models.requirement import (
    RequirementDataType,
    RequirementOperator,
    RequirementPriority,
    RequirementType,
    RequirementVerificationState,
)
from app.schemas.procurement import SUPPORTED_CURRENCIES

ScalarValue = str | int | float | bool
ExpectedValue = ScalarValue | list[ScalarValue]

NonEmptyRequirementText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, strict=True, min_length=1),
]

_UNIT_ALIASES = {
    "b": "B",
    "byte": "B",
    "bytes": "B",
    "kb": "KB",
    "kilobyte": "KB",
    "kilobytes": "KB",
    "mb": "MB",
    "megabyte": "MB",
    "megabytes": "MB",
    "gb": "GB",
    "gigabyte": "GB",
    "gigabytes": "GB",
    "tb": "TB",
    "terabyte": "TB",
    "terabytes": "TB",
    "hour": "hours",
    "hours": "hours",
    "hr": "hours",
    "hrs": "hours",
    "day": "days",
    "days": "days",
    "week": "weeks",
    "weeks": "weeks",
    "month": "months",
    "months": "months",
    "year": "years",
    "years": "years",
    "g": "g",
    "gram": "g",
    "grams": "g",
    "kg": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "mm": "mm",
    "millimeter": "mm",
    "millimeters": "mm",
    "cm": "cm",
    "centimeter": "cm",
    "centimeters": "cm",
    "m": "m",
    "meter": "m",
    "meters": "m",
    "in": "in",
    "inch": "in",
    "inches": "in",
    "%": "%",
    "percent": "%",
}


def canonicalize_unit(value: Any) -> str | None:
    """Return a supported canonical unit or reject the value."""

    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("unit must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("unit must not be blank")
    if cleaned.upper() in SUPPORTED_CURRENCIES:
        return cleaned.upper()
    canonical = _UNIT_ALIASES.get(cleaned.casefold())
    if canonical is None:
        raise ValueError(f"unsupported unit: {cleaned}")
    return canonical


def _validate_expected_value(value: Any) -> Any:
    if value is None or isinstance(value, dict):
        raise ValueError("expected_value must be a scalar or non-empty scalar list")
    values = value if isinstance(value, list) else [value]
    if not values:
        raise ValueError("expected_value list must not be empty")
    for item in values:
        if isinstance(item, (dict, list)) or item is None:
            raise ValueError("expected_value must contain only scalar values")
        if isinstance(item, float) and not math.isfinite(item):
            raise ValueError("expected_value numbers must be finite")
        if isinstance(item, str) and not item.strip():
            raise ValueError("expected_value strings must not be blank")
    return value


class RequirementFields(BaseModel):
    """Common requirement fields with operator/value compatibility checks."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: Annotated[NonEmptyRequirementText, Field(max_length=200)]
    description: Annotated[NonEmptyRequirementText, Field(max_length=4_000)]
    type: RequirementType
    data_type: RequirementDataType
    operator: RequirementOperator
    expected_value: ExpectedValue
    unit: str | None = None
    priority: RequirementPriority = RequirementPriority.mandatory
    weight: Annotated[float, Field(ge=0, le=100)] = 1.0
    source_text: Annotated[NonEmptyRequirementText, Field(max_length=8_000)]

    @field_validator("expected_value", mode="before")
    @classmethod
    def validate_expected_value_shape(cls, value: Any) -> Any:
        return _validate_expected_value(value)

    @field_validator("unit", mode="before")
    @classmethod
    def validate_unit(cls, value: Any) -> str | None:
        return canonicalize_unit(value)

    @model_validator(mode="after")
    def validate_operator_and_value(self) -> Self:
        value = self.expected_value
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)

        allowed_operators = {
            RequirementDataType.number: {
                RequirementOperator.equals,
                RequirementOperator.not_equals,
                RequirementOperator.greater_than,
                RequirementOperator.greater_than_or_equal,
                RequirementOperator.less_than,
                RequirementOperator.less_than_or_equal,
                RequirementOperator.one_of,
            },
            RequirementDataType.string: {
                RequirementOperator.equals,
                RequirementOperator.not_equals,
                RequirementOperator.contains,
                RequirementOperator.one_of,
            },
            RequirementDataType.date: {
                RequirementOperator.equals,
                RequirementOperator.not_equals,
                RequirementOperator.greater_than,
                RequirementOperator.greater_than_or_equal,
                RequirementOperator.less_than,
                RequirementOperator.less_than_or_equal,
            },
            RequirementDataType.enumeration: {
                RequirementOperator.equals,
                RequirementOperator.not_equals,
                RequirementOperator.one_of,
            },
            RequirementDataType.boolean: {
                RequirementOperator.boolean_true,
                RequirementOperator.boolean_false,
            },
        }
        if self.operator not in allowed_operators[self.data_type]:
            raise ValueError(
                f"operator {self.operator.value} is invalid for {self.data_type.value}"
            )

        if self.operator is RequirementOperator.one_of:
            if not isinstance(value, list) or not value:
                raise ValueError("one_of requires a non-empty expected_value list")
        elif isinstance(value, list):
            raise ValueError("expected_value lists require the one_of operator")

        if self.data_type is RequirementDataType.number:
            values = value if isinstance(value, list) else [value]
            if not all(
                isinstance(item, (int, float)) and not isinstance(item, bool)
                for item in values
            ):
                raise ValueError("number requirements need numeric expected values")
        elif self.data_type is RequirementDataType.boolean:
            expected = self.operator is RequirementOperator.boolean_true
            if not isinstance(value, bool) or value is not expected:
                raise ValueError(f"{self.operator.value} requires expected_value={expected}")
            if self.unit is not None:
                raise ValueError("boolean requirements cannot have a unit")
        elif self.data_type is RequirementDataType.date:
            if not isinstance(value, str):
                raise ValueError("date requirements need an ISO 8601 string")
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                try:
                    date.fromisoformat(value)
                except ValueError as exc:
                    raise ValueError("date requirements need an ISO 8601 string") from exc
            if self.unit is not None:
                raise ValueError("date requirements cannot have a unit")
        elif self.data_type in {RequirementDataType.string, RequirementDataType.enumeration}:
            values = value if isinstance(value, list) else [value]
            if not all(isinstance(item, str) for item in values):
                raise ValueError(f"{self.data_type.value} requirements need string values")
            if self.unit is not None:
                raise ValueError(f"{self.data_type.value} requirements cannot have a unit")

        if self.data_type is not RequirementDataType.number and is_number:
            raise ValueError(f"{self.data_type.value} requirements cannot use numeric values")
        return self


class RequirementCreate(RequirementFields):
    """Manual requirement creation payload."""


class RequirementDraft(RequirementFields):
    """Extracted or normalized requirement before persistence."""

    verification_state: RequirementVerificationState = RequirementVerificationState.pending


class RequirementUpdate(BaseModel):
    """Partial manual requirement edit payload."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: Annotated[NonEmptyRequirementText, Field(max_length=200)] | None = None
    description: Annotated[NonEmptyRequirementText, Field(max_length=4_000)] | None = None
    type: RequirementType | None = None
    data_type: RequirementDataType | None = None
    operator: RequirementOperator | None = None
    expected_value: ExpectedValue | None = None
    unit: str | None = None
    priority: RequirementPriority | None = None
    weight: Annotated[float, Field(ge=0, le=100)] | None = None
    source_text: Annotated[NonEmptyRequirementText, Field(max_length=8_000)] | None = None

    @field_validator("expected_value", mode="before")
    @classmethod
    def validate_expected_value_shape(cls, value: Any) -> Any:
        return _validate_expected_value(value)

    @field_validator("unit", mode="before")
    @classmethod
    def validate_unit(cls, value: Any) -> str | None:
        return canonicalize_unit(value)

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        nullable_fields = {"unit"}
        null_fields = {
            name
            for name in self.model_fields_set
            if getattr(self, name) is None and name not in nullable_fields
        }
        if null_fields:
            raise ValueError(f"fields may not be null: {', '.join(sorted(null_fields))}")
        return self


class RequirementResponse(BaseModel):
    """Persisted requirement representation."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    procurement_request_id: UUID
    name: str
    description: str
    type: RequirementType
    data_type: RequirementDataType
    operator: RequirementOperator
    expected_value: ExpectedValue
    unit: str | None
    priority: RequirementPriority
    weight: float
    source_text: str
    verification_state: RequirementVerificationState
    created_at: datetime
    updated_at: datetime


class RequirementListResponse(BaseModel):
    """Requirement collection for one request."""

    model_config = ConfigDict(extra="forbid")

    items: list[RequirementResponse]
    total: int = Field(ge=0)


class RequirementValidationIssue(BaseModel):
    """Machine-readable deterministic validation finding."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    severity: Literal["warning", "error"]
    requirement_names: list[str] = Field(default_factory=list)


class RequirementValidationResult(BaseModel):
    """Aggregate validation state used to route workflow clarification."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    needs_clarification: bool
    issues: list[RequirementValidationIssue] = Field(default_factory=list)


class RequirementExtractionRequest(BaseModel):
    """Optional text override for AI-assisted deterministic extraction."""

    model_config = ConfigDict(extra="forbid", strict=True)

    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, strict=True, max_length=20_000),
    ] | None = None
    replace_existing: bool = False

    @field_validator("text")
    @classmethod
    def reject_blank_override(cls, value: str | None) -> str | None:
        if value is not None and not value:
            raise ValueError("text must not be blank")
        return value


class RequirementExtractionResponse(BaseModel):
    """Persisted extraction result plus deterministic warnings."""

    model_config = ConfigDict(extra="forbid")

    items: list[RequirementResponse]
    validation: RequirementValidationResult
    extraction_warnings: list[str] = Field(default_factory=list)
