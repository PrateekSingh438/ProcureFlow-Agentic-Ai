"""Strongly typed, JSON-safe state shared by every procurement graph node."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, TypedDict, cast

STATE_SCHEMA_VERSION = 1


class WorkflowStateError(ValueError):
    """A persisted checkpoint is missing required or internally consistent state."""


class ProcurementGraphState(TypedDict):
    schema_version: int
    workflow_id: str
    organization_id: str
    procurement_request_id: str
    user_id: str
    request_text: str
    normalized_request: dict[str, Any] | None
    requirements: list[dict[str, Any]]
    vendors: list[dict[str, Any]]
    vendor_ids: list[str]
    quotation_ids: list[str]
    canonical_quotation_ids: list[str]
    trusted_input_hash: str
    extracted_quotations: dict[str, dict[str, Any]]
    vendor_evaluations: dict[str, dict[str, Any]]
    missing_information: list[dict[str, Any]]
    conflicts: list[dict[str, Any]]
    clarification_requests: list[dict[str, Any]]
    ranking: list[dict[str, Any]]
    recommendation: dict[str, Any] | None
    approval_required: bool
    approval_status: str | None
    errors: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    iteration_count: int
    tool_call_count: int
    token_usage: dict[str, int]
    started_at: str
    completed_at: str | None
    current_node: str
    status: str
    max_iterations: int


def create_initial_state(
    *,
    workflow_id: str,
    organization_id: str,
    procurement_request_id: str,
    user_id: str,
    request_text: str,
    requirements: list[dict[str, Any]],
    vendors: list[dict[str, Any]],
    quotations: dict[str, dict[str, Any]],
    max_iterations: int,
) -> ProcurementGraphState:
    """Create one complete checkpoint; callers never depend on implicit keys."""

    now = datetime.now(UTC).isoformat()
    return ProcurementGraphState(
        schema_version=STATE_SCHEMA_VERSION,
        workflow_id=workflow_id,
        organization_id=organization_id,
        procurement_request_id=procurement_request_id,
        user_id=user_id,
        request_text=request_text,
        normalized_request=None,
        requirements=requirements,
        vendors=vendors,
        vendor_ids=[str(item["vendor_id"]) for item in vendors],
        quotation_ids=[],
        canonical_quotation_ids=[],
        trusted_input_hash="",
        extracted_quotations=quotations,
        vendor_evaluations={},
        missing_information=[],
        conflicts=[],
        clarification_requests=[],
        ranking=[],
        recommendation=None,
        approval_required=True,
        approval_status=None,
        errors=[],
        warnings=[],
        iteration_count=0,
        tool_call_count=0,
        token_usage={"input": 0, "output": 0},
        started_at=now,
        completed_at=None,
        current_node="initialize",
        status="running",
        max_iterations=max_iterations,
    )


def validate_state(raw_state: dict[str, Any]) -> ProcurementGraphState:
    """Validate persisted state before resuming so corruption fails closed."""

    required_types: dict[str, type[Any]] = {
        "workflow_id": str,
        "organization_id": str,
        "procurement_request_id": str,
        "user_id": str,
        "request_text": str,
        "requirements": list,
        "vendors": list,
        "quotation_ids": list,
        "canonical_quotation_ids": list,
        "trusted_input_hash": str,
        "extracted_quotations": dict,
        "vendor_evaluations": dict,
        "clarification_requests": list,
        "ranking": list,
        "errors": list,
        "warnings": list,
        "iteration_count": int,
        "max_iterations": int,
        "current_node": str,
        "status": str,
    }
    if raw_state.get("schema_version") != STATE_SCHEMA_VERSION:
        raise WorkflowStateError("Unsupported workflow checkpoint schema")
    for key, expected_type in required_types.items():
        if not isinstance(raw_state.get(key), expected_type):
            raise WorkflowStateError(f"Invalid workflow checkpoint field: {key}")
    iteration_count = raw_state["iteration_count"]
    maximum = raw_state["max_iterations"]
    if isinstance(iteration_count, bool) or iteration_count < 0:
        raise WorkflowStateError("Invalid workflow iteration count")
    if isinstance(maximum, bool) or maximum < 1 or maximum > 100:
        raise WorkflowStateError("Invalid workflow iteration limit")
    return cast(ProcurementGraphState, raw_state)


def canonical_json(value: Any) -> str:
    """Produce the stable representation used by checkpoints and approvals."""

    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def state_hash(state: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(state).encode("utf-8")).hexdigest()
