"""Tenant-scoped metadata for untrusted uploaded documents."""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_values

if TYPE_CHECKING:
    from app.models.quotation import Quotation


class DocumentParseStatus(StrEnum):
    """Lifecycle of validation and text extraction for an upload."""

    uploaded = "uploaded"
    parsing = "parsing"
    parsed = "parsed"
    needs_ocr = "needs_ocr"
    failed = "failed"


class OCRStatus(StrEnum):
    """Whether OCR was needed and, if so, whether it was available."""

    not_required = "not_required"
    completed = "completed"
    unavailable = "unavailable"
    failed = "failed"


class Document(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Immutable metadata and page-aligned text for one PDF upload."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "sha256",
            name="uq_documents_organization_sha256",
        ),
        UniqueConstraint("storage_key", name="uq_documents_storage_key"),
        CheckConstraint("size_bytes > 0", name="size_bytes_positive"),
        CheckConstraint("page_count > 0", name="page_count_positive"),
        CheckConstraint("length(sha256) = 64", name="sha256_length"),
        Index(
            "ix_documents_organization_id_procurement_request_id",
            "organization_id",
            "procurement_request_id",
        ),
        Index("ix_documents_created_by", "created_by"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    procurement_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("procurement_requests.id", ondelete="CASCADE"),
        nullable=False,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(
        String(100),
        default="application/pdf",
        server_default="application/pdf",
        nullable=False,
    )
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    parse_status: Mapped[DocumentParseStatus] = mapped_column(
        SQLAlchemyEnum(
            DocumentParseStatus,
            name="document_parse_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        default=DocumentParseStatus.uploaded,
        server_default=DocumentParseStatus.uploaded.value,
        nullable=False,
    )
    parser_name: Mapped[str] = mapped_column(String(100), nullable=False)
    page_count: Mapped[int] = mapped_column(nullable=False)
    page_text: Mapped[list[dict[str, object]]] = mapped_column(JSON, default=list, nullable=False)
    ocr_status: Mapped[OCRStatus] = mapped_column(
        SQLAlchemyEnum(
            OCRStatus,
            name="document_ocr_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        default=OCRStatus.not_required,
        server_default=OCRStatus.not_required.value,
        nullable=False,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    quotations: Mapped[list[Quotation]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )
