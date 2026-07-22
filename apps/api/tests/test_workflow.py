"""Phase 6-9 durability, isolation, concurrency, conflict, and ranking tests."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import pytest
from app.api.workflows import workflow_events
from app.api.workspace import get_workspace
from app.db import Base, Database
from app.models.document import Document, DocumentParseStatus, OCRStatus
from app.models.extracted_field import ExtractedField, ExtractionMethod, VerificationState
from app.models.organization import Organization
from app.models.procurement_request import ProcurementRequest, ProcurementStatus
from app.models.quotation import Quotation, QuotationExtractionStatus
from app.models.requirement import (
    Requirement,
    RequirementDataType,
    RequirementOperator,
    RequirementPriority,
    RequirementType,
    RequirementVerificationState,
)
from app.models.user import User, UserRole
from app.models.vendor import ClarificationRequest, ClarificationStatus, Vendor, VendorEvaluation
from app.models.workflow import WorkflowCheckpoint, WorkflowStatus
from app.schemas.workflow import WorkflowStartRequest
from app.services.workflows import (
    ProcurementWorkflowService,
    WorkflowConflictError,
    WorkflowNotFoundError,
    WorkflowPermissionError,
    _requirement_satisfied,
    verify_audit_chain,
)
from app.workflow.conflicts import detect_conflicts
from app.workflow.evaluation import evaluate_vendors
from app.workflow.scoring import ScoreResult, build_recommendation, calculate_score, rank_vendors
from pydantic import ValidationError
from sqlalchemy import delete, func, select


@pytest.fixture
async def workflow_database() -> AsyncIterator[Database]:
    # Direct imports above register every related table with Base.metadata.
    database = Database("sqlite+aiosqlite:///:memory:")
    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield database
    finally:
        await database.dispose()


async def _seed(
    database: Database,
    *,
    organization_name: str = "Workflow Org",
) -> tuple[Organization, User, User, ProcurementRequest, Vendor, Quotation]:
    async with database.session() as session:
        organization = Organization(name=organization_name)
        session.add(organization)
        await session.flush()
        requester = User(
            name="Requester",
            email=f"requester-{uuid.uuid4()}@example.com",
            password_hash="not-used",
            role=UserRole.requester,
            organization_id=organization.id,
        )
        manager = User(
            name="Manager",
            email=f"manager-{uuid.uuid4()}@example.com",
            password_hash="not-used",
            role=UserRole.manager,
            organization_id=organization.id,
        )
        session.add_all([requester, manager])
        await session.flush()
        procurement_request = ProcurementRequest(
            organization_id=organization.id,
            title="Fleet laptops",
            description="Purchase reliable laptops for the engineering team",
            category="technology",
            quantity=10,
            budget_amount=Decimal("12000.00"),
            budget_currency="USD",
            status=ProcurementStatus.draft,
            created_by=requester.id,
            scoring_weights={},
        )
        vendor = Vendor(
            organization_id=organization.id,
            name=f"Vendor {uuid.uuid4()}",
            contact_email=f"vendor-{uuid.uuid4()}@example.com",
        )
        session.add_all([procurement_request, vendor])
        await session.flush()
        document = Document(
            organization_id=organization.id,
            procurement_request_id=procurement_request.id,
            original_filename="trusted-quote.pdf",
            size_bytes=100,
            sha256=uuid.uuid4().hex * 2,
            storage_key=f"tests/{uuid.uuid4()}.pdf",
            parse_status=DocumentParseStatus.parsed,
            parser_name="test-parser",
            page_count=1,
            page_text=[{"page_number": 1, "text": "32 GB RAM", "method": "text"}],
            ocr_status=OCRStatus.not_required,
            created_by=requester.id,
        )
        session.add(document)
        await session.flush()
        quotation = Quotation(
            organization_id=organization.id,
            procurement_request_id=procurement_request.id,
            vendor_id=vendor.id,
            document_id=document.id,
            currency="USD",
            total=Decimal("10000.00"),
            delivery_days=20,
            extraction_status=QuotationExtractionStatus.completed,
            extraction_confidence=0.95,
        )
        session.add(quotation)
        await session.flush()
        session.add(
            ExtractedField(
                quotation_id=quotation.id,
                field_name="technical_specifications",
                normalized_value="32 GB RAM",
                raw_value="32 GB RAM",
                source_document_id=document.id,
                source_page=1,
                source_excerpt="Configuration: 32 GB RAM",
                confidence=0.98,
                verification_state=VerificationState.verified,
                extraction_method=ExtractionMethod.deterministic_text,
            )
        )
        await session.commit()
        return organization, requester, manager, procurement_request, vendor, quotation


def _start_payload(
    vendor: Vendor,
    quotation: Quotation,
    **updates: object,
) -> WorkflowStartRequest:
    data: dict[str, object] = {
        "idempotency_key": f"workflow-{uuid.uuid4()}",
        "quotation_ids": [str(quotation.id)],
        "vendor_ids": [str(vendor.id)],
    }
    data.update(updates)
    return WorkflowStartRequest.model_validate(data)


@pytest.mark.asyncio
async def test_workflow_resumes_after_new_service_and_is_idempotent(
    workflow_database: Database,
) -> None:
    organization, requester, _, procurement_request, vendor, quotation = await _seed(
        workflow_database
    )
    payload = _start_payload(vendor, quotation, idempotency_key="stable-start-key")
    async with workflow_database.session() as session:
        workflow, created = await ProcurementWorkflowService(session).start(
            request_id=procurement_request.id,
            actor=requester,
            payload=payload,
        )
        workflow_id = workflow.id
        assert created is True
        assert workflow.state_version == 1
        with pytest.raises(WorkflowConflictError, match="non-terminal workflow"):
            await ProcurementWorkflowService(session).start(
                request_id=procurement_request.id,
                actor=requester,
                payload=_start_payload(
                    vendor,
                    quotation,
                    idempotency_key="different-key-while-active",
                ),
            )

    # A fresh service/session simulates a process restart with no memory state.
    async with workflow_database.session() as session:
        service = ProcurementWorkflowService(session)
        resumed = await service.advance(workflow_id, organization.id)
        assert resumed.status == WorkflowStatus.awaiting_approval
        assert resumed.state["ranking"][0]["vendor_id"] == str(vendor.id)
        checkpoints = await session.scalar(
            select(func.count(WorkflowCheckpoint.id)).where(
                WorkflowCheckpoint.workflow_id == workflow_id
            )
        )
        assert checkpoints == 6
        assert await verify_audit_chain(
            session, organization_id=organization.id, workflow_id=workflow_id
        )
        response = await workflow_events(
            workflow_id,
            session,
            requester,
            follow=False,
            follow_seconds=1,
        )
        chunks = [chunk async for chunk in response.body_iterator]
        event_stream = "".join(
            chunk if isinstance(chunk, str) else bytes(chunk).decode("utf-8") for chunk in chunks
        )
        assert "event: workflow" in event_stream
        assert "workflow_node_completed" in event_stream

    async with workflow_database.session() as session:
        stored_quote = await session.get(Quotation, quotation.id)
        assert stored_quote is not None
        stored_quote.extraction_status = QuotationExtractionStatus.failed
        await session.commit()
        failed_workspace = await get_workspace(session, requester)
        failed_request = next(
            item
            for item in failed_workspace.requests
            if item.id == str(procurement_request.id)
        )
        assert failed_request.quotes[0].status == "failed"
        repeated, created = await ProcurementWorkflowService(session).start(
            request_id=procurement_request.id,
            actor=requester,
            payload=payload,
        )
        assert created is False
        assert repeated.id == workflow_id


@pytest.mark.asyncio
async def test_workflow_rejects_foreign_or_cherry_picked_ids_and_persists_exact_action(
    workflow_database: Database,
) -> None:
    organization, requester, _, procurement_request, vendor, first_quote = await _seed(
        workflow_database
    )
    _, _, _, _, foreign_vendor, foreign_quote = await _seed(
        workflow_database, organization_name="Foreign Workflow Org"
    )
    with pytest.raises(WorkflowConflictError, match="tenant-owned quotations"):
        async with workflow_database.session() as session:
            await ProcurementWorkflowService(session).start(
                request_id=procurement_request.id,
                actor=requester,
                payload=_start_payload(foreign_vendor, foreign_quote),
            )

    async with workflow_database.session() as session:
        document = Document(
            organization_id=organization.id,
            procurement_request_id=procurement_request.id,
            original_filename="newest-quote.pdf",
            size_bytes=101,
            sha256=uuid.uuid4().hex * 2,
            storage_key=f"tests/{uuid.uuid4()}.pdf",
            parse_status=DocumentParseStatus.parsed,
            parser_name="test-parser",
            page_count=1,
            page_text=[{"page_number": 1, "text": "64 GB RAM"}],
            ocr_status=OCRStatus.not_required,
            created_by=requester.id,
        )
        session.add(document)
        await session.flush()
        newest_quote = Quotation(
            organization_id=organization.id,
            procurement_request_id=procurement_request.id,
            vendor_id=vendor.id,
            document_id=document.id,
            currency="USD",
            total=Decimal("9000.00"),
            delivery_days=10,
            extraction_status=QuotationExtractionStatus.completed,
            extraction_confidence=0.99,
        )
        session.add(newest_quote)
        await session.flush()
        session.add(
            ExtractedField(
                quotation_id=newest_quote.id,
                field_name="technical_specifications",
                normalized_value="64 GB RAM",
                raw_value="64 GB RAM",
                source_document_id=document.id,
                source_page=1,
                source_excerpt="Configuration: 64 GB RAM",
                confidence=0.99,
                verification_state=VerificationState.verified,
                extraction_method=ExtractionMethod.deterministic_text,
            )
        )
        await session.commit()

    payload = WorkflowStartRequest.model_validate(
        {
            "idempotency_key": "all-versions-canonical-newest",
            "quotation_ids": [str(first_quote.id), str(newest_quote.id)],
            "vendor_ids": [str(vendor.id)],
        }
    )
    async with workflow_database.session() as session:
        workflow = await ProcurementWorkflowService(session).start_and_run(
            request_id=procurement_request.id,
            actor=requester,
            payload=payload,
        )
        action = workflow.state["recommendation"]["approval_action"]
        assert action == {
            "vendor_id": str(vendor.id),
            "quotation_id": str(newest_quote.id),
            "amount": "9000.00",
            "currency": "USD",
            "final_score": workflow.state["ranking"][0]["final_score"],
        }
        evaluation = await session.scalar(
            select(VendorEvaluation).where(
                VendorEvaluation.procurement_request_id == procurement_request.id
            )
        )
        assert evaluation is not None
        assert evaluation.rank == 1
        assert evaluation.risk_score == Decimal("49.55")
        assert evaluation.explanation["quotation_id"] == str(newest_quote.id)
        workspace = await get_workspace(session, requester)
        projected = next(
            item
            for item in workspace.requests
            if item.id == str(procurement_request.id)
        )
        assert projected.recommendation is not None
        assert projected.recommendation.quotationId == str(newest_quote.id)
        assert projected.recommendation.amount == 9000.0
        assert projected.quotes[0].id == str(newest_quote.id)
        assert projected.quotes[0].isRecommended is True
        assert all(not item.isRecommended for item in projected.quotes[1:])


def test_numeric_technical_requirement_uses_local_feature_context() -> None:
    requirement = Requirement(
        procurement_request_id=uuid.uuid4(),
        name="RAM",
        description="RAM greater than or equal to 16 GB",
        type=RequirementType.technical,
        data_type=RequirementDataType.number,
        operator=RequirementOperator.greater_than_or_equal,
        expected_value=16,
        unit="GB",
        priority=RequirementPriority.mandatory,
        weight=1,
        source_text="At least 16 GB RAM",
        verification_state=RequirementVerificationState.valid,
    )
    assert _requirement_satisfied(
        requirement,
        field_name="technical_specifications",
        value="512 GB SSD with 32 GB RAM",
    )
    assert not _requirement_satisfied(
        requirement,
        field_name="technical_specifications",
        value="512 GB SSD with 8 GB RAM",
    )
    with pytest.raises(ValidationError):
        WorkflowStartRequest.model_validate(
            {
                "idempotency_key": "client-score-injection",
                "quotation_ids": [str(uuid.uuid4())],
                "vendor_ids": [str(uuid.uuid4())],
                "vendors": [
                    {
                        "technical_score": 100,
                        "commercial_score": 100,
                        "evidence": [{"forged": True}],
                    }
                ],
            }
        )


@pytest.mark.asyncio
async def test_insufficient_evidence_finishes_without_non_actionable_approval(
    workflow_database: Database,
) -> None:
    _, requester, _, procurement_request, vendor, quotation = await _seed(
        workflow_database
    )
    async with workflow_database.session() as session:
        await session.execute(
            delete(ExtractedField).where(ExtractedField.quotation_id == quotation.id)
        )
        await session.commit()
    async with workflow_database.session() as session:
        workflow = await ProcurementWorkflowService(session).start_and_run(
            request_id=procurement_request.id,
            actor=requester,
            payload=_start_payload(vendor, quotation),
        )
        assert workflow.status == WorkflowStatus.completed
        assert workflow.state["recommendation"]["outcome"] == "insufficient_evidence"
        assert workflow.state["recommendation"]["approval_action"] is None
        assert workflow.state["approval_required"] is False
        assert workflow.state["approval_status"] == "not_actionable"
        workspace = await get_workspace(session, requester)
        projected = next(
            item
            for item in workspace.requests
            if item.id == str(procurement_request.id)
        )
        assert projected.status == "manual_review"
        assert projected.recommendation is not None
        assert projected.recommendation.outcome == "insufficient_evidence"
        stored_request = await session.get(ProcurementRequest, procurement_request.id)
        assert stored_request is not None
        stored_request.status = ProcurementStatus.failed
        await session.commit()
        failed_workspace = await get_workspace(session, requester)
        failed_projection = next(
            item
            for item in failed_workspace.requests
            if item.id == str(procurement_request.id)
        )
        assert failed_projection.status == "failed"


@pytest.mark.asyncio
async def test_workflow_isolation_corruption_iteration_limit_and_cancel(
    workflow_database: Database,
) -> None:
    first_org, requester, _, request, vendor, quotation = await _seed(workflow_database)
    second_org, _, _, _, _, _ = await _seed(
        workflow_database, organization_name="Other Org"
    )
    async with workflow_database.session() as session:
        service = ProcurementWorkflowService(session)
        workflow, _ = await service.start(
            request_id=request.id,
            actor=requester,
            payload=_start_payload(vendor, quotation),
        )
        with pytest.raises(WorkflowNotFoundError):
            await service.get(workflow.id, second_org.id)
        workflow.state = {"corrupt": True}
        await session.commit()
        failed = await service.advance(workflow.id, first_org.id)
        assert failed.status == WorkflowStatus.failed
        assert failed.failure_code == "corrupted_checkpoint"
        assert failed.state == {"corrupt": True}

    _, requester2, _, request2, vendor2, quotation2 = await _seed(
        workflow_database, organization_name="Iteration Org"
    )
    async with workflow_database.session() as session:
        service = ProcurementWorkflowService(session)
        limited, _ = await service.start(
            request_id=request2.id,
            actor=requester2,
            payload=_start_payload(vendor2, quotation2, max_iterations=1),
        )
        limited = await service.advance(limited.id, requester2.organization_id)
        assert limited.status == WorkflowStatus.failed
        assert limited.failure_code == "iteration_limit_exceeded"

    _, requester3, _, request3, vendor3, quotation3 = await _seed(
        workflow_database, organization_name="Cancel Org"
    )
    async with workflow_database.session() as session:
        service = ProcurementWorkflowService(session)
        cancellable, _ = await service.start(
            request_id=request3.id,
            actor=requester3,
            payload=_start_payload(vendor3, quotation3),
        )
        cancelled = await service.cancel(
            cancellable.id, requester3.organization_id, user_id=requester3.id
        )
        assert cancelled.cancelled is True
        assert cancelled.status == WorkflowStatus.cancelled


@pytest.mark.asyncio
async def test_clarification_is_approved_in_mock_inbox_then_resumes(
    workflow_database: Database,
) -> None:
    _, requester, manager, procurement_request, vendor, quotation = await _seed(
        workflow_database
    )
    async with workflow_database.session() as session:
        session.add(
            ExtractedField(
                quotation_id=quotation.id,
                field_name="warranty_months",
                normalized_value=None,
                raw_value=None,
                source_document_id=quotation.document_id,
                source_page=None,
                source_excerpt=None,
                confidence=0,
                verification_state=VerificationState.missing,
                extraction_method=ExtractionMethod.missing,
            )
        )
        await session.commit()
    payload = _start_payload(vendor, quotation)
    async with workflow_database.session() as session:
        service = ProcurementWorkflowService(session)
        workflow = await service.start_and_run(
            request_id=procurement_request.id,
            actor=requester,
            payload=payload,
        )
        assert workflow.status == WorkflowStatus.clarification_required
        clarification = await session.scalar(
            select(ClarificationRequest).where(
                ClarificationRequest.procurement_request_id == procurement_request.id
            )
        )
        assert clarification is not None
        approved = await service.decide_clarification(
            clarification.id,
            manager,
            approved=True,
            reason=None,
        )
        with pytest.raises(WorkflowPermissionError, match="disabled"):
            await service.mock_inbox(vendor.id, manager, demo_channel_enabled=False)
        with pytest.raises(WorkflowPermissionError, match="privileged demo operator"):
            await service.mock_inbox(vendor.id, requester, demo_channel_enabled=True)
        inbox = await service.mock_inbox(vendor.id, manager, demo_channel_enabled=True)
        assert [item.id for item in inbox] == [approved.id]
        with pytest.raises(WorkflowPermissionError, match="disabled"):
            await service.receive_mock_clarification_response(
                clarification.id,
                manager,
                response="An internal user cannot impersonate the vendor.",
                value=36,
                demo_channel_enabled=False,
            )
        with pytest.raises(WorkflowPermissionError, match="privileged demo operator"):
            await service.receive_mock_clarification_response(
                clarification.id,
                requester,
                response="An ordinary user cannot impersonate the vendor.",
                value=36,
                demo_channel_enabled=True,
            )
        unchanged = await session.get(ClarificationRequest, clarification.id)
        assert unchanged is not None
        assert unchanged.status == ClarificationStatus.sent
        assert unchanged.response is None
        resumed = await service.receive_mock_clarification_response(
            clarification.id,
            manager,
            response="The warranty is 36 months; see amended quote.",
            value=36,
            demo_channel_enabled=True,
        )
        assert resumed.status == WorkflowStatus.awaiting_approval
        assert resumed.state["conflicts"] == []
        demo_evidence = next(
            item
            for item in resumed.state["vendors"][0]["evidence"]
            if item.get("source") == "demo_vendor_clarification"
        )
        assert demo_evidence["verification_state"] == "unverified_demo"


@pytest.mark.asyncio
async def test_parallel_evaluation_is_bounded_and_failure_isolated() -> None:
    active = 0
    peak = 0
    guard = asyncio.Lock()

    async def evaluator(vendor: dict[str, Any]) -> ScoreResult:
        nonlocal active, peak
        async with guard:
            active += 1
            peak = max(peak, active)
        await asyncio.sleep(0.01)
        async with guard:
            active -= 1
        if vendor["vendor_id"] == "bad":
            raise RuntimeError("simulated provider failure")
        return calculate_score(vendor)

    vendors = [
        {
            "vendor_id": "bad" if index == 4 else str(index),
            "vendor_name": f"Vendor {index}",
            "technical_score": 80,
            "commercial_score": 80,
            "delivery_score": 80,
            "risk_score": 80,
            "compliance_score": 80,
            "evidence": [{"page": 1}],
        }
        for index in range(10)
    ]
    results, failures = await evaluate_vendors(
        vendors, evaluator=evaluator, concurrency_limit=2
    )
    assert peak == 2
    assert len(results) == 10
    assert results["0"]["status"] == "completed"
    assert failures == [
        {
            "vendor_id": "bad",
            "code": "vendor_evaluation_failed",
            "message": "simulated provider failure",
            "retryable": True,
        }
    ]


def test_conflicts_ranking_ties_disqualification_and_no_eligible_vendor() -> None:
    conflicts = detect_conflicts(
        {
            "vendor-1": {
                "documents": [
                    {"document_id": "a", "page": 1, "fields": {"total": "100"}},
                    {"document_id": "b", "page": 2, "fields": {"total": "120"}},
                ]
            }
        }
    )
    assert conflicts[0]["field"] == "total"
    assert conflicts[0]["kind"] == "contradictory_values"

    base = {
        "technical_score": 90,
        "commercial_score": 80,
        "delivery_score": 80,
        "risk_score": 80,
        "compliance_score": 80,
        "evidence": [{"document_id": "quote", "page": 1}],
    }
    alpha = calculate_score({**base, "vendor_id": "2", "vendor_name": "Alpha"})
    beta = calculate_score({**base, "vendor_id": "1", "vendor_name": "Beta"})
    excluded = calculate_score(
        {
            **base,
            "vendor_id": "3",
            "vendor_name": "Excluded",
            "mandatory_failures": ["insurance"],
        }
    )
    ranking = rank_vendors([beta, excluded, alpha])
    assert [item["vendor_name"] for item in ranking] == ["Alpha", "Beta"]
    assert all(item["vendor_id"] != "3" for item in ranking)
    recommendation = build_recommendation(ranking, [beta, excluded, alpha])
    assert recommendation["vendor_id"] == "2"
    assert recommendation["evidence"]

    no_eligible = build_recommendation([], [excluded])
    assert no_eligible["outcome"] == "insufficient_evidence"
    assert no_eligible["disqualified_vendor_count"] == 1
