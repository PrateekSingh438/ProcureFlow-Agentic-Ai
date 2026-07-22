"""Authenticated user model and authorization roles."""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import enum_values

if TYPE_CHECKING:
    from app.models.organization import Organization
    from app.models.procurement_request import ProcurementRequest


class UserRole(StrEnum):
    """Roles ordered by business responsibility, not implicit privilege."""

    requester = "requester"
    evaluator = "evaluator"
    manager = "manager"
    director = "director"
    admin = "admin"


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A login identity belonging to exactly one organization."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        Index("ix_users_organization_id_role", "organization_id", "role"),
        Index("ix_users_organization_id_is_active", "organization_id", "is_active"),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SQLAlchemyEnum(
            UserRole,
            name="user_role",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        default=UserRole.requester,
        server_default=UserRole.requester.value,
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="true",
        nullable=False,
    )

    organization: Mapped[Organization] = relationship(back_populates="users")
    procurement_requests: Mapped[list[ProcurementRequest]] = relationship(
        back_populates="creator",
        foreign_keys="ProcurementRequest.created_by",
    )
