"""Vendor, evaluation, and clarification persistence models."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_values


class VendorStatus(StrEnum):
    active = "active"
    suspended = "suspended"
    blocked = "blocked"


class ClarificationStatus(StrEnum):
    draft = "draft"
    awaiting_approval = "awaiting_approval"
    sent = "sent"
    responded = "responded"
    expired = "expired"
    unresolved = "unresolved"


class Vendor(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "vendors"
    __table_args__ = (
        Index("ix_vendors_organization_name", "organization_id", "name", unique=True),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    registration_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contact_email: Mapped[str] = mapped_column(String(320), nullable=False)
    status: Mapped[VendorStatus] = mapped_column(
        SQLAlchemyEnum(
            VendorStatus,
            name="vendor_status",
            native_enum=False,
            create_constraint=True,
            values_callable=enum_values,
        ),
        default=VendorStatus.active,
        server_default=VendorStatus.active.value,
        nullable=False,
    )
    categories: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    historical_rating: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    previous_orders_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    delivery_success_rate: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    dispute_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class VendorEvaluation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "vendor_evaluations"
    __table_args__ = (
        Index(
            "ix_vendor_evaluations_request_vendor",
            "procurement_request_id",
            "vendor_id",
            unique=True,
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    procurement_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("procurement_requests.id", ondelete="CASCADE"), nullable=False
    )
    vendor_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vendors.id", ondelete="CASCADE"), nullable=False
    )
    technical_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    commercial_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    delivery_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    risk_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    compliance_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    final_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    disqualified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mandatory_requirements_passed: Mapped[list[str]] = mapped_column(JSON, default=list)
    mandatory_requirements_failed: Mapped[list[str]] = mapped_column(JSON, default=list)
    missing_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    disputed_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ClarificationRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "clarification_requests"
    __table_args__ = (
        Index("ix_clarifications_request_status", "procurement_request_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    procurement_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("procurement_requests.id", ondelete="CASCADE"), nullable=False
    )
    vendor_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vendors.id", ondelete="CASCADE"), nullable=False
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    related_field: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[ClarificationStatus] = mapped_column(
        SQLAlchemyEnum(
            ClarificationStatus,
            name="clarification_status",
            native_enum=False,
            create_constraint=True,
            values_callable=enum_values,
        ),
        default=ClarificationStatus.draft,
        server_default=ClarificationStatus.draft.value,
        nullable=False,
    )
    response: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
