"""Phase 2 requirement extraction, validation, tenancy, and CRUD tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from app.api.requirements import get_requirement_service, router
from app.db import Base, build_database
from app.models.organization import Organization
from app.models.procurement_request import ProcurementRequest
from app.models.requirement import (
    RequirementDataType,
    RequirementOperator,
    RequirementPriority,
    RequirementType,
    RequirementVerificationState,
)
from app.models.user import User, UserRole
from app.schemas.requirements import (
    RequirementCreate,
    RequirementDraft,
    RequirementExtractionRequest,
    RequirementUpdate,
)
from app.security.dependencies import get_current_user
from app.services.requirements import (
    DuplicateRequirementError,
    ProcurementRequestNotFoundError,
    RequirementEditForbiddenError,
    RequirementExtractor,
    RequirementService,
    normalize_requirement,
    validate_requirements,
)
from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession


def requirement_payload(
    *,
    name: str = "RAM",
    expected_value: int | float = 16,
    unit: str = "GB",
) -> RequirementCreate:
    return RequirementCreate(
        name=name,
        description=f"At least {expected_value} {unit} {name}",
        type=RequirementType.technical,
        data_type=RequirementDataType.number,
        operator=RequirementOperator.greater_than_or_equal,
        expected_value=expected_value,
        unit=unit,
        priority=RequirementPriority.mandatory,
        weight=1.0,
        source_text=f"Devices must have at least {expected_value} {unit} {name}.",
    )


def draft(
    *,
    name: str,
    operator: RequirementOperator,
    expected_value: int | float,
    unit: str,
) -> RequirementDraft:
    return normalize_requirement(
        RequirementDraft(
            name=name,
            description=f"{name} constraint",
            type=(
                RequirementType.delivery
                if "delivery" in name.casefold()
                else RequirementType.technical
            ),
            data_type=RequirementDataType.number,
            operator=operator,
            expected_value=expected_value,
            unit=unit,
            priority=RequirementPriority.mandatory,
            weight=1.0,
            source_text=f"{name} constraint",
        )
    )


def test_schema_accepts_valid_requirement_and_canonicalizes_unit() -> None:
    payload = requirement_payload(unit="gigabytes")

    assert payload.unit == "GB"
    assert payload.expected_value == 16


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("operator", "starts_with"),
        ("unit", "qubits"),
        ("expected_value", {"minimum": 16}),
        ("expected_value", []),
        ("expected_value", float("inf")),
    ],
)
def test_schema_rejects_malformed_fields(field: str, value: object) -> None:
    data = requirement_payload().model_dump()
    data[field] = value

    with pytest.raises(ValidationError):
        RequirementCreate.model_validate(data)


def test_schema_rejects_operator_value_type_mismatches() -> None:
    data = requirement_payload().model_dump()
    data.update(
        data_type=RequirementDataType.boolean,
        operator=RequirementOperator.boolean_true,
        expected_value=False,
        unit=None,
    )

    with pytest.raises(ValidationError, match="expected_value=True"):
        RequirementCreate.model_validate(data)


def test_schema_rejects_empty_patch_and_empty_description() -> None:
    with pytest.raises(ValidationError, match="at least one field"):
        RequirementUpdate()
    data = requirement_payload().model_dump()
    data["description"] = "   "
    with pytest.raises(ValidationError):
        RequirementCreate.model_validate(data)
    with pytest.raises(ValidationError, match="text must not be blank"):
        RequirementExtractionRequest(text="   ")


def test_unit_normalization_makes_equivalent_memory_comparable() -> None:
    terabyte = draft(
        name="Storage",
        operator=RequirementOperator.greater_than_or_equal,
        expected_value=1,
        unit="TB",
    )
    gigabytes = draft(
        name="Storage",
        operator=RequirementOperator.greater_than_or_equal,
        expected_value=1024,
        unit="GB",
    )

    assert terabyte.unit == gigabytes.unit == "GB"
    assert terabyte.expected_value == gigabytes.expected_value == 1024


def test_validation_detects_duplicate_and_conflicting_mandatory_rules() -> None:
    maximum = draft(
        name="Delivery time",
        operator=RequirementOperator.less_than_or_equal,
        expected_value=30,
        unit="days",
    )
    minimum = draft(
        name="Delivery",
        operator=RequirementOperator.greater_than_or_equal,
        expected_value=45,
        unit="days",
    )
    result = validate_requirements([maximum, maximum.model_copy(), minimum])

    assert result.valid is False
    assert result.needs_clarification is True
    assert {issue.code for issue in result.issues} == {
        "DUPLICATE_REQUIREMENT",
        "CONTRADICTORY_REQUIREMENTS",
    }


def test_validation_marks_vague_requirement_for_clarification() -> None:
    vague = RequirementDraft(
        name="Performance",
        description="Performance should be fast",
        type=RequirementType.technical,
        data_type=RequirementDataType.string,
        operator=RequirementOperator.equals,
        expected_value="fast",
        priority=RequirementPriority.mandatory,
        weight=1.0,
        source_text="The system must be fast and user-friendly.",
    )

    result = validate_requirements([vague])

    assert result.valid is True
    assert result.needs_clarification is True
    assert result.issues[0].code == "VAGUE_REQUIREMENT"


def test_extractor_flags_delivery_contradiction() -> None:
    outcome = RequirementExtractor().extract(
        "Delivery must be within 30 days and at least 45 days."
    )

    assert len(outcome.requirements) == 2
    result = validate_requirements(outcome.requirements)
    assert result.valid is False
    assert result.issues[0].code == "CONTRADICTORY_REQUIREMENTS"


def test_extractor_flags_multiple_currencies_without_crashing() -> None:
    outcome = RequirementExtractor().extract(
        "Budget may be USD 10,000 or EUR 9,000; delivery must be within 20 days."
    )

    assert any("Multiple currencies" in warning for warning in outcome.warnings)
    result = validate_requirements(
        outcome.requirements,
        extraction_warnings=outcome.warnings,
    )
    assert result.needs_clarification is True


@pytest.mark.parametrize("malformed", [None, 7, True, {}, [], b"not-text", object()])
def test_extractor_never_raises_for_malformed_input(malformed: object) -> None:
    outcome = RequirementExtractor().extract(malformed)

    assert outcome.requirements == []
    assert outcome.warnings
    assert validate_requirements(
        outcome.requirements,
        extraction_warnings=outcome.warnings,
    ).needs_clarification


def test_mandatory_field_extraction_benchmark_exceeds_ninety_percent() -> None:
    cases = [
        (
            "Laptops must have at least 16 GB RAM and 512 GB SSD storage.",
            {("RAM", "16"), ("Storage", "512")},
        ),
        (
            "Delivery is required within 30 days with a minimum 3 year warranty.",
            {("Delivery time", "30"), ("Warranty", "1095")},
        ),
        (
            "Vendor must maintain 99.9 percent uptime and provide 24x7 support.",
            {("Uptime", "99.9"), ("24x7 support", "True")},
        ),
        (
            "The product must comply with ISO 27001 and SOC 2 Type 2.",
            {("Certification", "ISO 27001"), ("Certification", "SOC 2 TYPE 2")},
        ),
        (
            "Devices must be compatible with Windows 11.",
            {("Compatibility", "Windows 11")},
        ),
        (
            "Battery life must be at least 10 hours and weight under 2 kg.",
            {("Battery life", "0.416667"), ("Weight", "2")},
        ),
        (
            "Screen size must be at least 15 inches.",
            {("Screen size", "381")},
        ),
    ]
    expected_count = sum(len(expected) for _, expected in cases)
    matched = 0
    extractor = RequirementExtractor()
    for text, expected in cases:
        actual = {
            (item.name, str(item.expected_value))
            for item in extractor.extract(text).requirements
            if item.priority is RequirementPriority.mandatory
        }
        matched += len(expected & actual)

    accuracy = matched / expected_count
    assert accuracy >= 0.90, f"mandatory extraction accuracy was {accuracy:.1%}"


@dataclass(slots=True)
class DatabaseContext:
    session: AsyncSession
    owner: User
    request: ProcurementRequest
    same_org_evaluator: User
    other_org_user: User


@pytest_asyncio.fixture
async def database_context() -> AsyncIterator[DatabaseContext]:
    database = build_database("sqlite+aiosqlite:///:memory:")
    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with database.session_factory() as session:
        organization = Organization(name="Acme Procurement")
        other_organization = Organization(name="Other Tenant")
        session.add_all([organization, other_organization])
        await session.flush()
        owner = User(
            name="Owner",
            email="owner@example.com",
            password_hash="unused",
            role=UserRole.requester,
            organization_id=organization.id,
        )
        evaluator = User(
            name="Evaluator",
            email="eval@example.com",
            password_hash="unused",
            role=UserRole.evaluator,
            organization_id=organization.id,
        )
        outsider = User(
            name="Outsider",
            email="outside@example.com",
            password_hash="unused",
            role=UserRole.admin,
            organization_id=other_organization.id,
        )
        session.add_all([owner, evaluator, outsider])
        await session.flush()
        procurement_request = ProcurementRequest(
            organization_id=organization.id,
            title="Fleet laptops",
            description=(
                "Laptops must have at least 16 GB RAM, 512 GB storage, "
                "and delivery within 30 days."
            ),
            category="IT hardware",
            quantity=100,
            budget_amount=Decimal("125000.00"),
            budget_currency="USD",
            created_by=owner.id,
            scoring_weights={},
        )
        session.add(procurement_request)
        await session.commit()
        yield DatabaseContext(session, owner, procurement_request, evaluator, outsider)

    await database.dispose()


@pytest.mark.asyncio
async def test_manual_crud_persists_and_duplicate_is_rejected(
    database_context: DatabaseContext,
) -> None:
    service = RequirementService(database_context.session)
    created = await service.create(
        database_context.request.id,
        requirement_payload(),
        database_context.owner,
    )
    assert created.verification_state is RequirementVerificationState.valid

    with pytest.raises(DuplicateRequirementError):
        await service.create(
            database_context.request.id,
            requirement_payload(),
            database_context.owner,
        )

    updated = await service.update(
        database_context.request.id,
        created.id,
        RequirementUpdate(expected_value=32),
        database_context.owner,
    )
    assert updated.expected_value == 32
    persisted = await service.list(database_context.request.id, database_context.owner)
    assert persisted[0].expected_value == 32

    await service.delete(database_context.request.id, created.id, database_context.owner)
    assert await service.list(database_context.request.id, database_context.owner) == []


@pytest.mark.asyncio
async def test_service_enforces_edit_permission_and_organization_isolation(
    database_context: DatabaseContext,
) -> None:
    service = RequirementService(database_context.session)

    with pytest.raises(RequirementEditForbiddenError):
        await service.create(
            database_context.request.id,
            requirement_payload(),
            database_context.same_org_evaluator,
        )
    with pytest.raises(ProcurementRequestNotFoundError):
        await service.list(database_context.request.id, database_context.other_org_user)


@pytest.mark.asyncio
async def test_impossible_numeric_rule_persists_as_invalid_for_manual_correction(
    database_context: DatabaseContext,
) -> None:
    service = RequirementService(database_context.session)
    created = await service.create(
        database_context.request.id,
        requirement_payload(name="Battery life", expected_value=-2, unit="hours"),
        database_context.owner,
    )

    assert created.verification_state is RequirementVerificationState.invalid


@pytest.mark.asyncio
async def test_extraction_endpoint_persists_and_manual_patch_round_trips(
    database_context: DatabaseContext,
) -> None:
    service = RequirementService(database_context.session)
    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_current_user] = lambda: database_context.owner
    application.dependency_overrides[get_requirement_service] = lambda: service
    transport = httpx.ASGITransport(app=application)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        extraction = await client.post(
            f"/api/v1/procurement-requests/{database_context.request.id}/requirements/extract",
            json={"replace_existing": True},
        )
        assert extraction.status_code == 200
        body = extraction.json()
        assert body["validation"]["valid"] is True
        assert {item["name"] for item in body["items"]} >= {
            "RAM",
            "Storage",
            "Delivery time",
        }

        requirement_id = body["items"][0]["id"]
        patched = await client.patch(
            f"/api/v1/procurement-requests/{database_context.request.id}"
            f"/requirements/{requirement_id}",
            json={"weight": 3.0},
        )
        assert patched.status_code == 200
        assert patched.json()["weight"] == 3.0

        invalid = await client.post(
            f"/api/v1/procurement-requests/{database_context.request.id}/requirements",
            json={**requirement_payload(name="CPU").model_dump(mode="json"), "operator": "invalid"},
        )
        assert invalid.status_code == 422
