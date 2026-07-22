"""Idempotently seed the public ProcureFlow demo organization."""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = PROJECT_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.core.config import get_settings  # noqa: E402
from app.db import build_database  # noqa: E402
from app.models import (  # noqa: E402
    Organization,
    ProcurementRequest,
    Requirement,
    RequirementDataType,
    RequirementOperator,
    RequirementPriority,
    RequirementType,
    RequirementVerificationState,
    User,
    UserRole,
    Vendor,
    VendorStatus,
)
from app.security.passwords import hash_password  # noqa: E402

DEMO_ORGANIZATION_ID = UUID("00000000-0000-4000-8000-000000000001")
DEMO_USER_ID = UUID("00000000-0000-4000-8000-000000000002")
DEMO_REQUEST_ID = UUID("00000000-0000-4000-8000-000000000003")
DEMO_EMAIL = "demo@procureflow.local"
DEMO_PASSWORD = "ProcureFlowDemo!2026"


async def seed() -> bool:
    settings = get_settings()
    database = build_database(str(settings.database_url))
    try:
        async with database.session_scope() as session:
            existing = await session.scalar(select(User.id).where(User.email == DEMO_EMAIL))
            if existing is not None:
                return False

            organization = Organization(id=DEMO_ORGANIZATION_ID, name="ProcureFlow Demo")
            user = User(
                id=DEMO_USER_ID,
                organization_id=DEMO_ORGANIZATION_ID,
                name="Demo Director",
                email=DEMO_EMAIL,
                password_hash=hash_password(DEMO_PASSWORD),
                role=UserRole.director,
                is_active=True,
            )
            request = ProcurementRequest(
                id=DEMO_REQUEST_ID,
                organization_id=DEMO_ORGANIZATION_ID,
                title="Engineering laptop fleet",
                description=(
                    "Purchase 50 business laptops with at least 16 GB RAM, 512 GB SSD, "
                    "three-year warranty, and delivery within 30 days."
                ),
                category="Laptops",
                quantity=50,
                budget_amount=Decimal("75000.00"),
                budget_currency="USD",
                created_by=DEMO_USER_ID,
                submission_deadline=datetime.now(UTC) + timedelta(days=14),
                evaluation_deadline=datetime.now(UTC) + timedelta(days=21),
                scoring_weights={
                    "technical": 30,
                    "commercial": 30,
                    "delivery": 15,
                    "risk": 10,
                    "compliance": 15,
                },
            )
            session.add_all([organization, user, request])
            await session.flush()

            requirements = [
                Requirement(
                    procurement_request_id=DEMO_REQUEST_ID,
                    name="RAM",
                    description="At least 16 GB installed memory",
                    type=RequirementType.technical,
                    data_type=RequirementDataType.number,
                    operator=RequirementOperator.greater_than_or_equal,
                    expected_value=16,
                    unit="GB",
                    priority=RequirementPriority.mandatory,
                    weight=Decimal("25.00"),
                    source_text="at least 16 GB RAM",
                    verification_state=RequirementVerificationState.valid,
                ),
                Requirement(
                    procurement_request_id=DEMO_REQUEST_ID,
                    name="Warranty",
                    description="Minimum three-year hardware warranty",
                    type=RequirementType.support,
                    data_type=RequirementDataType.number,
                    operator=RequirementOperator.greater_than_or_equal,
                    expected_value=36,
                    unit="months",
                    priority=RequirementPriority.mandatory,
                    weight=Decimal("20.00"),
                    source_text="three-year warranty",
                    verification_state=RequirementVerificationState.valid,
                ),
            ]
            vendors = [
                Vendor(
                    organization_id=DEMO_ORGANIZATION_ID,
                    name="Northstar Systems",
                    registration_number="DEMO-NS-001",
                    contact_email="quotes@northstar.example",
                    status=VendorStatus.active,
                    categories=["Laptops", "IT hardware"],
                    historical_rating=4.8,
                    previous_orders_count=18,
                    delivery_success_rate=0.96,
                    dispute_count=0,
                ),
                Vendor(
                    organization_id=DEMO_ORGANIZATION_ID,
                    name="Vertex Computing",
                    registration_number="DEMO-VC-002",
                    contact_email="bids@vertex.example",
                    status=VendorStatus.active,
                    categories=["Laptops"],
                    historical_rating=4.4,
                    previous_orders_count=11,
                    delivery_success_rate=0.91,
                    dispute_count=1,
                ),
                Vendor(
                    organization_id=DEMO_ORGANIZATION_ID,
                    name="Aperture Office Tech",
                    registration_number="DEMO-AO-003",
                    contact_email="sales@aperture.example",
                    status=VendorStatus.active,
                    categories=["Laptops", "Office equipment"],
                    historical_rating=4.1,
                    previous_orders_count=7,
                    delivery_success_rate=0.88,
                    dispute_count=1,
                ),
            ]
            session.add_all([*requirements, *vendors])
        return True
    finally:
        await database.dispose()


def main() -> None:
    created = asyncio.run(seed())
    outcome = "created" if created else "already present"
    print(f"Demo tenant {outcome}. Login: {DEMO_EMAIL} / {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
