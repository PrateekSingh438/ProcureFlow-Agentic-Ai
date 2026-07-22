# ruff: noqa: E402
"""Contract and failure-injection tests for the five independent MCP services."""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest
from pydantic import BaseModel, ConfigDict

MCP_ROOT = Path(__file__).resolve().parents[3] / "mcp-servers"
sys.path.insert(0, str(MCP_ROOT))

from procureflow_mcp.communication_server import CommunicationService
from procureflow_mcp.communication_server import (
    build_server as build_communication_server,
)
from procureflow_mcp.contracts import READ_ROLES, Credential, ErrorCode
from procureflow_mcp.policy_server import PolicyService
from procureflow_mcp.policy_server import build_server as build_policy_server
from procureflow_mcp.procurement_server import (
    ProcurementService,
)
from procureflow_mcp.procurement_server import (
    build_server as build_procurement_server,
)
from procureflow_mcp.quotation_server import (
    QuotationService,
)
from procureflow_mcp.quotation_server import (
    build_server as build_quotation_server,
)
from procureflow_mcp.runtime import SlidingWindowRateLimiter, ToolRuntime
from procureflow_mcp.vendor_server import (
    DEMO_VENDOR_ID,
    VendorService,
)
from procureflow_mcp.vendor_server import (
    build_server as build_vendor_server,
)


def credential(token: str) -> dict[str, str]:
    return {"bearer_token": token}


def assert_error(response: Any, code: ErrorCode, *, retryable: bool) -> None:
    assert response.success is False
    assert response.data is None
    assert response.error is not None
    assert response.error.code == code
    assert response.error.retryable is retryable
    assert response.error.correlation_id == response.meta.correlation_id


@pytest.mark.asyncio
async def test_every_server_exposes_narrow_typed_tools_and_health() -> None:
    expected = {
        build_vendor_server(): {
            "health",
            "search_vendors",
            "get_vendor_profile",
            "get_vendor_history",
            "get_previous_orders",
            "get_vendor_performance",
            "check_vendor_eligibility",
            "update_vendor_status",
        },
        build_quotation_server(): {
            "health",
            "register_quotation",
            "get_quotation",
            "extract_quotation_fields",
            "get_quotation_evidence",
            "compare_quotations",
            "validate_quotation_totals",
            "flag_missing_fields",
        },
        build_policy_server(): {
            "health",
            "get_procurement_policy",
            "check_budget_authority",
            "get_required_approvers",
            "check_mandatory_policy_rules",
            "get_scoring_policy",
        },
        build_procurement_server(): {
            "health",
            "create_procurement_request",
            "get_procurement_request",
            "save_vendor_evaluation",
            "submit_for_approval",
            "create_purchase_order_draft",
            "get_workflow_status",
        },
        build_communication_server(): {
            "health",
            "create_clarification_draft",
            "send_clarification_request",
            "get_vendor_responses",
            "attach_response_to_request",
        },
    }

    for server, tool_names in expected.items():
        tools = await server.list_tools()
        assert {tool.name for tool in tools} == tool_names
        for tool in tools:
            assert tool.inputSchema["type"] == "object"
            assert "request" in tool.inputSchema["properties"]
            request_ref = tool.inputSchema["properties"]["request"]["$ref"].split("/")[-1]
            assert tool.inputSchema["$defs"][request_ref]["additionalProperties"] is False
            if tool.name != "health":
                credential_schema = tool.inputSchema["$defs"]["Credential"]
                token_schema = credential_schema["properties"]["bearer_token"]
                assert token_schema["writeOnly"] is True


@pytest.mark.asyncio
async def test_health_tool_returns_structured_success_envelope() -> None:
    _blocks, structured = cast(
        tuple[list[Any], dict[str, Any]],
        await build_vendor_server().call_tool(
            "health", {"request": {"include_dependencies": True}}
        ),
    )

    assert structured is not None
    assert structured["success"] is True
    assert structured["data"]["status"] == "healthy"
    assert structured["error"] is None
    assert structured["meta"]["correlation_id"]


@pytest.mark.asyncio
async def test_invalid_and_missing_credentials_are_unauthorized() -> None:
    service = VendorService()

    invalid = await service.search_vendors({}, credential("invalid-token"))
    missing = await service.search_vendors({}, {})

    assert_error(invalid, ErrorCode.UNAUTHORIZED, retryable=False)
    assert_error(missing, ErrorCode.UNAUTHORIZED, retryable=False)


@pytest.mark.asyncio
async def test_invalid_input_has_non_retryable_structured_error() -> None:
    response = await VendorService().search_vendors(
        {"limit": 0, "offset": -1}, credential("demo-officer-token")
    )

    assert_error(response, ErrorCode.INVALID_ARGUMENT, retryable=False)
    assert response.error is not None
    assert len(response.error.details["validation_errors"]) == 2


@pytest.mark.asyncio
async def test_permission_denial_and_cross_organization_reads_are_safe() -> None:
    service = VendorService()

    denied = await service.update_vendor_status(
        {"vendor_id": str(DEMO_VENDOR_ID), "status": "blocked", "reason": "Failed review"},
        credential("demo-requester-token"),
    )
    hidden = await service.get_vendor_profile(
        {"vendor_id": str(DEMO_VENDOR_ID)}, credential("other-org-admin-token")
    )

    assert_error(denied, ErrorCode.FORBIDDEN, retryable=False)
    assert_error(hidden, ErrorCode.RESOURCE_NOT_FOUND, retryable=False)


class RuntimeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: int


@pytest.mark.asyncio
async def test_timeout_is_bounded_and_retryable() -> None:
    runtime = ToolRuntime("slow-test", timeout_seconds=0.01)

    async def slow_handler(_request: RuntimeInput, _identity: Any) -> dict[str, Any]:
        await asyncio.sleep(1)
        return {"never": "returned"}

    response = await runtime.invoke(
        "slow_operation",
        RuntimeInput,
        {"value": 1},
        credential("demo-admin-token"),
        READ_ROLES,
        slow_handler,
    )

    assert_error(response, ErrorCode.TIMEOUT, retryable=True)


@pytest.mark.asyncio
async def test_invalid_handler_output_is_an_internal_contract_failure() -> None:
    runtime = ToolRuntime("invalid-output-test")

    async def invalid_handler(_request: RuntimeInput, _identity: Any) -> dict[str, Any]:
        return cast(dict[str, Any], "not-an-object")

    response = await runtime.invoke(
        "invalid_output",
        RuntimeInput,
        {"value": 1},
        credential("demo-admin-token"),
        READ_ROLES,
        invalid_handler,
    )

    assert_error(response, ErrorCode.INTERNAL_ERROR, retryable=False)


@pytest.mark.asyncio
async def test_quotation_registration_is_idempotent_and_detects_duplicate_document() -> None:
    service = QuotationService()
    payload = {
        "vendor_id": str(uuid4()),
        "procurement_request_id": str(uuid4()),
        "document_id": str(uuid4()),
        "idempotency_key": "quotation-key-001",
    }

    first = await service.register_quotation(payload, credential("demo-officer-token"))
    duplicate = await service.register_quotation(payload, credential("demo-officer-token"))
    conflicting = await service.register_quotation(
        {**payload, "idempotency_key": "quotation-key-002"},
        credential("demo-officer-token"),
    )

    assert first.success is True
    assert first.data is not None
    assert duplicate.success is True
    assert duplicate.data is not None
    assert duplicate.data["quotation_id"] == first.data["quotation_id"]
    assert duplicate.data["duplicate"] is True
    assert_error(conflicting, ErrorCode.CONFLICT, retryable=False)


@pytest.mark.asyncio
async def test_quotation_extraction_includes_evidence_and_checks_totals() -> None:
    service = QuotationService()
    registration = await service.register_quotation(
        {
            "vendor_id": str(uuid4()),
            "procurement_request_id": str(uuid4()),
            "document_id": str(uuid4()),
            "idempotency_key": "quotation-evidence-001",
        },
        credential("demo-officer-token"),
    )
    assert registration.data is not None
    quotation_id = registration.data["quotation_id"]

    extracted = await service.extract_quotation_fields(
        {"quotation_id": quotation_id}, credential("demo-officer-token")
    )
    evidence = await service.get_quotation_evidence(
        {"quotation_id": quotation_id, "field_name": "total"},
        credential("demo-officer-token"),
    )
    totals = await service.validate_quotation_totals(
        {"quotation_id": quotation_id}, credential("demo-officer-token")
    )

    assert extracted.success is True
    assert evidence.data is not None
    assert evidence.data["evidence"]["page"] == 1
    assert evidence.data["evidence"]["confidence"] > 0.9
    assert totals.data is not None
    assert totals.data["valid"] is True


@pytest.mark.asyncio
async def test_ocr_partial_dependency_failure_is_retryable() -> None:
    service = QuotationService()
    registration = await service.register_quotation(
        {
            "vendor_id": str(uuid4()),
            "procurement_request_id": str(uuid4()),
            "document_id": str(uuid4()),
            "idempotency_key": "quotation-ocr-0001",
        },
        credential("demo-officer-token"),
    )
    assert registration.data is not None
    quotation_id = registration.data["quotation_id"]
    target = next(
        record for record in service.store.quotations.values() if str(record.id) == quotation_id
    )
    target.ocr_required = True
    service.store.ocr_available = False

    response = await service.extract_quotation_fields(
        {"quotation_id": quotation_id}, credential("demo-officer-token")
    )

    assert_error(response, ErrorCode.DEPENDENCY_UNAVAILABLE, retryable=True)
    assert response.error is not None
    assert response.error.details["partial_result"] == "document_registered"


@pytest.mark.asyncio
async def test_policy_is_versioned_effective_and_organization_scoped() -> None:
    service = PolicyService()
    payload = {
        "category": "office-equipment",
        "organization_id": "org-demo",
        "as_of": "2026-07-21",
    }

    response = await service.get_procurement_policy(payload, credential("demo-manager-token"))
    forbidden = await service.get_procurement_policy(payload, credential("other-org-admin-token"))

    assert response.success is True
    assert response.data is not None
    assert response.data["version"] == 1
    assert response.data["effective_from"] == "2025-01-01"
    assert_error(forbidden, ErrorCode.FORBIDDEN, retryable=False)


@pytest.mark.asyncio
async def test_procurement_writes_are_idempotent_and_state_checked() -> None:
    service = ProcurementService()
    payload = {
        "title": "Replace engineering workstations",
        "description": "Purchase ten supported workstations for the engineering team.",
        "category": "office-equipment",
        "quantity": 10,
        "budget": "500000.00",
        "currency": "INR",
        "deadline": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        "idempotency_key": "request-create-001",
    }

    first = await service.create_procurement_request(payload, credential("demo-requester-token"))
    duplicate = await service.create_procurement_request(
        payload, credential("demo-requester-token")
    )
    assert first.data is not None
    assert duplicate.data is not None
    assert duplicate.data["request_id"] == first.data["request_id"]
    assert duplicate.data["duplicate"] is True

    changed_payload = {**payload, "quantity": 11}
    conflict = await service.create_procurement_request(
        changed_payload, credential("demo-requester-token")
    )
    premature_po = await service.create_purchase_order_draft(
        {
            "request_id": first.data["request_id"],
            "vendor_id": str(uuid4()),
            "idempotency_key": "premature-po-001",
        },
        credential("demo-manager-token"),
    )

    assert_error(conflict, ErrorCode.CONFLICT, retryable=False)
    assert_error(premature_po, ErrorCode.CONFLICT, retryable=False)


@pytest.mark.asyncio
async def test_communication_requires_human_approval_and_reports_partial_delivery() -> None:
    service = CommunicationService()
    draft = await service.create_clarification_draft(
        {
            "vendor_id": str(uuid4()),
            "questions": ["Please confirm the delivery date."],
            "idempotency_key": "clarify-draft-001",
        },
        credential("demo-officer-token"),
    )
    assert draft.data is not None
    draft_id = draft.data["draft_id"]

    not_approved = await service.send_clarification_request(
        {
            "draft_id": draft_id,
            "human_approved": False,
            "idempotency_key": "clarify-send-001",
        },
        credential("demo-manager-token"),
    )
    unauthorized_role = await service.send_clarification_request(
        {
            "draft_id": draft_id,
            "human_approved": True,
            "idempotency_key": "clarify-send-002",
        },
        credential("demo-requester-token"),
    )
    service.store.delivery_available = False
    partial = await service.send_clarification_request(
        {
            "draft_id": draft_id,
            "human_approved": True,
            "idempotency_key": "clarify-send-003",
        },
        credential("demo-manager-token"),
    )

    assert_error(not_approved, ErrorCode.FORBIDDEN, retryable=False)
    assert_error(unauthorized_role, ErrorCode.FORBIDDEN, retryable=False)
    assert_error(partial, ErrorCode.DEPENDENCY_UNAVAILABLE, retryable=True)
    assert partial.error is not None
    assert partial.error.details["partial_result"] == "human_approval_recorded"


@pytest.mark.asyncio
async def test_mock_communication_is_idempotent_and_rate_limited() -> None:
    service = CommunicationService(limiter=SlidingWindowRateLimiter(limit=1))

    async def create_draft(index: int) -> str:
        response = await service.create_clarification_draft(
            {
                "vendor_id": str(uuid4()),
                "questions": [f"Confirm delivery option {index}."],
                "idempotency_key": f"rate-draft-{index:04d}",
            },
            credential("demo-officer-token"),
        )
        assert response.data is not None
        return cast(str, response.data["draft_id"])

    first_draft = await create_draft(1)
    second_draft = await create_draft(2)
    first_payload = {
        "draft_id": first_draft,
        "human_approved": True,
        "idempotency_key": "rate-send-0001",
    }
    first = await service.send_clarification_request(
        first_payload, credential("demo-manager-token")
    )
    duplicate = await service.send_clarification_request(
        first_payload, credential("demo-manager-token")
    )
    limited = await service.send_clarification_request(
        {
            "draft_id": second_draft,
            "human_approved": True,
            "idempotency_key": "rate-send-0002",
        },
        credential("demo-manager-token"),
    )

    assert first.success is True
    assert duplicate.data is not None
    assert duplicate.data["duplicate"] is True
    assert len(service.store.mock_inbox) == 1
    assert_error(limited, ErrorCode.RATE_LIMITED, retryable=True)


def test_credentials_never_serialize_the_bearer_secret() -> None:
    parsed = Credential.model_validate({"bearer_token": "top-secret-demo-token"})

    assert "top-secret-demo-token" not in str(parsed)
    assert parsed.model_dump()["bearer_token"] != "top-secret-demo-token"
