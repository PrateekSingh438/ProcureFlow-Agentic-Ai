"""Normalized commercial, technical, and contractual quotation data."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import Date, Float, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_values

if TYPE_CHECKING:
    from app.models.document import Document
    from app.models.extracted_field import ExtractedField


class QuotationExtractionStatus(StrEnum):
    """Deterministic extraction lifecycle and review outcome."""

    pending = "pending"
    extracting = "extracting"
    completed = "completed"
    needs_review = "needs_review"
    failed = "failed"


class Quotation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A normalized view of one vendor quotation document."""

    __tablename__ = "quotations"
    __table_args__ = (
        UniqueConstraint("document_id", name="uq_quotations_document_id"),
        Index(
            "ix_quotations_organization_id_procurement_request_id",
            "organization_id",
            "procurement_request_id",
        ),
        Index("ix_quotations_vendor_id", "vendor_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    procurement_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("procurement_requests.id", ondelete="CASCADE"),
        nullable=False,
    )
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("vendors.id", ondelete="SET NULL"),
        nullable=True,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    quotation_number: Mapped[str | None] = mapped_column(String(255), nullable=True)
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    tax: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    shipping: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    discount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    delivery_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    warranty_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extraction_status: Mapped[QuotationExtractionStatus] = mapped_column(
        SQLAlchemyEnum(
            QuotationExtractionStatus,
            name="quotation_extraction_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        default=QuotationExtractionStatus.pending,
        server_default=QuotationExtractionStatus.pending.value,
        nullable=False,
    )
    extraction_confidence: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        server_default="0",
        nullable=False,
    )

    document: Mapped[Document] = relationship(back_populates="quotations")
    extracted_fields: Mapped[list[ExtractedField]] = relationship(
        back_populates="quotation",
        cascade="all, delete-orphan",
    )
