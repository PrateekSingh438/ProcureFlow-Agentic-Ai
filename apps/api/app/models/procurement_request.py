"""Procurement request aggregate root."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_values

if TYPE_CHECKING:
    from app.models.organization import Organization
    from app.models.user import User


class ProcurementStatus(StrEnum):
    """Explicit lifecycle states for a procurement request."""

    draft = "draft"
    validating = "validating"
    awaiting_documents = "awaiting_documents"
    evaluating = "evaluating"
    clarification_required = "clarification_required"
    awaiting_approval = "awaiting_approval"
    approved = "approved"
    rejected = "rejected"
    completed = "completed"
    failed = "failed"


class ProcurementRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A tenant-scoped request that moves through the evaluation workflow."""

    __tablename__ = "procurement_requests"
    __table_args__ = (
        CheckConstraint("length(trim(title)) > 0", name="title_not_blank"),
        CheckConstraint("length(trim(description)) > 0", name="description_not_blank"),
        CheckConstraint("length(trim(category)) > 0", name="category_not_blank"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("budget_amount >= 0", name="budget_amount_nonnegative"),
        CheckConstraint(
            "length(budget_currency) = 3 AND budget_currency = upper(budget_currency)",
            name="budget_currency_iso_shape",
        ),
        CheckConstraint(
            "evaluation_deadline IS NULL OR submission_deadline IS NULL "
            "OR evaluation_deadline >= submission_deadline",
            name="deadlines_ordered",
        ),
        Index("ix_procurement_requests_organization_id_status", "organization_id", "status"),
        Index(
            "ix_procurement_requests_organization_id_created_at",
            "organization_id",
            "created_at",
        ),
        Index("ix_procurement_requests_created_by", "created_by"),
        Index("ix_procurement_requests_current_workflow_id", "current_workflow_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    budget_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    budget_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[ProcurementStatus] = mapped_column(
        SQLAlchemyEnum(
            ProcurementStatus,
            name="procurement_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        default=ProcurementStatus.draft,
        server_default=ProcurementStatus.draft.value,
        nullable=False,
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    submission_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    evaluation_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    scoring_weights: Mapped[dict[str, float]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
    )
    current_workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        nullable=True,
    )

    organization: Mapped[Organization] = relationship(back_populates="procurement_requests")
    creator: Mapped[User] = relationship(
        back_populates="procurement_requests",
        foreign_keys=[created_by],
    )
