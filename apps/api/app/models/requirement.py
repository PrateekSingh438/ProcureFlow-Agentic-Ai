"""Structured, tenant-owned procurement requirements."""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_values


class RequirementType(StrEnum):
    """Business dimension a requirement belongs to."""

    technical = "technical"
    commercial = "commercial"
    contractual = "contractual"
    delivery = "delivery"
    compliance = "compliance"
    support = "support"


class RequirementDataType(StrEnum):
    """Expected-value type used for deterministic verification."""

    string = "string"
    number = "number"
    boolean = "boolean"
    date = "date"
    enumeration = "enumeration"


class RequirementOperator(StrEnum):
    """Supported deterministic comparison operators."""

    equals = "equals"
    not_equals = "not_equals"
    greater_than = "greater_than"
    greater_than_or_equal = "greater_than_or_equal"
    less_than = "less_than"
    less_than_or_equal = "less_than_or_equal"
    contains = "contains"
    one_of = "one_of"
    boolean_true = "boolean_true"
    boolean_false = "boolean_false"


class RequirementPriority(StrEnum):
    """How strongly a requirement affects eligibility and scoring."""

    mandatory = "mandatory"
    preferred = "preferred"
    informational = "informational"


class RequirementVerificationState(StrEnum):
    """Current deterministic validation state."""

    pending = "pending"
    valid = "valid"
    ambiguous = "ambiguous"
    conflict = "conflict"
    invalid = "invalid"


class Requirement(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A normalized rule attached to one procurement request."""

    __tablename__ = "requirements"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        CheckConstraint("length(trim(description)) > 0", name="description_not_blank"),
        CheckConstraint("weight >= 0 AND weight <= 100", name="weight_between_zero_and_100"),
        Index("ix_requirements_request_priority", "procurement_request_id", "priority"),
        Index("ix_requirements_request_type", "procurement_request_id", "type"),
        Index(
            "ix_requirements_request_verification_state",
            "procurement_request_id",
            "verification_state",
        ),
    )

    procurement_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("procurement_requests.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[RequirementType] = mapped_column(
        SQLAlchemyEnum(
            RequirementType,
            name="requirement_type",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=False,
    )
    data_type: Mapped[RequirementDataType] = mapped_column(
        SQLAlchemyEnum(
            RequirementDataType,
            name="requirement_data_type",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=False,
    )
    operator: Mapped[RequirementOperator] = mapped_column(
        SQLAlchemyEnum(
            RequirementOperator,
            name="requirement_operator",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=False,
    )
    expected_value: Mapped[Any] = mapped_column(JSON, nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    priority: Mapped[RequirementPriority] = mapped_column(
        SQLAlchemyEnum(
            RequirementPriority,
            name="requirement_priority",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        default=RequirementPriority.mandatory,
        server_default=RequirementPriority.mandatory.value,
        nullable=False,
    )
    weight: Mapped[float] = mapped_column(Numeric(5, 2), default=1.0, nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    verification_state: Mapped[RequirementVerificationState] = mapped_column(
        SQLAlchemyEnum(
            RequirementVerificationState,
            name="requirement_verification_state",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        default=RequirementVerificationState.pending,
        server_default=RequirementVerificationState.pending.value,
        nullable=False,
    )
