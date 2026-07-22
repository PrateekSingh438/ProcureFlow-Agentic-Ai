"""Phase 10 approval-bypass and post-approval execution tests."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal

import pytest
from app.db import Base, Database, utc_now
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
from app.models.vendor import Vendor
from app.models.workflow import Approval, ApprovalStatus, PurchaseOrderDraft, WorkflowStatus
from app.schemas.workflow import (
    ApprovalCreateRequest,
    ApprovalDecisionRequest,
    WorkflowStartRequest,
)
from app.services.approvals import (
    ApprovalConflictError,
    ApprovalNotFoundError,
    ApprovalPermissionError,
    ApprovalService,
)
from app.services.workflows import ProcurementWorkflowService
from sqlalchemy import func, select


@pytest.fixture
async def approval_database() -> AsyncIterator[Database]:
    database = Database("sqlite+aiosqlite:///:memory:")
    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield database
    finally:
        await database.dispose()


async def _ready_workflow(
    database: Database,
    *,
    organization_name: str = "Approval Org",
    vendor_count: int = 2,
) -> tuple[User, User, ProcurementRequest, list[Vendor], uuid.UUID, dict[str, object]]:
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
            title="Cloud subscriptions",
            description="Annual cloud subscription procurement",
            category="software",
            quantity=25,
            budget_amount=Decimal("25000.00"),
            budget_currency="USD",
            status=ProcurementStatus.draft,
            created_by=requester.id,
            scoring_weights={},
        )
        vendors = [
            Vendor(
                organization_id=organization.id,
                name=f"Vendor {index}",
                contact_email=f"vendor-{uuid.uuid4()}@example.com",
            )
            for index in range(vendor_count)
        ]
        session.add_all([procurement_request, *vendors])
        await session.flush()
        quotations: list[Quotation] = []
        for index, vendor in enumerate(vendors):
            document = Document(
                organization_id=organization.id,
                procurement_request_id=procurement_request.id,
                original_filename=f"quote-{index}.pdf",
                size_bytes=100,
                sha256=uuid.uuid4().hex * 2,
                storage_key=f"tests/{uuid.uuid4()}.pdf",
                parse_status=DocumentParseStatus.parsed,
                parser_name="test-parser",
                page_count=1,
                page_text=[{"page_number": 1, "text": "Verified quotation"}],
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
                total=Decimal("20000.00") + Decimal(index * 1000),
                delivery_days=20 + index,
                extraction_status=QuotationExtractionStatus.completed,
                extraction_confidence=0.95 - index * 0.01,
            )
            session.add(quotation)
            await session.flush()
            quotations.append(quotation)
            session.add(
                ExtractedField(
                    quotation_id=quotation.id,
                    field_name="technical_specifications",
                    normalized_value="Verified cloud service specification",
                    raw_value="Verified cloud service specification",
                    source_document_id=document.id,
                    source_page=1,
                    source_excerpt="Verified cloud service specification",
                    confidence=0.95,
                    verification_state=VerificationState.verified,
                    extraction_method=ExtractionMethod.deterministic_text,
                )
            )
        await session.commit()

    workflow_payload = WorkflowStartRequest.model_validate(
        {
            "idempotency_key": f"approval-workflow-{uuid.uuid4()}",
            "quotation_ids": [str(item.id) for item in quotations],
            "vendor_ids": [str(item.id) for item in vendors],
        }
    )
    async with database.session() as session:
        workflow = await ProcurementWorkflowService(session).start_and_run(
            request_id=procurement_request.id,
            actor=requester,
            payload=workflow_payload,
        )
        assert workflow.status == WorkflowStatus.awaiting_approval
        action = workflow.state["recommendation"]["approval_action"]
        assert isinstance(action, dict)
        return requester, manager, procurement_request, vendors, workflow.id, action


def _create_payload(action: dict[str, object]) -> ApprovalCreateRequest:
    return ApprovalCreateRequest(
        action_type="create_purchase_order",
        action_payload=action,
    )


@pytest.mark.asyncio
async def test_approval_is_role_bound_one_use_and_only_then_creates_po(
    approval_database: Database,
) -> None:
    requester, manager, _, _vendors, workflow_id, action = await _ready_workflow(
        approval_database
    )
    async with approval_database.session() as session:
        service = ApprovalService(session)
        tampered = dict(action)
        tampered["amount"] = "1.00"
        with pytest.raises(ApprovalConflictError, match="immutable recommendation"):
            await service.create(
                workflow_id=workflow_id,
                actor=requester,
                payload=_create_payload(tampered),
            )
        created = await service.create(
            workflow_id=workflow_id,
            actor=requester,
            payload=_create_payload(action),
        )
        stored_token_hash = created.approval.approval_token_hash
        assert created.token not in stored_token_hash
        assert await session.scalar(select(func.count(PurchaseOrderDraft.id))) == 0

        decision_payload = ApprovalDecisionRequest(
            action="approve", approval_token=created.token
        )
        with pytest.raises(ApprovalPermissionError):
            await service.decide(
                approval_id=created.approval.id,
                actor=requester,
                payload=decision_payload,
            )
        with pytest.raises(ApprovalPermissionError):
            await service.decide(
                approval_id=created.approval.id,
                actor=manager,
                payload=ApprovalDecisionRequest(
                    action="approve", approval_token="x" * 48
                ),
            )

        approved = await service.decide(
            approval_id=created.approval.id,
            actor=manager,
            payload=decision_payload,
        )
        assert approved.approval.status == ApprovalStatus.approved
        assert approved.purchase_order is not None
        assert approved.purchase_order.payload["quotation_id"] == action["quotation_id"]
        assert approved.purchase_order.payload["amount"] == action["amount"]
        assert approved.purchase_order.payload["amount"] != "25000.00"
        assert await session.scalar(select(func.count(PurchaseOrderDraft.id))) == 1
        with pytest.raises(ApprovalConflictError, match="consumed"):
            await service.decide(
                approval_id=created.approval.id,
                actor=manager,
                payload=decision_payload,
            )


@pytest.mark.asyncio
async def test_stale_expired_and_cross_tenant_approvals_fail_closed(
    approval_database: Database,
) -> None:
    requester, manager, procurement_request, _vendors, workflow_id, action = (
        await _ready_workflow(
        approval_database
        )
    )
    other_requester, _, _, _, _, _ = await _ready_workflow(
        approval_database, organization_name="Other Approval Org", vendor_count=1
    )
    async with approval_database.session() as session:
        service = ApprovalService(session)
        stale = await service.create(
            workflow_id=workflow_id,
            actor=requester,
            payload=_create_payload(action),
        )
        request_row = await session.get(ProcurementRequest, procurement_request.id)
        assert request_row is not None
        request_row.title = "Changed after approval was requested"
        await session.commit()
        with pytest.raises(ApprovalConflictError, match="stale"):
            await service.decide(
                approval_id=stale.approval.id,
                actor=manager,
                payload=ApprovalDecisionRequest(
                    action="approve", approval_token=stale.token
                ),
            )
        with pytest.raises(ApprovalNotFoundError):
            await service.get(stale.approval.id, other_requester.organization_id)

    requester2, manager2, _, _vendors2, workflow2, action2 = await _ready_workflow(
        approval_database, organization_name="Expiry Org", vendor_count=1
    )
    async with approval_database.session() as session:
        service = ApprovalService(session)
        expired = await service.create(
            workflow_id=workflow2,
            actor=requester2,
            payload=_create_payload(action2),
        )
        row = await session.get(Approval, expired.approval.id)
        assert row is not None
        row.expires_at = utc_now() - timedelta(seconds=1)
        await session.commit()
        with pytest.raises(ApprovalConflictError, match="expired"):
            await service.decide(
                approval_id=row.id,
                actor=manager2,
                payload=ApprovalDecisionRequest(
                    action="approve", approval_token=expired.token
                ),
            )
        assert row.status == ApprovalStatus.expired


@pytest.mark.asyncio
async def test_edit_recalculates_and_requires_a_fresh_approval_token(
    approval_database: Database,
) -> None:
    requester, manager, _, vendors, workflow_id, action = await _ready_workflow(
        approval_database
    )
    async with approval_database.session() as session:
        service = ApprovalService(session)
        original = await service.create(
            workflow_id=workflow_id,
            actor=requester,
            payload=_create_payload(action),
        )
        with pytest.raises(ApprovalConflictError, match="amount must match"):
            await service.decide(
                approval_id=original.approval.id,
                actor=manager,
                payload=ApprovalDecisionRequest(
                    action="edit",
                    approval_token=original.token,
                    reason="Attempt to alter the ranked price",
                    edited_payload={
                        "vendor_id": str(vendors[1].id),
                        "amount": "1.00",
                    },
                ),
            )
        edited = await service.decide(
            approval_id=original.approval.id,
            actor=manager,
            payload=ApprovalDecisionRequest(
                action="edit",
                approval_token=original.token,
                reason="Select the alternate eligible vendor",
                edited_payload={
                    "vendor_id": str(vendors[1].id),
                },
            ),
        )
        assert edited.approval.status == ApprovalStatus.edited
        assert edited.replacement is not None
        assert edited.replacement.token != original.token
        assert edited.replacement.approval.action_payload["recalculated"] is True
        assert edited.replacement.approval.action_payload["final_score"] > 0
        with pytest.raises(ApprovalConflictError):
            await service.decide(
                approval_id=original.approval.id,
                actor=manager,
                payload=ApprovalDecisionRequest(
                    action="approve", approval_token=original.token
                ),
            )

        final = await service.decide(
            approval_id=edited.replacement.approval.id,
            actor=manager,
            payload=ApprovalDecisionRequest(
                action="approve", approval_token=edited.replacement.token
            ),
        )
        assert final.purchase_order is not None
        assert final.purchase_order.payload["vendor_id"] == str(vendors[1].id)


@pytest.mark.asyncio
async def test_quote_value_change_invalidates_approval_and_workspace_path_uses_quote_total(
    approval_database: Database,
) -> None:
    requester, manager, _procurement_request, _, workflow_id, action = await _ready_workflow(
        approval_database
    )
    async with approval_database.session() as session:
        service = ApprovalService(session)
        created = await service.create(
            workflow_id=workflow_id,
            actor=requester,
            payload=_create_payload(action),
        )
        quotation = await session.get(Quotation, uuid.UUID(str(action["quotation_id"])))
        assert quotation is not None
        quotation.total = Decimal("19999.99")
        await session.commit()
        with pytest.raises(ApprovalConflictError, match=r"evidence changed|changed after"):
            await service.decide(
                approval_id=created.approval.id,
                actor=manager,
                payload=ApprovalDecisionRequest(
                    action="approve", approval_token=created.token
                ),
            )

    _requester2, manager2, procurement_request2, _, _, action2 = await _ready_workflow(
        approval_database, organization_name="Workspace Approval Org"
    )
    async with approval_database.session() as session:
        decision = await ApprovalService(session).issue_and_decide_for_request(
            request_id=procurement_request2.id,
            actor=manager2,
            decision="approved",
            reason="Verified recommendation",
        )
        assert decision.purchase_order is not None
        assert decision.purchase_order.payload["amount"] == action2["amount"]
        assert decision.purchase_order.payload["quotation_id"] == action2["quotation_id"]
        assert decision.purchase_order.payload["amount"] != str(
            procurement_request2.budget_amount
        )


@pytest.mark.asyncio
async def test_workspace_approval_preserves_assignee_and_reuses_pending_row(
    approval_database: Database,
) -> None:
    requester, assigned_manager, procurement_request, _, workflow_id, action = (
        await _ready_workflow(
            approval_database, organization_name="Assigned Workspace Approval Org"
        )
    )
    async with approval_database.session() as session:
        other_manager = User(
            name="Other Manager",
            email=f"other-manager-{uuid.uuid4()}@example.com",
            password_hash="not-used",
            role=UserRole.manager,
            organization_id=assigned_manager.organization_id,
        )
        session.add(other_manager)
        await session.commit()

        service = ApprovalService(session)
        created = await service.create(
            workflow_id=workflow_id,
            actor=requester,
            payload=ApprovalCreateRequest(
                action_type="create_purchase_order",
                action_payload=action,
                approver_id=assigned_manager.id,
            ),
        )
        approval_id = created.approval.id
        original_token_hash = created.approval.approval_token_hash

        with pytest.raises(ApprovalPermissionError, match="assigned to another approver"):
            await service.issue_and_decide_for_request(
                request_id=procurement_request.id,
                actor=other_manager,
                decision="approved",
                reason="Attempted assignment bypass",
            )
        await session.rollback()

        preserved = await session.get(Approval, approval_id)
        assert preserved is not None
        assert preserved.status == ApprovalStatus.pending
        assert preserved.approver_id == assigned_manager.id
        assert preserved.approval_token_hash == original_token_hash
        assert await session.scalar(select(func.count(Approval.id))) == 1
        assert await session.scalar(select(func.count(PurchaseOrderDraft.id))) == 0

        decision = await ApprovalService(session).issue_and_decide_for_request(
            request_id=procurement_request.id,
            actor=assigned_manager,
            decision="approved",
            reason="Assigned manager verified the recommendation",
        )
        assert decision.approval.id == approval_id
        assert decision.approval.status == ApprovalStatus.approved
        assert decision.approval.approver_id == assigned_manager.id
        assert decision.approval.approval_token_hash != original_token_hash
        assert decision.purchase_order is not None
        assert await session.scalar(select(func.count(Approval.id))) == 1
        assert await session.scalar(select(func.count(PurchaseOrderDraft.id))) == 1


@pytest.mark.asyncio
async def test_requirement_change_after_evaluation_invalidates_approval(
    approval_database: Database,
) -> None:
    requester, _, procurement_request, _, workflow_id, action = await _ready_workflow(
        approval_database, organization_name="Stale Requirements Org"
    )
    async with approval_database.session() as session:
        session.add(
            Requirement(
                procurement_request_id=procurement_request.id,
                name="New mandatory warranty",
                description="Warranty must be at least 36 months",
                type=RequirementType.contractual,
                data_type=RequirementDataType.number,
                operator=RequirementOperator.greater_than_or_equal,
                expected_value=36,
                unit="months",
                priority=RequirementPriority.mandatory,
                weight=1,
                source_text="Added after evaluation",
                verification_state=RequirementVerificationState.valid,
            )
        )
        await session.commit()
        with pytest.raises(ApprovalConflictError, match=r"inputs changed|evidence changed"):
            await ApprovalService(session).create(
                workflow_id=workflow_id,
                actor=requester,
                payload=_create_payload(action),
            )


@pytest.mark.asyncio
async def test_request_change_before_atomic_browser_approval_is_stale(
    approval_database: Database,
) -> None:
    _, manager, procurement_request, _, _, _ = await _ready_workflow(
        approval_database, organization_name="Atomic Stale Request Org"
    )
    async with approval_database.session() as session:
        stored_request = await session.get(ProcurementRequest, procurement_request.id)
        assert stored_request is not None
        stored_request.quantity = 500
        await session.commit()
        with pytest.raises(ApprovalConflictError, match="evidence changed"):
            await ApprovalService(session).issue_and_decide_for_request(
                request_id=procurement_request.id,
                actor=manager,
                decision="approved",
                reason="Should fail as stale",
            )
