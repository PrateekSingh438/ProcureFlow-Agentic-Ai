"""Create organizations, users, and procurement requests.

Revision ID: 20260721_0001
Revises:
Create Date: 2026-07-21
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260721_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    user_role = sa.Enum(
        "requester",
        "evaluator",
        "manager",
        "director",
        "admin",
        name="user_role",
        native_enum=False,
        create_constraint=True,
    )
    procurement_status = sa.Enum(
        "draft",
        "validating",
        "awaiting_documents",
        "evaluating",
        "clarification_required",
        "awaiting_approval",
        "approved",
        "rejected",
        "completed",
        "failed",
        name="procurement_status",
        native_enum=False,
        create_constraint=True,
    )

    op.create_table(
        "organizations",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_organizations_name_not_blank"),
        sa.PrimaryKeyConstraint("id", name="pk_organizations"),
    )
    op.create_index("ix_organizations_name", "organizations", ["name"])

    op.create_table(
        "users",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", user_role, server_default="requester", nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_users_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index(
        "ix_users_organization_id_is_active",
        "users",
        ["organization_id", "is_active"],
    )
    op.create_index(
        "ix_users_organization_id_role",
        "users",
        ["organization_id", "role"],
    )

    op.create_table(
        "procurement_requests",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("budget_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("budget_currency", sa.String(length=3), nullable=False),
        sa.Column("status", procurement_status, server_default="draft", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("submission_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evaluation_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scoring_weights", sa.JSON(), nullable=False),
        sa.Column("current_workflow_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "budget_amount >= 0",
            name="ck_procurement_requests_budget_amount_nonnegative",
        ),
        sa.CheckConstraint(
            "length(budget_currency) = 3 AND budget_currency = upper(budget_currency)",
            name="ck_procurement_requests_budget_currency_iso_shape",
        ),
        sa.CheckConstraint(
            "length(trim(category)) > 0",
            name="ck_procurement_requests_category_not_blank",
        ),
        sa.CheckConstraint(
            "evaluation_deadline IS NULL OR submission_deadline IS NULL "
            "OR evaluation_deadline >= submission_deadline",
            name="ck_procurement_requests_deadlines_ordered",
        ),
        sa.CheckConstraint(
            "length(trim(description)) > 0",
            name="ck_procurement_requests_description_not_blank",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_procurement_requests_quantity_positive"),
        sa.CheckConstraint(
            "length(trim(title)) > 0",
            name="ck_procurement_requests_title_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_procurement_requests_created_by_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_procurement_requests_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_procurement_requests"),
    )
    op.create_index(
        "ix_procurement_requests_created_by", "procurement_requests", ["created_by"]
    )
    op.create_index(
        "ix_procurement_requests_current_workflow_id",
        "procurement_requests",
        ["current_workflow_id"],
    )
    op.create_index(
        "ix_procurement_requests_organization_id_created_at",
        "procurement_requests",
        ["organization_id", "created_at"],
    )
    op.create_index(
        "ix_procurement_requests_organization_id_status",
        "procurement_requests",
        ["organization_id", "status"],
    )


def downgrade() -> None:
    op.drop_table("procurement_requests")
    op.drop_table("users")
    op.drop_table("organizations")
