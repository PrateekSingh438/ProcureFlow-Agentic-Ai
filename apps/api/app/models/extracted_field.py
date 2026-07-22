"""Evidence attached to every normalized quotation field."""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UUIDPrimaryKeyMixin
from app.models.types import enum_values

if TYPE_CHECKING:
    from app.models.quotation import Quotation


class VerificationState(StrEnum):
    """Whether a claim is directly supported and safe to use."""

    verified = "verified"
    inferred = "inferred"
    disputed = "disputed"
    missing = "missing"
    low_confidence = "low_confidence"


class ExtractionMethod(StrEnum):
    """Origin of an extracted value."""

    deterministic_text = "deterministic_text"
    deterministic_ocr = "deterministic_ocr"
    calculated = "calculated"
    missing = "missing"


class ExtractedField(UUIDPrimaryKeyMixin, Base):
    """One normalized claim with page-level evidence or an explicit missing state."""

    __tablename__ = "extracted_fields"
    __table_args__ = (
        UniqueConstraint("quotation_id", "field_name", name="uq_extracted_fields_quote_field"),
        Index("ix_extracted_fields_source_document_id", "source_document_id"),
        Index("ix_extracted_fields_verification_state", "verification_state"),
    )

    quotation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("quotations.id", ondelete="CASCADE"),
        nullable=False,
    )
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
    normalized_value: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    raw_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(50), nullable=True)
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    verification_state: Mapped[VerificationState] = mapped_column(
        SQLAlchemyEnum(
            VerificationState,
            name="verification_state",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=False,
    )
    extraction_method: Mapped[ExtractionMethod] = mapped_column(
        SQLAlchemyEnum(
            ExtractionMethod,
            name="extraction_method",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=False,
    )

    quotation: Mapped[Quotation] = relationship(back_populates="extracted_fields")
