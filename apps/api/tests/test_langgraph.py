"""Executable LangGraph topology tests."""

from __future__ import annotations

from uuid import uuid4

import pytest
from app.workflow.graph import procurement_graph
from app.workflow.state import create_initial_state


def vendor() -> dict[str, object]:
    return {
        "vendor_id": str(uuid4()),
        "vendor_name": "Northstar",
        "technical_score": 92,
        "commercial_score": 88,
        "delivery_score": 90,
        "risk_score": 85,
        "compliance_score": 95,
        "mandatory_failures": [],
        "missing_fields": [],
        "disputed_fields": [],
        "evidence": [{"field": "total", "page": 1, "excerpt": "Total USD 100"}],
    }


@pytest.mark.asyncio
async def test_langgraph_reaches_human_approval_with_evidence() -> None:
    item = vendor()
    state = create_initial_state(
        workflow_id=str(uuid4()),
        organization_id=str(uuid4()),
        procurement_request_id=str(uuid4()),
        user_id=str(uuid4()),
        request_text="Purchase secure laptops",
        requirements=[{"name": "RAM", "priority": "mandatory"}],
        vendors=[item],
        quotations={str(item["vendor_id"]): {"missing_fields": [], "disputed_fields": []}},
        max_iterations=8,
    )

    result = await procurement_graph.ainvoke(state)

    assert result["status"] == "awaiting_approval"
    assert result["approval_required"] is True
    assert result["ranking"][0]["vendor_id"] == item["vendor_id"]
    assert result["recommendation"]["evidence"][0]["page"] == 1


@pytest.mark.asyncio
async def test_langgraph_pauses_for_conflicting_evidence() -> None:
    item = vendor()
    vendor_id = str(item["vendor_id"])
    state = create_initial_state(
        workflow_id=str(uuid4()),
        organization_id=str(uuid4()),
        procurement_request_id=str(uuid4()),
        user_id=str(uuid4()),
        request_text="Purchase secure laptops",
        requirements=[{"name": "Warranty", "priority": "mandatory"}],
        vendors=[item],
        quotations={
            vendor_id: {
                "missing_fields": [],
                "disputed_fields": [],
                "repeated_fields": {
                    "warranty": [
                        {"value": "12 months", "page": 1},
                        {"value": "36 months", "page": 3},
                    ]
                },
            }
        },
        max_iterations=8,
    )

    result = await procurement_graph.ainvoke(state)

    assert result["status"] == "clarification_required"
    assert result["conflicts"][0]["field"] == "warranty"
    assert result["clarification_requests"][0]["status"] == "awaiting_approval"
