"""Human approval gate with immutable payload binding and one-use tokens."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utc_now
from app.models.procurement_request import ProcurementRequest, ProcurementStatus
from app.models.quotation import Quotation
from app.models.user import User, UserRole
from app.models.workflow import (
    Approval,
    ApprovalStatus,
    PurchaseOrderDraft,
    WorkflowCheckpoint,
    WorkflowRun,
    WorkflowStatus,
)
from app.schemas.workflow import ApprovalCreateRequest, ApprovalDecisionRequest
from app.services.workflows import ProcurementWorkflowService, append_audit_event
from app.workflow.state import canonical_json, state_hash

APPROVER_ROLES = frozenset({UserRole.manager, UserRole.director, UserRole.admin})


class ApprovalError(ValueError):
    """Base class for safe approval failures."""


class ApprovalNotFoundError(ApprovalError):
    """The tenant-scoped approval does not exist."""


class ApprovalConflictError(ApprovalError):
    """The approval is stale, expired, consumed, or otherwise not actionable."""


class ApprovalPermissionError(ApprovalError):
    """The actor is not an eligible approver."""


@dataclass(frozen=True, slots=True)
class CreatedApproval:
    approval: Approval
    token: str


@dataclass(frozen=True, slots=True)
class ApprovalDecision:
    approval: Approval
    replacement: CreatedApproval | None = None
    purchase_order: PurchaseOrderDraft | None = None


def payload_digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _money(value: Any) -> str:
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ApprovalConflictError("Approval amount is invalid") from exc
    if not amount.is_finite() or amount <= 0:
        raise ApprovalConflictError("Approval amount is invalid")
    return format(amount, "f")


def procurement_request_digest(procurement_request: ProcurementRequest) -> str:
    """Fingerprint mutable business fields so approvals fail after any edit."""

    payload = {
        "id": str(procurement_request.id),
        "organization_id": str(procurement_request.organization_id),
        "title": procurement_request.title,
        "description": procurement_request.description,
        "category": procurement_request.category,
        "quantity": procurement_request.quantity,
        "budget_amount": str(Decimal(procurement_request.budget_amount)),
        "budget_currency": procurement_request.budget_currency,
        "submission_deadline": (
            procurement_request.submission_deadline.isoformat()
            if procurement_request.submission_deadline
            else None
        ),
        "evaluation_deadline": (
            procurement_request.evaluation_deadline.isoformat()
            if procurement_request.evaluation_deadline
            else None
        ),
        "scoring_weights": procurement_request.scoring_weights,
    }
    return payload_digest(payload)


def _aware_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class ApprovalService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _action_from_ranked_vendor(
        self,
        workflow: WorkflowRun,
        procurement_request: ProcurementRequest,
        vendor_id: Any,
    ) -> dict[str, Any]:
        matching = next(
            (
                item
                for item in workflow.state.get("ranking", [])
                if str(item.get("vendor_id")) == str(vendor_id)
            ),
            None,
        )
        if matching is None:
            raise ApprovalConflictError("Selected vendor is not eligible in the current ranking")
        required = ("vendor_id", "quotation_id", "amount", "currency", "final_score")
        if any(matching.get(key) is None for key in required):
            raise ApprovalConflictError("Ranked action is missing immutable quotation details")
        try:
            normalized_vendor_id = str(uuid.UUID(str(matching["vendor_id"])))
            normalized_quotation_id = str(uuid.UUID(str(matching["quotation_id"])))
        except (TypeError, ValueError) as exc:
            raise ApprovalConflictError("Ranked action identifiers are invalid") from exc
        currency = str(matching["currency"]).upper()
        if len(currency) != 3:
            raise ApprovalConflictError("Ranked action currency is invalid")
        try:
            final_score = float(Decimal(str(matching["final_score"])))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ApprovalConflictError("Ranked action score is invalid") from exc
        return {
            "vendor_id": normalized_vendor_id,
            "quotation_id": normalized_quotation_id,
            "amount": _money(matching["amount"]),
            "currency": currency,
            "final_score": final_score,
            "items": [
                {
                    "description": procurement_request.title,
                    "quantity": procurement_request.quantity,
                }
            ],
        }

    def _recommended_action(
        self,
        workflow: WorkflowRun,
        procurement_request: ProcurementRequest,
    ) -> dict[str, Any]:
        recommendation = workflow.state.get("recommendation") or {}
        if recommendation.get("outcome") != "recommend_vendor":
            raise ApprovalConflictError("Workflow has no actionable recommendation")
        stored_action = recommendation.get("approval_action")
        if not isinstance(stored_action, dict):
            raise ApprovalConflictError("Workflow recommendation is not bound to an action")
        expected = self._action_from_ranked_vendor(
            workflow, procurement_request, stored_action.get("vendor_id")
        )
        for key in ("vendor_id", "quotation_id", "currency"):
            if str(stored_action.get(key)) != str(expected[key]):
                raise ApprovalConflictError("Recommendation action binding is invalid")
        if _money(stored_action.get("amount")) != expected["amount"]:
            raise ApprovalConflictError("Recommendation amount binding is invalid")
        if Decimal(str(stored_action.get("final_score"))) != Decimal(
            str(expected["final_score"])
        ):
            raise ApprovalConflictError("Recommendation score binding is invalid")
        return expected

    def _validate_submitted_action(
        self,
        submitted: dict[str, Any],
        expected: dict[str, Any],
    ) -> None:
        for key in ("vendor_id", "quotation_id", "currency"):
            if str(submitted.get(key)) != str(expected[key]):
                raise ApprovalConflictError(
                    "Initial approval payload must match the immutable recommendation action"
                )
        if _money(submitted.get("amount")) != expected["amount"]:
            raise ApprovalConflictError(
                "Initial approval payload must match the immutable recommendation action"
            )
        try:
            submitted_score = Decimal(str(submitted.get("final_score")))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ApprovalConflictError("Initial approval score is invalid") from exc
        if submitted_score != Decimal(str(expected["final_score"])):
            raise ApprovalConflictError(
                "Initial approval payload must match the immutable recommendation action"
            )

    async def _validate_database_binding(
        self,
        workflow: WorkflowRun,
        procurement_request: ProcurementRequest,
        action_payload: dict[str, Any],
    ) -> None:
        quotation_ids = workflow.state.get("quotation_ids")
        vendor_ids = workflow.state.get("vendor_ids")
        trusted_hash = workflow.state.get("trusted_input_hash")
        if (
            not isinstance(quotation_ids, list)
            or not all(isinstance(item, str) for item in quotation_ids)
            or not isinstance(vendor_ids, list)
            or not all(isinstance(item, str) for item in vendor_ids)
            or not isinstance(trusted_hash, str)
            or not trusted_hash
        ):
            raise ApprovalConflictError("Workflow trusted-input binding is invalid")
        try:
            current_hash = await ProcurementWorkflowService(
                self._session
            ).current_trusted_input_hash(
                procurement_request,
                quotation_ids=quotation_ids,
                vendor_ids=vendor_ids,
            )
        except ValueError as exc:
            raise ApprovalConflictError(
                "Approval is stale because evaluation inputs changed"
            ) from exc
        if not secrets.compare_digest(trusted_hash, current_hash):
            raise ApprovalConflictError(
                "Approval is stale because requirements or quotation evidence changed"
            )
        expected = self._action_from_ranked_vendor(
            workflow, procurement_request, action_payload.get("vendor_id")
        )
        for key in ("vendor_id", "quotation_id", "currency", "amount", "final_score"):
            if str(action_payload.get(key)) != str(expected[key]):
                raise ApprovalConflictError("Approval action is stale or no longer ranked")
        quotation = await self._session.scalar(
            select(Quotation).where(
                Quotation.id == uuid.UUID(expected["quotation_id"]),
                Quotation.organization_id == workflow.organization_id,
                Quotation.procurement_request_id == workflow.procurement_request_id,
                Quotation.vendor_id == uuid.UUID(expected["vendor_id"]),
            )
        )
        if quotation is None or quotation.total is None:
            raise ApprovalConflictError("Approval quotation binding is stale")
        if (
            _money(quotation.total) != expected["amount"]
            or quotation.currency != expected["currency"]
        ):
            raise ApprovalConflictError("Approval quotation value changed after evaluation")

    async def create(
        self,
        *,
        workflow_id: uuid.UUID,
        actor: User,
        payload: ApprovalCreateRequest,
    ) -> CreatedApproval:
        workflow = await self._workflow(workflow_id, actor.organization_id, lock=True)
        if workflow.status != WorkflowStatus.awaiting_approval:
            raise ApprovalConflictError("Workflow is not awaiting approval")
        if not payload.action_payload:
            raise ApprovalConflictError("Approval action payload cannot be empty")
        procurement_request = await self._request(
            workflow.procurement_request_id, actor.organization_id
        )
        action_payload = self._recommended_action(workflow, procurement_request)
        self._validate_submitted_action(payload.action_payload, action_payload)
        await self._validate_database_binding(
            workflow, procurement_request, action_payload
        )
        if payload.approver_id is not None:
            assigned_approver = await self._session.scalar(
                select(User).where(
                    User.id == payload.approver_id,
                    User.organization_id == actor.organization_id,
                    User.is_active.is_(True),
                    User.role.in_(APPROVER_ROLES),
                )
            )
            if assigned_approver is None:
                raise ApprovalConflictError("Assigned approver is unavailable or ineligible")
        pending = await self._session.scalar(
            select(Approval).where(
                Approval.workflow_id == workflow.id,
                Approval.organization_id == actor.organization_id,
                Approval.status == ApprovalStatus.pending,
            )
        )
        if pending is not None:
            raise ApprovalConflictError("Workflow already has a pending approval")
        created = await self._create_row(
            workflow=workflow,
            procurement_request=procurement_request,
            requested_by=actor.id,
            approver_id=payload.approver_id,
            action_type=payload.action_type,
            action_payload=action_payload,
            expires_at=utc_now() + timedelta(minutes=payload.expires_in_minutes),
        )
        await append_audit_event(
            self._session,
            organization_id=actor.organization_id,
            workflow_id=workflow.id,
            user_id=actor.id,
            event_type="approval_requested",
            status="completed",
            input_payload={"action_type": payload.action_type},
            output_summary={
                "approval_id": str(created.approval.id),
                "payload_hash": created.approval.payload_hash,
            },
        )
        await self._session.commit()
        return created

    async def _create_row(
        self,
        *,
        workflow: WorkflowRun,
        procurement_request: ProcurementRequest,
        requested_by: uuid.UUID,
        approver_id: uuid.UUID | None,
        action_type: str,
        action_payload: dict[str, Any],
        expires_at: datetime,
    ) -> CreatedApproval:
        token = secrets.token_urlsafe(48)
        approval = Approval(
            organization_id=workflow.organization_id,
            procurement_request_id=workflow.procurement_request_id,
            workflow_id=workflow.id,
            requested_by=requested_by,
            approver_id=approver_id,
            action_type=action_type,
            action_payload=deepcopy(action_payload),
            payload_hash=payload_digest(action_payload),
            request_hash=procurement_request_digest(procurement_request),
            approval_token_hash=token_digest(token),
            status=ApprovalStatus.pending,
            expires_at=expires_at,
        )
        self._session.add(approval)
        await self._session.flush()
        return CreatedApproval(approval=approval, token=token)

    async def issue_and_decide_for_request(
        self,
        *,
        request_id: uuid.UUID,
        actor: User,
        decision: Literal["approved", "rejected"],
        reason: str | None,
    ) -> ApprovalDecision:
        """Atomically issue/reissue and consume a browser approval challenge.

        The plaintext challenge exists only in this stack frame.  The persisted
        value is hashed by ``_create_row`` and ``decide`` performs the ordinary
        role, tenant, expiry, token, payload, request, and workflow checks before
        the transaction is committed.
        """

        if actor.role not in APPROVER_ROLES:
            raise ApprovalPermissionError(
                "Manager, director, or administrator role required"
            )
        procurement_request = await self._request(
            request_id, actor.organization_id, lock=True
        )
        if procurement_request.current_workflow_id is None:
            raise ApprovalConflictError("Request has no active approval workflow")
        workflow = await self._workflow(
            procurement_request.current_workflow_id,
            actor.organization_id,
            lock=True,
        )
        if workflow.procurement_request_id != procurement_request.id:
            raise ApprovalConflictError("Request workflow binding is invalid")
        if workflow.status != WorkflowStatus.awaiting_approval:
            raise ApprovalConflictError("Workflow is not awaiting approval")

        action_payload = self._recommended_action(workflow, procurement_request)
        await self._validate_database_binding(
            workflow, procurement_request, action_payload
        )

        pending = list(
            (
                await self._session.scalars(
                    select(Approval)
                    .where(
                        Approval.workflow_id == workflow.id,
                        Approval.organization_id == actor.organization_id,
                        Approval.status == ApprovalStatus.pending,
                    )
                    .order_by(Approval.created_at, Approval.id)
                    .with_for_update()
                )
            ).all()
        )
        now = utc_now()
        active_pending: list[Approval] = []
        for prior in pending:
            if _aware_utc(prior.expires_at) <= now:
                prior.status = ApprovalStatus.expired
            else:
                active_pending.append(prior)
        if len(active_pending) > 1:
            raise ApprovalConflictError(
                "Workflow has multiple pending approvals and requires administrator review"
            )

        if active_pending:
            approval = active_pending[0]
            if approval.approver_id is not None and approval.approver_id != actor.id:
                raise ApprovalPermissionError("Approval is assigned to another approver")
            token = secrets.token_urlsafe(48)
            approval.approval_token_hash = token_digest(token)
            created = CreatedApproval(approval=approval, token=token)
        else:
            created = await self._create_row(
                workflow=workflow,
                procurement_request=procurement_request,
                requested_by=actor.id,
                approver_id=actor.id,
                action_type="create_purchase_order",
                action_payload=action_payload,
                expires_at=now + timedelta(minutes=5),
            )
        await append_audit_event(
            self._session,
            organization_id=actor.organization_id,
            workflow_id=workflow.id,
            user_id=actor.id,
            event_type=(
                "approval_challenge_reissued" if pending else "approval_challenge_issued"
            ),
            status="completed",
            input_payload={"decision": decision},
            output_summary={
                "approval_id": str(created.approval.id),
                "payload_hash": created.approval.payload_hash,
                "expires_at": created.approval.expires_at.isoformat(),
            },
        )
        return await self.decide(
            approval_id=created.approval.id,
            actor=actor,
            payload=ApprovalDecisionRequest(
                action="approve" if decision == "approved" else "reject",
                approval_token=created.token,
                reason=reason,
            ),
        )

    async def decide(
        self,
        *,
        approval_id: uuid.UUID,
        actor: User,
        payload: ApprovalDecisionRequest,
    ) -> ApprovalDecision:
        if actor.role not in APPROVER_ROLES:
            raise ApprovalPermissionError("Manager, director, or administrator role required")
        approval = await self._approval(approval_id, actor.organization_id, lock=True)
        if approval.approver_id is not None and approval.approver_id != actor.id:
            raise ApprovalPermissionError("Approval is assigned to another approver")
        if approval.status != ApprovalStatus.pending:
            raise ApprovalConflictError("Approval token has already been consumed")
        if _aware_utc(approval.expires_at) <= utc_now():
            approval.status = ApprovalStatus.expired
            await self._session.commit()
            raise ApprovalConflictError("Approval has expired")
        if not secrets.compare_digest(
            approval.approval_token_hash, token_digest(payload.approval_token)
        ):
            raise ApprovalPermissionError("Invalid approval token")
        if not secrets.compare_digest(
            approval.payload_hash, payload_digest(approval.action_payload)
        ):
            raise ApprovalConflictError("Approval payload integrity check failed")

        workflow = await self._workflow(approval.workflow_id, actor.organization_id, lock=True)
        procurement_request = await self._request(
            approval.procurement_request_id, actor.organization_id, lock=True
        )
        if not secrets.compare_digest(
            approval.request_hash, procurement_request_digest(procurement_request)
        ):
            raise ApprovalConflictError("Approval is stale because the request changed")
        if workflow.status != WorkflowStatus.awaiting_approval:
            raise ApprovalConflictError("Workflow is no longer awaiting approval")
        await self._validate_database_binding(
            workflow, procurement_request, approval.action_payload
        )

        edited_action: dict[str, Any] | None = None
        if payload.action == "edit":
            edited_action = self._recalculate_edited_payload(
                workflow,
                procurement_request,
                payload.edited_payload or {},
            )
            await self._validate_database_binding(
                workflow, procurement_request, edited_action
            )

        approval.approver_id = actor.id
        approval.reason = payload.reason
        approval.decided_at = utc_now()
        replacement: CreatedApproval | None = None
        purchase_order: PurchaseOrderDraft | None = None
        if payload.action == "reject":
            approval.status = ApprovalStatus.rejected
            workflow.status = WorkflowStatus.rejected
            procurement_request.status = ProcurementStatus.rejected
            self._update_workflow_approval_state(workflow, "rejected")
        elif payload.action == "edit":
            approval.status = ApprovalStatus.edited
            assert edited_action is not None
            replacement = await self._create_row(
                workflow=workflow,
                procurement_request=procurement_request,
                requested_by=actor.id,
                approver_id=actor.id,
                action_type=approval.action_type,
                action_payload=edited_action,
                expires_at=utc_now() + timedelta(hours=1),
            )
            self._update_workflow_approval_state(workflow, "edited_pending_reapproval")
        else:
            approval.status = ApprovalStatus.approved
            workflow.status = WorkflowStatus.approved
            procurement_request.status = ProcurementStatus.approved
            self._update_workflow_approval_state(workflow, "approved")
            if approval.action_type == "create_purchase_order":
                purchase_order = PurchaseOrderDraft(
                    organization_id=actor.organization_id,
                    procurement_request_id=approval.procurement_request_id,
                    approval_id=approval.id,
                    po_number=f"PO-{str(approval.procurement_request_id)[:8].upper()}-"
                    f"{str(approval.id)[:8].upper()}",
                    payload=deepcopy(approval.action_payload),
                    executed=False,
                )
                self._session.add(purchase_order)
                await self._session.flush()

        await append_audit_event(
            self._session,
            organization_id=actor.organization_id,
            workflow_id=workflow.id,
            user_id=actor.id,
            event_type=f"approval_{payload.action}",
            status="completed",
            input_payload={"approval_id": str(approval.id)},
            output_summary={
                "approval_status": approval.status.value,
                "replacement_approval_id": (
                    str(replacement.approval.id) if replacement else None
                ),
                "purchase_order_id": str(purchase_order.id) if purchase_order else None,
            },
        )
        self._session.add(
            WorkflowCheckpoint(
                organization_id=workflow.organization_id,
                workflow_id=workflow.id,
                version=workflow.state_version,
                state=deepcopy(workflow.state),
                state_hash=state_hash(workflow.state),
                status=workflow.status,
            )
        )
        await self._session.commit()
        return ApprovalDecision(
            approval=approval,
            replacement=replacement,
            purchase_order=purchase_order,
        )

    def _recalculate_edited_payload(
        self,
        workflow: WorkflowRun,
        procurement_request: ProcurementRequest,
        edited_payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Rebuild an edited selection without retaining caller financial fields."""

        selected_vendor_id = edited_payload.get("vendor_id") or edited_payload.get(
            "selected_vendor_id"
        )
        if selected_vendor_id is None:
            raise ApprovalConflictError("Edited approval requires an eligible vendor_id")
        recalculated = self._action_from_ranked_vendor(
            workflow, procurement_request, selected_vendor_id
        )
        for key in ("quotation_id", "currency"):
            if key in edited_payload and str(edited_payload[key]) != str(recalculated[key]):
                raise ApprovalConflictError(
                    "Edited approval fields must match the selected ranked quotation"
                )
        if "amount" in edited_payload and _money(edited_payload["amount"]) != recalculated[
            "amount"
        ]:
            raise ApprovalConflictError(
                "Edited approval amount must match the selected ranked quotation"
            )
        recalculated["recalculated"] = True
        return recalculated

    def _update_workflow_approval_state(self, workflow: WorkflowRun, value: str) -> None:
        state = deepcopy(workflow.state)
        state["approval_status"] = value
        state["status"] = workflow.status.value
        if workflow.status in {WorkflowStatus.approved, WorkflowStatus.rejected}:
            state["completed_at"] = utc_now().isoformat()
            workflow.completed_at = utc_now()
        workflow.state = state
        workflow.state_version += 1

    async def get(self, approval_id: uuid.UUID, organization_id: uuid.UUID) -> Approval:
        return await self._approval(approval_id, organization_id)

    async def list_pending(self, organization_id: uuid.UUID) -> list[Approval]:
        statement = (
            select(Approval)
            .where(
                Approval.organization_id == organization_id,
                Approval.status == ApprovalStatus.pending,
            )
            .order_by(Approval.expires_at, Approval.id)
        )
        return list((await self._session.scalars(statement)).all())

    async def purchase_orders(self, organization_id: uuid.UUID) -> list[PurchaseOrderDraft]:
        statement = (
            select(PurchaseOrderDraft)
            .where(PurchaseOrderDraft.organization_id == organization_id)
            .order_by(PurchaseOrderDraft.created_at.desc(), PurchaseOrderDraft.id.desc())
        )
        return list((await self._session.scalars(statement)).all())

    async def _approval(
        self,
        approval_id: uuid.UUID,
        organization_id: uuid.UUID,
        *,
        lock: bool = False,
    ) -> Approval:
        statement = select(Approval).where(
            Approval.id == approval_id,
            Approval.organization_id == organization_id,
        )
        if lock:
            statement = statement.with_for_update()
        approval = await self._session.scalar(statement)
        if approval is None:
            raise ApprovalNotFoundError("Approval not found")
        return approval

    async def _workflow(
        self,
        workflow_id: uuid.UUID,
        organization_id: uuid.UUID,
        *,
        lock: bool = False,
    ) -> WorkflowRun:
        statement = select(WorkflowRun).where(
            WorkflowRun.id == workflow_id,
            WorkflowRun.organization_id == organization_id,
        )
        if lock:
            statement = statement.with_for_update()
        workflow = await self._session.scalar(statement)
        if workflow is None:
            raise ApprovalNotFoundError("Workflow not found")
        return workflow

    async def _request(
        self,
        request_id: uuid.UUID,
        organization_id: uuid.UUID,
        *,
        lock: bool = False,
    ) -> ProcurementRequest:
        statement = select(ProcurementRequest).where(
            ProcurementRequest.id == request_id,
            ProcurementRequest.organization_id == organization_id,
        )
        if lock:
            statement = statement.with_for_update()
        procurement_request = await self._session.scalar(statement)
        if procurement_request is None:
            raise ApprovalNotFoundError("Procurement request not found")
        return procurement_request
