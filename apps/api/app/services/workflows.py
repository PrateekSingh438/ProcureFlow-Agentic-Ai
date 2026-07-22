"""Durable, bounded procurement workflow orchestration.

The service deliberately keeps orchestration state JSON-safe and commits after
every node. A new worker can therefore reconstruct the next action from SQL
without relying on process memory.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import uuid
from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from time import monotonic
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utc_now
from app.models.extracted_field import ExtractedField, VerificationState
from app.models.procurement_request import ProcurementRequest, ProcurementStatus
from app.models.quotation import Quotation, QuotationExtractionStatus
from app.models.requirement import (
    Requirement,
    RequirementDataType,
    RequirementOperator,
    RequirementPriority,
    RequirementType,
)
from app.models.user import User, UserRole
from app.models.vendor import (
    ClarificationRequest,
    ClarificationStatus,
    Vendor,
    VendorEvaluation,
    VendorStatus,
)
from app.models.workflow import (
    AuditEvent,
    WorkflowCheckpoint,
    WorkflowRun,
    WorkflowStatus,
)
from app.schemas.workflow import WorkflowStartRequest
from app.workflow.conflicts import detect_conflicts, generate_clarifications
from app.workflow.evaluation import evaluate_vendors
from app.workflow.scoring import ScoreResult, build_recommendation, calculate_score, rank_vendors
from app.workflow.state import (
    ProcurementGraphState,
    WorkflowStateError,
    canonical_json,
    create_initial_state,
    state_hash,
    validate_state,
)

ZERO_HASH = "0" * 64
TERMINAL_STATUSES = frozenset(
    {
        WorkflowStatus.approved,
        WorkflowStatus.rejected,
        WorkflowStatus.completed,
        WorkflowStatus.failed,
        WorkflowStatus.cancelled,
    }
)


class WorkflowError(ValueError):
    """Base class for safe workflow API failures."""


class WorkflowNotFoundError(WorkflowError):
    """The tenant-scoped workflow or request does not exist."""


class WorkflowConflictError(WorkflowError):
    """The requested transition conflicts with durable workflow state."""


class WorkflowPermissionError(WorkflowError):
    """The caller does not have the role needed for the transition."""


def _audit_material(
    *,
    event_id: uuid.UUID,
    organization_id: uuid.UUID,
    workflow_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    event_type: str,
    node_name: str | None,
    tool_name: str | None,
    input_payload: dict[str, Any],
    output_summary: dict[str, Any],
    status: str,
    duration_ms: int,
    retry_count: int,
    previous_hash: str,
    created_at: datetime,
) -> dict[str, Any]:
    return {
        "id": str(event_id),
        "organization_id": str(organization_id),
        "workflow_id": str(workflow_id) if workflow_id else None,
        "user_id": str(user_id) if user_id else None,
        "event_type": event_type,
        "node_name": node_name,
        "tool_name": tool_name,
        "input_payload": input_payload,
        "output_summary": output_summary,
        "status": status,
        "duration_ms": duration_ms,
        "retry_count": retry_count,
        "previous_hash": previous_hash,
        "created_at": created_at.astimezone(UTC).isoformat(),
    }


async def append_audit_event(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    workflow_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    event_type: str,
    status: str,
    node_name: str | None = None,
    tool_name: str | None = None,
    input_payload: dict[str, Any] | None = None,
    output_summary: dict[str, Any] | None = None,
    duration_ms: int = 0,
    retry_count: int = 0,
) -> AuditEvent:
    """Append a tamper-evident event to an organization's workflow chain."""

    last_statement = (
        select(AuditEvent)
        .where(
            AuditEvent.organization_id == organization_id,
            AuditEvent.workflow_id == workflow_id,
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(1)
        .with_for_update()
    )
    previous = await session.scalar(last_statement)
    previous_hash = previous.event_hash if previous is not None else ZERO_HASH
    event_id = uuid.uuid4()
    created_at = utc_now()
    safe_input = input_payload or {}
    safe_output = output_summary or {}
    material = _audit_material(
        event_id=event_id,
        organization_id=organization_id,
        workflow_id=workflow_id,
        user_id=user_id,
        event_type=event_type,
        node_name=node_name,
        tool_name=tool_name,
        input_payload=safe_input,
        output_summary=safe_output,
        status=status,
        duration_ms=duration_ms,
        retry_count=retry_count,
        previous_hash=previous_hash,
        created_at=created_at,
    )
    event_hash = hashlib.sha256(canonical_json(material).encode("utf-8")).hexdigest()
    event = AuditEvent(
        id=event_id,
        organization_id=organization_id,
        workflow_id=workflow_id,
        user_id=user_id,
        event_type=event_type,
        node_name=node_name,
        tool_name=tool_name,
        input_payload=safe_input,
        output_summary=safe_output,
        status=status,
        duration_ms=duration_ms,
        retry_count=retry_count,
        previous_hash=previous_hash,
        event_hash=event_hash,
        created_at=created_at,
    )
    session.add(event)
    await session.flush()
    return event


async def verify_audit_chain(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    workflow_id: uuid.UUID,
) -> bool:
    statement = (
        select(AuditEvent)
        .where(
            AuditEvent.organization_id == organization_id,
            AuditEvent.workflow_id == workflow_id,
        )
        .order_by(AuditEvent.created_at, AuditEvent.id)
    )
    events = list((await session.scalars(statement)).all())
    previous_hash = ZERO_HASH
    for event in events:
        material = _audit_material(
            event_id=event.id,
            organization_id=event.organization_id,
            workflow_id=event.workflow_id,
            user_id=event.user_id,
            event_type=event.event_type,
            node_name=event.node_name,
            tool_name=event.tool_name,
            input_payload=event.input_payload,
            output_summary=event.output_summary,
            status=event.status,
            duration_ms=event.duration_ms,
            retry_count=event.retry_count,
            previous_hash=event.previous_hash,
            created_at=_aware_utc(event.created_at),
        )
        calculated = hashlib.sha256(canonical_json(material).encode("utf-8")).hexdigest()
        if event.previous_hash != previous_hash or event.event_hash != calculated:
            return False
        previous_hash = event.event_hash
    return True


def _aware_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _bounded_score(value: Decimal | float | int) -> Decimal:
    return max(Decimal("0"), min(Decimal("100"), Decimal(str(value)))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _dimension_score(
    totals: dict[RequirementType, Decimal],
    passed: dict[RequirementType, Decimal],
    types: set[RequirementType],
    fallback: Decimal,
) -> Decimal:
    total_weight = sum((totals[item] for item in types), Decimal("0"))
    passed_weight = sum((passed[item] for item in types), Decimal("0"))
    return _bounded_score(
        (passed_weight * 100 / total_weight) if total_weight else fallback
    )


def _trusted_input_digest(
    procurement_request: ProcurementRequest,
    requirements: list[dict[str, Any]],
    vendors: list[dict[str, Any]],
    quotations: dict[str, dict[str, Any]],
    quotation_ids: list[str],
) -> str:
    return state_hash(
        {
            "request": {
                "id": str(procurement_request.id),
                "organization_id": str(procurement_request.organization_id),
                "created_by": str(procurement_request.created_by),
                "title": procurement_request.title,
                "description": procurement_request.description,
                "category": procurement_request.category,
                "quantity": procurement_request.quantity,
                "budget_amount": str(Decimal(procurement_request.budget_amount)),
                "budget_currency": procurement_request.budget_currency,
                "submission_deadline": (
                    procurement_request.submission_deadline.isoformat()
                    if procurement_request.submission_deadline is not None
                    else None
                ),
                "evaluation_deadline": (
                    procurement_request.evaluation_deadline.isoformat()
                    if procurement_request.evaluation_deadline is not None
                    else None
                ),
                "scoring_weights": procurement_request.scoring_weights,
            },
            "requirements": requirements,
            "vendors": vendors,
            "quotations": quotations,
            "quotation_ids": quotation_ids,
        }
    )


def _requirement_field(requirement: Requirement) -> str | None:
    """Map a structured requirement to a quotation claim without fuzzy trust."""

    material = f"{requirement.name} {requirement.description}".casefold()
    if "deliver" in material or "lead time" in material:
        return "delivery_days"
    if "warranty" in material:
        return "warranty_months"
    if "payment" in material:
        return "payment_terms"
    if "price" in material or "cost" in material or "budget" in material:
        return "total"
    if requirement.type in {
        RequirementType.technical,
        RequirementType.compliance,
        RequirementType.support,
    }:
        return "technical_specifications"
    return None


def _expected_number(requirement: Requirement, field_name: str) -> Decimal | None:
    try:
        value = Decimal(str(requirement.expected_value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    unit = (requirement.unit or "").casefold()
    if field_name == "delivery_days":
        value *= {
            "hours": Decimal("0.0416666667"),
            "weeks": Decimal("7"),
            "months": Decimal("30"),
        }.get(unit, Decimal("1"))
    elif field_name == "warranty_months":
        value *= {
            "days": Decimal("0.0328767"),
            "weeks": Decimal("0.230137"),
            "years": Decimal("12"),
        }.get(unit, Decimal("1"))
    return value


def _compare_numbers(actual: Decimal, expected: Decimal, operator: RequirementOperator) -> bool:
    if operator is RequirementOperator.equals:
        return actual == expected
    if operator is RequirementOperator.not_equals:
        return actual != expected
    if operator is RequirementOperator.greater_than:
        return actual > expected
    if operator is RequirementOperator.greater_than_or_equal:
        return actual >= expected
    if operator is RequirementOperator.less_than:
        return actual < expected
    if operator is RequirementOperator.less_than_or_equal:
        return actual <= expected
    return False


def _contextual_specification_number(
    requirement: Requirement,
    specification: str,
) -> Decimal | None:
    """Read only a number adjacent to this requirement's name and unit.

    Requiring local context prevents an unrelated value such as a 512 GB SSD
    from satisfying a 32 GB RAM rule.
    """

    unit = (requirement.unit or "").strip()
    if not unit:
        return None
    name_pattern = r"\s+".join(re.escape(part) for part in requirement.name.split())
    unit_pattern = re.escape(unit)
    number = r"(?P<number>\d+(?:\.\d+)?)"
    patterns = (
        rf"{number}\s*(?P<unit>{unit_pattern})\s*(?:of\s+)?{name_pattern}\b",
        rf"\b{name_pattern}\b[^\d]{{0,32}}{number}\s*(?P<unit>{unit_pattern})\b",
    )
    for pattern in patterns:
        match = re.search(pattern, specification, re.IGNORECASE)
        if match is not None:
            return Decimal(match.group("number"))
    return None


def _requirement_satisfied(
    requirement: Requirement,
    *,
    field_name: str,
    value: Any,
) -> bool:
    """Apply the persisted deterministic operator to one trusted claim."""

    operator = requirement.operator
    if (
        field_name == "technical_specifications"
        and requirement.data_type == RequirementDataType.number
    ):
        actual_number = _contextual_specification_number(requirement, str(value))
        expected_number = _expected_number(requirement, field_name)
        return bool(
            actual_number is not None
            and expected_number is not None
            and _compare_numbers(actual_number, expected_number, operator)
        )
    if field_name in {"delivery_days", "warranty_months", "total"}:
        expected = _expected_number(requirement, field_name)
        try:
            actual = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return False
        if expected is None:
            return False
        return _compare_numbers(actual, expected, operator)

    actual_text = str(value).casefold()
    expected_values = (
        requirement.expected_value
        if isinstance(requirement.expected_value, list)
        else [requirement.expected_value]
    )
    expected_text = [str(item).casefold() for item in expected_values]
    if operator is RequirementOperator.contains:
        return all(item in actual_text for item in expected_text)
    if operator is RequirementOperator.one_of:
        return any(item in actual_text for item in expected_text)
    if operator is RequirementOperator.not_equals:
        return all(actual_text != item for item in expected_text)
    if operator is RequirementOperator.boolean_true:
        return actual_text in {"true", "yes", "included", "available"}
    if operator is RequirementOperator.boolean_false:
        return actual_text in {"false", "no", "excluded", "unavailable"}
    return any(actual_text == item for item in expected_text)


class ProcurementWorkflowService:
    """State-machine facade backed only by tenant-scoped SQL rows."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, workflow_id: uuid.UUID, organization_id: uuid.UUID) -> WorkflowRun:
        statement = select(WorkflowRun).where(
            WorkflowRun.id == workflow_id,
            WorkflowRun.organization_id == organization_id,
        )
        workflow = await self._session.scalar(statement)
        if workflow is None:
            raise WorkflowNotFoundError("Workflow not found")
        return workflow

    async def list_for_request(
        self,
        request_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> list[WorkflowRun]:
        statement = (
            select(WorkflowRun)
            .where(
                WorkflowRun.procurement_request_id == request_id,
                WorkflowRun.organization_id == organization_id,
            )
            .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        )
        return list((await self._session.scalars(statement)).all())

    async def _reconstruct_inputs(
        self,
        procurement_request: ProcurementRequest,
        payload: WorkflowStartRequest,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]], list[str]]:
        """Build evaluation inputs exclusively from tenant-owned persisted rows.

        Every completed/review quotation must be submitted.  This prevents a
        caller from cherry-picking a favorable subset.  If a vendor has uploaded
        multiple versions, the newest row is the canonical evaluation source.
        """

        quotation_statement = (
            select(Quotation)
            .where(
                Quotation.organization_id == procurement_request.organization_id,
                Quotation.procurement_request_id == procurement_request.id,
                Quotation.vendor_id.is_not(None),
                Quotation.extraction_status.in_(
                    (
                        QuotationExtractionStatus.completed,
                        QuotationExtractionStatus.needs_review,
                    )
                ),
            )
            .order_by(
                Quotation.vendor_id,
                Quotation.created_at.desc(),
                Quotation.id.desc(),
            )
        )
        quotations = list((await self._session.scalars(quotation_statement)).all())
        expected_quotation_ids = {item.id for item in quotations}
        if set(payload.quotation_ids) != expected_quotation_ids:
            raise WorkflowConflictError(
                "quotation_ids must match all eligible tenant-owned quotations"
            )
        if not quotations:
            raise WorkflowConflictError("No eligible tenant-owned quotations are available")

        expected_vendor_ids = {
            item.vendor_id for item in quotations if item.vendor_id is not None
        }
        if set(payload.vendor_ids) != expected_vendor_ids:
            raise WorkflowConflictError(
                "vendor_ids must match the vendors bound to eligible quotations"
            )
        vendor_statement = select(Vendor).where(
            Vendor.organization_id == procurement_request.organization_id,
            Vendor.id.in_(expected_vendor_ids),
        )
        vendors = list((await self._session.scalars(vendor_statement)).all())
        vendors_by_id = {item.id: item for item in vendors}
        if set(vendors_by_id) != expected_vendor_ids:
            raise WorkflowConflictError("A quotation has an invalid tenant vendor binding")

        canonical_by_vendor: dict[uuid.UUID, Quotation] = {}
        for quotation in quotations:
            assert quotation.vendor_id is not None
            canonical_by_vendor.setdefault(quotation.vendor_id, quotation)
        canonical_quotations = list(canonical_by_vendor.values())
        canonical_ids = [item.id for item in canonical_quotations]

        fields = list(
            (
                await self._session.scalars(
                    select(ExtractedField).where(
                        ExtractedField.quotation_id.in_(canonical_ids)
                    )
                )
            ).all()
        )
        fields_by_quotation: defaultdict[uuid.UUID, list[ExtractedField]] = defaultdict(list)
        for field in fields:
            fields_by_quotation[field.quotation_id].append(field)
        requirements = list(
            (
                await self._session.scalars(
                    select(Requirement)
                    .where(Requirement.procurement_request_id == procurement_request.id)
                    .order_by(Requirement.created_at, Requirement.id)
                )
            ).all()
        )
        trusted_requirements = [
            {
                "id": str(item.id),
                "name": item.name,
                "description": item.description,
                "type": item.type.value,
                "data_type": item.data_type.value,
                "operator": item.operator.value,
                "expected_value": item.expected_value,
                "unit": item.unit,
                "priority": item.priority.value,
                "weight": float(item.weight),
                "verification_state": item.verification_state.value,
            }
            for item in requirements
        ]

        comparable_totals = [
            Decimal(item.total)
            for item in canonical_quotations
            if item.total is not None
            and item.currency == procurement_request.budget_currency
            and Decimal(item.total) > 0
        ]
        minimum_total = min(comparable_totals) if comparable_totals else None
        trusted_vendors: list[dict[str, Any]] = []
        trusted_quotations: dict[str, dict[str, Any]] = {}
        for quotation in canonical_quotations:
            assert quotation.vendor_id is not None
            vendor = vendors_by_id[quotation.vendor_id]
            quote_fields = fields_by_quotation[quotation.id]
            fields_by_name = {item.field_name: item for item in quote_fields}
            evidence = [
                {
                    "quotation_id": str(quotation.id),
                    "document_id": str(item.source_document_id),
                    "field": item.field_name,
                    "value": item.normalized_value,
                    "page": item.source_page,
                    "excerpt": item.source_excerpt or item.raw_value,
                    "confidence": item.confidence,
                    "verification_state": item.verification_state.value,
                }
                for item in sorted(quote_fields, key=lambda row: (row.field_name, row.id))
                if item.verification_state
                not in {VerificationState.missing, VerificationState.disputed}
            ]
            missing_fields = {
                item.field_name
                for item in quote_fields
                if item.verification_state == VerificationState.missing
            }
            disputed_fields = {
                item.field_name
                for item in quote_fields
                if item.verification_state
                in {VerificationState.disputed, VerificationState.low_confidence}
            }
            mandatory_passes: list[str] = []
            mandatory_failures: list[str] = []
            dimension_totals: defaultdict[RequirementType, Decimal] = defaultdict(Decimal)
            dimension_passed: defaultdict[RequirementType, Decimal] = defaultdict(Decimal)
            for requirement in requirements:
                weight = Decimal(str(requirement.weight or 1))
                dimension_totals[requirement.type] += weight
                field_name = _requirement_field(requirement)
                matched_field = fields_by_name.get(field_name) if field_name else None
                value: Any = None
                if matched_field is not None and matched_field.verification_state in {
                    VerificationState.verified,
                    VerificationState.inferred,
                }:
                    value = matched_field.normalized_value
                if field_name and value is None and hasattr(quotation, field_name):
                    value = getattr(quotation, field_name)
                passed = bool(
                    field_name
                    and value is not None
                    and _requirement_satisfied(
                        requirement,
                        field_name=field_name,
                        value=value,
                    )
                )
                label = f"{requirement.name} ({requirement.id})"
                if passed:
                    dimension_passed[requirement.type] += weight
                    if requirement.priority == RequirementPriority.mandatory:
                        mandatory_passes.append(label)
                elif requirement.priority == RequirementPriority.mandatory:
                    mandatory_failures.append(label)
                    if field_name:
                        if matched_field is not None and matched_field.verification_state in {
                            VerificationState.disputed,
                            VerificationState.low_confidence,
                        }:
                            disputed_fields.add(field_name)
                        else:
                            missing_fields.add(field_name)

            if vendor.status != VendorStatus.active:
                mandatory_failures.append(f"vendor_status:{vendor.status.value}")
            if quotation.total is None or Decimal(quotation.total) <= 0:
                mandatory_failures.append("quotation_total")
                missing_fields.add("total")
            if quotation.currency is None:
                mandatory_failures.append("quotation_currency")
                missing_fields.add("currency")
            if quotation.expiry_date is not None and quotation.expiry_date < utc_now().date():
                mandatory_failures.append("quotation_expired")

            confidence_score = Decimal(str(quotation.extraction_confidence)) * 100
            technical_score = _dimension_score(
                dimension_totals,
                dimension_passed,
                {RequirementType.technical, RequirementType.support},
                confidence_score,
            )
            compliance_score = _dimension_score(
                dimension_totals,
                dimension_passed,
                {RequirementType.compliance, RequirementType.contractual},
                Decimal("100") if vendor.status == VendorStatus.active else Decimal("0"),
            )
            if quotation.total is not None and minimum_total is not None:
                commercial_score = _bounded_score(
                    minimum_total * 100 / Decimal(quotation.total)
                )
            else:
                commercial_score = Decimal("0.00")
            delivery_targets = [
                target
                for item in requirements
                if _requirement_field(item) == "delivery_days"
                if (target := _expected_number(item, "delivery_days")) is not None
            ]
            delivery_target = min(delivery_targets, default=Decimal("30"))
            if quotation.delivery_days is None:
                delivery_score = Decimal("0.00")
            else:
                actual_delivery = Decimal(quotation.delivery_days)
                delivery_score = _bounded_score(
                    Decimal("100")
                    if actual_delivery <= delivery_target
                    else delivery_target * 100 / actual_delivery
                )
            rating = Decimal(str(vendor.historical_rating))
            rating_score = rating * 20 if rating <= 5 else rating
            delivery_history = Decimal(str(vendor.delivery_success_rate))
            if delivery_history <= 1:
                delivery_history *= 100
            risk_score = _bounded_score(
                confidence_score * Decimal("0.45")
                + _bounded_score(delivery_history) * Decimal("0.30")
                + _bounded_score(rating_score) * Decimal("0.20")
                + Decimal("5")
                - Decimal(vendor.dispute_count) * 10
            )
            currency_comparable = (
                quotation.currency == procurement_request.budget_currency
            )
            vendor_input: dict[str, Any] = {
                "vendor_id": str(vendor.id),
                "vendor_name": vendor.name,
                "technical_score": float(technical_score),
                "commercial_score": float(commercial_score),
                "delivery_score": float(delivery_score),
                "risk_score": float(risk_score),
                "compliance_score": float(compliance_score),
                "mandatory_passes": sorted(set(mandatory_passes)),
                "mandatory_failures": sorted(set(mandatory_failures)),
                "missing_fields": sorted(missing_fields),
                "disputed_fields": sorted(disputed_fields),
                "evidence": evidence,
                "currency_comparable": currency_comparable,
                "quotation_id": str(quotation.id),
                "amount": str(Decimal(quotation.total)) if quotation.total is not None else None,
                "currency": quotation.currency,
            }
            trusted_vendors.append(vendor_input)
            trusted_quotations[str(vendor.id)] = {
                "quotation_id": str(quotation.id),
                "document_id": str(quotation.document_id),
                "amount": vendor_input["amount"],
                "currency": quotation.currency,
                "missing_fields": vendor_input["missing_fields"],
                "disputed_fields": vendor_input["disputed_fields"],
                "evidence": evidence,
            }

        return (
            trusted_requirements,
            trusted_vendors,
            trusted_quotations,
            [str(item.id) for item in quotations],
        )

    async def current_trusted_input_hash(
        self,
        procurement_request: ProcurementRequest,
        *,
        quotation_ids: list[str],
        vendor_ids: list[str],
    ) -> str:
        """Recreate the approval-bound input digest from current tenant SQL rows."""

        payload = WorkflowStartRequest.model_validate(
            {
                "idempotency_key": "approval-integrity-recheck",
                "quotation_ids": quotation_ids,
                "vendor_ids": vendor_ids,
            }
        )
        requirements, vendors, quotations, trusted_ids = await self._reconstruct_inputs(
            procurement_request, payload
        )
        weights = procurement_request.scoring_weights or None
        for vendor in vendors:
            vendor["weights"] = weights
        return _trusted_input_digest(
            procurement_request,
            requirements,
            vendors,
            quotations,
            trusted_ids,
        )

    async def start(
        self,
        *,
        request_id: uuid.UUID,
        actor: User,
        payload: WorkflowStartRequest,
    ) -> tuple[WorkflowRun, bool]:
        request_statement = select(ProcurementRequest).where(
            ProcurementRequest.id == request_id,
            ProcurementRequest.organization_id == actor.organization_id,
        ).with_for_update()
        procurement_request = await self._session.scalar(request_statement)
        if procurement_request is None:
            raise WorkflowNotFoundError("Procurement request not found")
        existing_statement = select(WorkflowRun).where(
            WorkflowRun.organization_id == actor.organization_id,
            WorkflowRun.idempotency_key == payload.idempotency_key,
        )
        existing = await self._session.scalar(existing_statement)
        if existing is not None:
            if existing.procurement_request_id != request_id:
                raise WorkflowConflictError("Idempotency key was used for another request")
            if (
                set(existing.state.get("quotation_ids", []))
                != {str(item) for item in payload.quotation_ids}
                or set(existing.state.get("vendor_ids", []))
                != {str(item) for item in payload.vendor_ids}
            ):
                raise WorkflowConflictError(
                    "Idempotency key was reused with different quotation or vendor IDs"
                )
            return existing, False
        active_workflow = await self._session.scalar(
            select(WorkflowRun).where(
                WorkflowRun.organization_id == actor.organization_id,
                WorkflowRun.procurement_request_id == request_id,
                WorkflowRun.status.not_in(tuple(TERMINAL_STATUSES)),
            )
        )
        if active_workflow is not None:
            raise WorkflowConflictError(
                "Procurement request already has a non-terminal workflow"
            )
        (
            requirements,
            vendors,
            quotations,
            quotation_ids,
        ) = await self._reconstruct_inputs(procurement_request, payload)

        workflow_id = uuid.uuid4()
        weights = procurement_request.scoring_weights or None
        for vendor in vendors:
            vendor["weights"] = weights
        state = create_initial_state(
            workflow_id=str(workflow_id),
            organization_id=str(actor.organization_id),
            procurement_request_id=str(request_id),
            user_id=str(actor.id),
            request_text=procurement_request.description,
            requirements=requirements,
            vendors=vendors,
            quotations=quotations,
            max_iterations=payload.max_iterations,
        )
        state["quotation_ids"] = quotation_ids
        state["canonical_quotation_ids"] = [
            str(item["quotation_id"]) for item in quotations.values()
        ]
        state["trusted_input_hash"] = _trusted_input_digest(
            procurement_request,
            requirements,
            vendors,
            quotations,
            quotation_ids,
        )
        workflow = WorkflowRun(
            id=workflow_id,
            organization_id=actor.organization_id,
            procurement_request_id=request_id,
            started_by=actor.id,
            status=WorkflowStatus.running,
            state=state,
            state_version=1,
            idempotency_key=payload.idempotency_key,
            cancelled=False,
        )
        self._session.add(workflow)
        procurement_request.current_workflow_id = workflow_id
        procurement_request.status = ProcurementStatus.evaluating
        await self._checkpoint(workflow, initial=True)
        await append_audit_event(
            self._session,
            organization_id=actor.organization_id,
            workflow_id=workflow.id,
            user_id=actor.id,
            event_type="workflow_started",
            node_name="initialize",
            status="completed",
            input_payload={
                "procurement_request_id": str(request_id),
                "vendor_count": len(vendors),
                "max_iterations": payload.max_iterations,
            },
            output_summary={"state_version": 1},
        )
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            existing = await self._session.scalar(existing_statement)
            if existing is not None and existing.procurement_request_id == request_id:
                return existing, False
            raise WorkflowConflictError("Could not start duplicate workflow") from exc
        return workflow, True

    async def start_and_run(
        self,
        *,
        request_id: uuid.UUID,
        actor: User,
        payload: WorkflowStartRequest,
    ) -> WorkflowRun:
        workflow, created = await self.start(request_id=request_id, actor=actor, payload=payload)
        if created:
            workflow = await self.advance(
                workflow.id,
                actor.organization_id,
                concurrency_limit=payload.concurrency_limit,
            )
        return workflow

    async def resume(
        self,
        workflow_id: uuid.UUID,
        actor: User,
        *,
        concurrency_limit: int = 4,
    ) -> WorkflowRun:
        workflow = await self.get(workflow_id, actor.organization_id)
        if workflow.status in TERMINAL_STATUSES:
            raise WorkflowConflictError(f"Cannot resume a {workflow.status.value} workflow")
        if workflow.status == WorkflowStatus.clarification_required:
            pending = await self._pending_clarification_count(workflow.id, actor.organization_id)
            if pending:
                raise WorkflowConflictError("Workflow is waiting for clarification responses")
            try:
                state = await self._load_verified_state(workflow)
            except WorkflowStateError as exc:
                return await self._fail_corrupted_checkpoint(workflow, exc)
            state["status"] = WorkflowStatus.running.value
            state["current_node"] = "detect_conflicts"
            workflow.status = WorkflowStatus.running
            workflow.state = dict(state)
            await self._checkpoint(workflow)
            await self._session.commit()
        return await self.advance(
            workflow_id,
            actor.organization_id,
            concurrency_limit=concurrency_limit,
        )

    async def advance(
        self,
        workflow_id: uuid.UUID,
        organization_id: uuid.UUID,
        *,
        concurrency_limit: int = 4,
        node_timeout_seconds: float = 30.0,
    ) -> WorkflowRun:
        workflow = await self.get(workflow_id, organization_id)
        try:
            state = await self._load_verified_state(workflow)
        except WorkflowStateError as exc:
            return await self._fail_corrupted_checkpoint(workflow, exc)

        while workflow.status == WorkflowStatus.running:
            if workflow.cancelled:
                return await self.cancel(workflow.id, organization_id, user_id=None)
            if state["iteration_count"] >= state["max_iterations"]:
                return await self.fail(
                    workflow,
                    code="iteration_limit_exceeded",
                    message="Workflow reached its configured iteration limit",
                    state=state,
                )

            node_name = state["current_node"]
            started = monotonic()
            try:
                async with asyncio.timeout(node_timeout_seconds):
                    await self._execute_node(
                        state,
                        workflow,
                        node_name=node_name,
                        concurrency_limit=concurrency_limit,
                    )
            except TimeoutError:
                return await self.fail(
                    workflow,
                    code="node_timeout",
                    message=f"Workflow node timed out: {node_name}",
                    state=state,
                )
            except Exception as exc:
                return await self.fail(
                    workflow,
                    code="node_failed",
                    message=f"Workflow node failed: {node_name}: {str(exc)[:300]}",
                    state=state,
                )

            state["iteration_count"] += 1
            workflow.status = WorkflowStatus(state["status"])
            workflow.state = dict(state)
            if workflow.status in TERMINAL_STATUSES:
                workflow.completed_at = utc_now()
            if workflow.status != WorkflowStatus.running:
                procurement_request = await self._request_for_workflow(workflow)
                procurement_request.status = _request_status(workflow.status)
            await self._checkpoint(workflow)
            await append_audit_event(
                self._session,
                organization_id=organization_id,
                workflow_id=workflow.id,
                user_id=workflow.started_by,
                event_type="workflow_node_completed",
                node_name=node_name,
                status="completed",
                output_summary={
                    "next_node": state["current_node"],
                    "workflow_status": state["status"],
                    "state_version": workflow.state_version,
                },
                duration_ms=max(0, int((monotonic() - started) * 1000)),
            )
            await self._session.commit()
            if workflow.status != WorkflowStatus.running:
                break
        return workflow

    async def _execute_node(
        self,
        state: ProcurementGraphState,
        workflow: WorkflowRun,
        *,
        node_name: str,
        concurrency_limit: int,
    ) -> None:
        if node_name == "initialize":
            state["normalized_request"] = {
                "text": " ".join(state["request_text"].split()),
                "requirement_count": len(state["requirements"]),
            }
            state["current_node"] = "evaluate_vendors"
            return
        if node_name == "evaluate_vendors":
            evaluations, failures = await evaluate_vendors(
                state["vendors"], concurrency_limit=concurrency_limit
            )
            state["vendor_evaluations"] = evaluations
            state["errors"].extend(failures)
            state["current_node"] = "detect_conflicts"
            return
        if node_name == "detect_conflicts":
            conflicts = detect_conflicts(state["extracted_quotations"])
            state["conflicts"] = conflicts
            attempts = max(
                (int(item.get("attempt", 0)) for item in state["clarification_requests"]),
                default=0,
            )
            questions = generate_clarifications(
                state["extracted_quotations"],
                conflicts,
                state["clarification_requests"],
                attempt=attempts,
                maximum_attempts=2,
            )
            if questions:
                await self._persist_clarifications(workflow, state, questions)
                state["clarification_requests"].extend(questions)
                state["status"] = WorkflowStatus.clarification_required.value
                state["current_node"] = "await_clarification"
            else:
                if conflicts:
                    state["warnings"].append(
                        {
                            "code": "unresolved_conflicts",
                            "count": len(conflicts),
                            "outcome": "insufficient_evidence",
                        }
                    )
                state["current_node"] = "rank_vendors"
            return
        if node_name == "rank_vendors":
            score_results: list[ScoreResult] = []
            for vendor in state["vendors"]:
                vendor_id = str(vendor["vendor_id"])
                evaluation = state["vendor_evaluations"].get(vendor_id, {})
                if evaluation.get("status") == "completed":
                    score_results.append(calculate_score(vendor, vendor.get("weights")))
            ranking = rank_vendors(score_results)
            recommendation = build_recommendation(ranking, score_results)
            if state["conflicts"]:
                recommendation = {
                    **recommendation,
                    "outcome": "insufficient_evidence",
                    "confidence": "low",
                    "reason": "Unresolved quotation conflicts require human review.",
                    "conflicts": state["conflicts"],
                    "approval_action": None,
                }
            await self._persist_evaluations(workflow, score_results, ranking)
            state["ranking"] = ranking
            state["recommendation"] = recommendation
            state["current_node"] = "request_approval"
            return
        if node_name == "request_approval":
            recommendation = state.get("recommendation") or {}
            if (
                recommendation.get("outcome") != "recommend_vendor"
                or not recommendation.get("approval_action")
            ):
                state["approval_required"] = False
                state["approval_status"] = "not_actionable"
                state["status"] = WorkflowStatus.completed.value
                state["completed_at"] = utc_now().isoformat()
                state["current_node"] = "finalized"
                state["warnings"].append(
                    {
                        "code": "manual_review_required",
                        "reason": recommendation.get(
                            "reason", "Recommendation evidence is insufficient"
                        ),
                    }
                )
                return
            state["approval_required"] = True
            state["approval_status"] = "pending"
            state["status"] = WorkflowStatus.awaiting_approval.value
            state["current_node"] = "await_approval"
            return
        raise WorkflowStateError(f"Unknown workflow node: {node_name}")

    async def _persist_evaluations(
        self,
        workflow: WorkflowRun,
        results: list[ScoreResult],
        ranking: list[dict[str, Any]],
    ) -> None:
        """Replace the request projection with the exact deterministic run result."""

        await self._session.execute(
            delete(VendorEvaluation).where(
                VendorEvaluation.organization_id == workflow.organization_id,
                VendorEvaluation.procurement_request_id
                == workflow.procurement_request_id,
            )
        )
        ranks = {str(item["vendor_id"]): int(item["rank"]) for item in ranking}
        for result in results:
            self._session.add(
                VendorEvaluation(
                    organization_id=workflow.organization_id,
                    procurement_request_id=workflow.procurement_request_id,
                    vendor_id=uuid.UUID(result.vendor_id),
                    technical_score=result.scores["technical"],
                    commercial_score=result.scores["commercial"],
                    delivery_score=result.scores["delivery"],
                    risk_score=result.scores["risk"],
                    compliance_score=result.scores["compliance"],
                    final_score=result.final_score,
                    rank=ranks.get(result.vendor_id),
                    disqualified=result.disqualified,
                    mandatory_requirements_passed=list(result.mandatory_passes),
                    mandatory_requirements_failed=list(result.mandatory_failures),
                    missing_fields=list(result.missing_fields),
                    disputed_fields=list(result.disputed_fields),
                    explanation={
                        "quotation_id": result.quotation_id,
                        "amount": result.amount,
                        "currency": result.currency,
                        "evidence": list(result.evidence),
                        "score_breakdown": {
                            name: float(value) for name, value in result.scores.items()
                        },
                    },
                )
            )
        await self._session.flush()

    async def _persist_clarifications(
        self,
        workflow: WorkflowRun,
        state: ProcurementGraphState,
        questions: list[dict[str, Any]],
    ) -> None:
        for question in questions:
            clarification_id = uuid.uuid4()
            question["id"] = str(clarification_id)
            self._session.add(
                ClarificationRequest(
                    id=clarification_id,
                    organization_id=workflow.organization_id,
                    procurement_request_id=workflow.procurement_request_id,
                    vendor_id=uuid.UUID(str(question["vendor_id"])),
                    question=str(question["question"]),
                    related_field=str(question["related_field"]),
                    status=ClarificationStatus.awaiting_approval,
                    attempt_count=int(question["attempt"]),
                    expires_at=utc_now() + timedelta(days=7),
                )
            )

    async def decide_clarification(
        self,
        clarification_id: uuid.UUID,
        actor: User,
        *,
        approved: bool,
        reason: str | None,
    ) -> ClarificationRequest:
        if actor.role not in {UserRole.manager, UserRole.director, UserRole.admin}:
            raise WorkflowPermissionError("Manager approval is required")
        statement = select(ClarificationRequest).where(
            ClarificationRequest.id == clarification_id,
            ClarificationRequest.organization_id == actor.organization_id,
        )
        clarification = await self._session.scalar(statement)
        if clarification is None:
            raise WorkflowNotFoundError("Clarification not found")
        if clarification.status != ClarificationStatus.awaiting_approval:
            raise WorkflowConflictError("Clarification is no longer awaiting approval")
        clarification.approved_by = actor.id
        if approved:
            clarification.status = ClarificationStatus.sent
            clarification.sent_at = utc_now()
        else:
            clarification.status = ClarificationStatus.unresolved
            clarification.response = reason
        workflow = await self._workflow_for_request(
            clarification.procurement_request_id, actor.organization_id
        )
        if workflow is not None:
            state = await self._load_verified_state(workflow)
            for item in state["clarification_requests"]:
                if item.get("id") == str(clarification.id):
                    item["status"] = clarification.status.value
                    if reason:
                        item["decision_reason"] = reason
            workflow.state = dict(state)
            await self._checkpoint(workflow)
        await append_audit_event(
            self._session,
            organization_id=actor.organization_id,
            workflow_id=workflow.id if workflow else None,
            user_id=actor.id,
            event_type="clarification_approved" if approved else "clarification_rejected",
            status="completed",
            input_payload={"clarification_id": str(clarification.id)},
            output_summary={"status": clarification.status.value},
        )
        await self._session.commit()
        return clarification

    async def mock_inbox(
        self,
        vendor_id: uuid.UUID,
        actor: User,
        *,
        demo_channel_enabled: bool,
    ) -> list[ClarificationRequest]:
        self._require_demo_vendor_channel(actor, enabled=demo_channel_enabled)
        statement = (
            select(ClarificationRequest)
            .where(
                ClarificationRequest.organization_id == actor.organization_id,
                ClarificationRequest.vendor_id == vendor_id,
                ClarificationRequest.status == ClarificationStatus.sent,
            )
            .order_by(ClarificationRequest.sent_at, ClarificationRequest.id)
        )
        return list((await self._session.scalars(statement)).all())

    async def receive_mock_clarification_response(
        self,
        clarification_id: uuid.UUID,
        actor: User,
        *,
        response: str,
        value: Any | None,
        demo_channel_enabled: bool,
    ) -> WorkflowRun:
        self._require_demo_vendor_channel(actor, enabled=demo_channel_enabled)
        statement = select(ClarificationRequest).where(
            ClarificationRequest.id == clarification_id,
            ClarificationRequest.organization_id == actor.organization_id,
        )
        clarification = await self._session.scalar(statement)
        if clarification is None:
            raise WorkflowNotFoundError("Clarification not found")
        if clarification.status != ClarificationStatus.sent:
            raise WorkflowConflictError("Clarification is not awaiting a vendor response")
        if clarification.expires_at and _aware_utc(clarification.expires_at) <= utc_now():
            clarification.status = ClarificationStatus.expired
            await self._session.commit()
            raise WorkflowConflictError("Clarification response deadline has expired")
        clarification.status = ClarificationStatus.responded
        clarification.response = response
        clarification.responded_at = utc_now()
        workflow = await self._workflow_for_request(
            clarification.procurement_request_id, actor.organization_id
        )
        if workflow is None:
            raise WorkflowNotFoundError("Workflow not found")
        state = await self._load_verified_state(workflow)
        self._apply_clarification_to_state(state, clarification, value)
        workflow.state = dict(state)
        await self._checkpoint(workflow)
        await append_audit_event(
            self._session,
            organization_id=actor.organization_id,
            workflow_id=workflow.id,
            user_id=actor.id,
            event_type="demo_clarification_response_received",
            status="completed",
            input_payload={"clarification_id": str(clarification.id)},
            output_summary={
                "related_field": clarification.related_field,
                "channel": "local_demo_simulation",
                "verification_state": "unverified_demo",
            },
        )
        await self._session.commit()
        pending = await self._pending_clarification_count(workflow.id, actor.organization_id)
        if pending == 0:
            state["status"] = WorkflowStatus.running.value
            state["current_node"] = "detect_conflicts"
            workflow.status = WorkflowStatus.running
            workflow.state = dict(state)
            await self._checkpoint(workflow)
            await self._session.commit()
            return await self.advance(workflow.id, actor.organization_id)
        return workflow

    @staticmethod
    def _require_demo_vendor_channel(actor: User, *, enabled: bool) -> None:
        """Authorize the local simulator without impersonating an external vendor."""

        if not enabled:
            raise WorkflowPermissionError("Demo vendor channel is disabled")
        if actor.role not in {UserRole.manager, UserRole.director, UserRole.admin}:
            raise WorkflowPermissionError("Only a privileged demo operator may simulate a reply")

    def _apply_clarification_to_state(
        self,
        state: ProcurementGraphState,
        clarification: ClarificationRequest,
        value: Any | None,
    ) -> None:
        vendor_id = str(clarification.vendor_id)
        quotation = state["extracted_quotations"].get(vendor_id)
        if quotation is not None:
            quotation["missing_fields"] = [
                item
                for item in quotation.get("missing_fields", [])
                if str(item) != clarification.related_field
            ]
            quotation["disputed_fields"] = [
                item
                for item in quotation.get("disputed_fields", [])
                if str(item) != clarification.related_field
            ]
            if value is not None:
                quotation.setdefault("confirmed_fields", {})[clarification.related_field] = value
                quotation.setdefault("repeated_fields", {})[clarification.related_field] = [
                    {
                        "value": value,
                        "source": "demo_vendor_clarification",
                        "verification_state": "unverified_demo",
                    }
                ]
                for document in quotation.get("documents", []):
                    if isinstance(document, dict) and isinstance(document.get("fields"), dict):
                        document["fields"].pop(clarification.related_field, None)
        vendor_input = next(
            (
                item
                for item in state["vendors"]
                if str(item.get("vendor_id")) == vendor_id
            ),
            None,
        )
        if vendor_input is not None:
            vendor_input["missing_fields"] = [
                item
                for item in vendor_input.get("missing_fields", [])
                if str(item) != clarification.related_field
            ]
            vendor_input["disputed_fields"] = [
                item
                for item in vendor_input.get("disputed_fields", [])
                if str(item) != clarification.related_field
            ]
            if value is not None:
                vendor_input.setdefault("evidence", []).append(
                    {
                        "field": clarification.related_field,
                        "value": value,
                        "source": "demo_vendor_clarification",
                        "verification_state": "unverified_demo",
                        "clarification_id": str(clarification.id),
                        "response": clarification.response,
                    }
                )
        for item in state["clarification_requests"]:
            if item.get("id") == str(clarification.id):
                item["status"] = "responded"
                item["response"] = clarification.response
        state["conflicts"] = [
            conflict
            for conflict in state["conflicts"]
            if not (
                str(conflict.get("vendor_id")) == vendor_id
                and str(conflict.get("field")) == clarification.related_field
            )
        ]

    async def cancel(
        self,
        workflow_id: uuid.UUID,
        organization_id: uuid.UUID,
        *,
        user_id: uuid.UUID | None,
    ) -> WorkflowRun:
        workflow = await self.get(workflow_id, organization_id)
        if workflow.status in TERMINAL_STATUSES:
            if workflow.status == WorkflowStatus.cancelled:
                return workflow
            raise WorkflowConflictError(f"Cannot cancel a {workflow.status.value} workflow")
        state = await self._load_verified_state(workflow)
        state["status"] = WorkflowStatus.cancelled.value
        state["completed_at"] = utc_now().isoformat()
        workflow.state = dict(state)
        workflow.status = WorkflowStatus.cancelled
        workflow.cancelled = True
        workflow.cancelled_at = utc_now()
        workflow.completed_at = workflow.cancelled_at
        await self._checkpoint(workflow)
        await append_audit_event(
            self._session,
            organization_id=organization_id,
            workflow_id=workflow.id,
            user_id=user_id,
            event_type="workflow_cancelled",
            status="completed",
        )
        procurement_request = await self._request_for_workflow(workflow)
        procurement_request.status = ProcurementStatus.failed
        await self._session.commit()
        return workflow

    async def fail(
        self,
        workflow: WorkflowRun,
        *,
        code: str,
        message: str,
        state: ProcurementGraphState,
    ) -> WorkflowRun:
        state["errors"].append({"code": code, "message": message})
        state["status"] = WorkflowStatus.failed.value
        state["completed_at"] = utc_now().isoformat()
        workflow.state = dict(state)
        workflow.status = WorkflowStatus.failed
        workflow.failure_code = code
        workflow.failure_message = message
        workflow.completed_at = utc_now()
        workflow.state_version += 1
        self._session.add(
            WorkflowCheckpoint(
                organization_id=workflow.organization_id,
                workflow_id=workflow.id,
                version=workflow.state_version,
                state=deepcopy(workflow.state),
                state_hash=state_hash(workflow.state),
                status=WorkflowStatus.failed,
            )
        )
        await self._checkpoint(workflow)
        await append_audit_event(
            self._session,
            organization_id=workflow.organization_id,
            workflow_id=workflow.id,
            user_id=workflow.started_by,
            event_type="workflow_failed",
            node_name=state.get("current_node"),
            status="failed",
            output_summary={"code": code, "state_version": workflow.state_version},
        )
        procurement_request = await self._request_for_workflow(workflow)
        procurement_request.status = ProcurementStatus.failed
        await self._session.commit()
        return workflow

    async def _fail_corrupted_checkpoint(
        self,
        workflow: WorkflowRun,
        error: WorkflowStateError,
    ) -> WorkflowRun:
        workflow.status = WorkflowStatus.failed
        workflow.failure_code = "corrupted_checkpoint"
        workflow.failure_message = str(error)
        workflow.completed_at = utc_now()
        await append_audit_event(
            self._session,
            organization_id=workflow.organization_id,
            workflow_id=workflow.id,
            user_id=workflow.started_by,
            event_type="workflow_failed",
            status="failed",
            output_summary={
                "code": "corrupted_checkpoint",
                "preserved_state_hash": state_hash(workflow.state),
            },
        )
        await self._session.commit()
        return workflow

    async def _checkpoint(self, workflow: WorkflowRun, *, initial: bool = False) -> None:
        if not initial:
            workflow.state_version += 1
        self._session.add(
            WorkflowCheckpoint(
                organization_id=workflow.organization_id,
                workflow_id=workflow.id,
                version=workflow.state_version,
                state=json.loads(canonical_json(workflow.state)),
                state_hash=state_hash(workflow.state),
                status=workflow.status,
            )
        )
        await self._session.flush()

    async def _load_verified_state(self, workflow: WorkflowRun) -> ProcurementGraphState:
        latest = await self._session.scalar(
            select(WorkflowCheckpoint)
            .where(
                WorkflowCheckpoint.workflow_id == workflow.id,
                WorkflowCheckpoint.organization_id == workflow.organization_id,
            )
            .order_by(WorkflowCheckpoint.version.desc())
            .limit(1)
        )
        if latest is None or latest.version != workflow.state_version:
            raise WorkflowStateError("Workflow checkpoint version is missing or inconsistent")
        expected_hash = state_hash(latest.state)
        if latest.state_hash != expected_hash or state_hash(workflow.state) != expected_hash:
            raise WorkflowStateError("Workflow checkpoint integrity check failed")
        return validate_state(workflow.state)

    async def _request_for_workflow(self, workflow: WorkflowRun) -> ProcurementRequest:
        statement = select(ProcurementRequest).where(
            ProcurementRequest.id == workflow.procurement_request_id,
            ProcurementRequest.organization_id == workflow.organization_id,
        )
        procurement_request = await self._session.scalar(statement)
        if procurement_request is None:
            raise WorkflowNotFoundError("Procurement request not found")
        return procurement_request

    async def _workflow_for_request(
        self,
        request_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> WorkflowRun | None:
        statement = (
            select(WorkflowRun)
            .where(
                WorkflowRun.procurement_request_id == request_id,
                WorkflowRun.organization_id == organization_id,
            )
            .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
            .limit(1)
        )
        workflow: WorkflowRun | None = await self._session.scalar(statement)
        return workflow

    async def _pending_clarification_count(
        self,
        workflow_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> int:
        workflow = await self.get(workflow_id, organization_id)
        statement = select(ClarificationRequest).where(
            ClarificationRequest.procurement_request_id == workflow.procurement_request_id,
            ClarificationRequest.organization_id == organization_id,
            ClarificationRequest.status.in_(
                [ClarificationStatus.awaiting_approval, ClarificationStatus.sent]
            ),
        )
        clarifications = list((await self._session.scalars(statement)).all())
        pending = 0
        now = utc_now()
        for clarification in clarifications:
            if clarification.expires_at and _aware_utc(clarification.expires_at) <= now:
                clarification.status = ClarificationStatus.expired
            else:
                pending += 1
        if pending != len(clarifications):
            await self._session.commit()
        return pending

    async def audit_events(
        self,
        workflow_id: uuid.UUID,
        organization_id: uuid.UUID,
        *,
        after_id: uuid.UUID | None = None,
    ) -> list[AuditEvent]:
        await self.get(workflow_id, organization_id)
        statement = select(AuditEvent).where(
            AuditEvent.workflow_id == workflow_id,
            AuditEvent.organization_id == organization_id,
        )
        if after_id is not None:
            previous = await self._session.scalar(
                select(AuditEvent).where(
                    AuditEvent.id == after_id,
                    AuditEvent.workflow_id == workflow_id,
                    AuditEvent.organization_id == organization_id,
                )
            )
            if previous is not None:
                statement = statement.where(AuditEvent.created_at >= previous.created_at).where(
                    AuditEvent.id != previous.id
                )
        statement = statement.order_by(AuditEvent.created_at, AuditEvent.id)
        return list((await self._session.scalars(statement)).all())


def _request_status(workflow_status: WorkflowStatus) -> ProcurementStatus:
    mapping = {
        WorkflowStatus.clarification_required: ProcurementStatus.clarification_required,
        WorkflowStatus.awaiting_approval: ProcurementStatus.awaiting_approval,
        WorkflowStatus.approved: ProcurementStatus.approved,
        WorkflowStatus.rejected: ProcurementStatus.rejected,
        WorkflowStatus.completed: ProcurementStatus.completed,
        WorkflowStatus.failed: ProcurementStatus.failed,
        WorkflowStatus.cancelled: ProcurementStatus.failed,
    }
    return mapping.get(workflow_status, ProcurementStatus.evaluating)
