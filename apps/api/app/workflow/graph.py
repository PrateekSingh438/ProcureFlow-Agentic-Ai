"""Executable LangGraph topology for the deterministic procurement workflow.

The SQL workflow service executes the same bounded node semantics one transition at a time so it
can commit an application checkpoint and audit event after every node. This compiled graph is the
portable orchestration form used by workers, evaluation, and topology tests.
"""

from __future__ import annotations

from typing import Any, Literal

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.workflow.conflicts import detect_conflicts, generate_clarifications
from app.workflow.evaluation import evaluate_vendors
from app.workflow.scoring import ScoreResult, build_recommendation, calculate_score, rank_vendors
from app.workflow.state import ProcurementGraphState

NodeUpdate = dict[str, Any]


def initialize_workflow(state: ProcurementGraphState) -> NodeUpdate:
    return {
        "normalized_request": {
            "text": " ".join(state["request_text"].split()),
            "requirement_count": len(state["requirements"]),
        },
        "current_node": "extract_requirements",
    }


def extract_requirements(state: ProcurementGraphState) -> NodeUpdate:
    return {"requirements": state["requirements"], "current_node": "validate_requirements"}


def validate_requirements_node(state: ProcurementGraphState) -> NodeUpdate:
    missing = list(state["missing_information"])
    if not state["requirements"]:
        missing.append({"field": "requirements", "reason": "No requirements supplied"})
    return {"missing_information": missing, "current_node": "load_vendor_context"}


def load_vendor_context(state: ProcurementGraphState) -> NodeUpdate:
    if not state["vendors"]:
        return {
            "errors": [*state["errors"], {"code": "no_eligible_vendors"}],
            "status": "failed",
            "current_node": "fail_safely",
        }
    return {"vendor_ids": [str(item["vendor_id"]) for item in state["vendors"]]}


def extract_quotation(state: ProcurementGraphState) -> NodeUpdate:
    quotation_ids = [
        str(item.get("quotation_id"))
        for item in state["extracted_quotations"].values()
        if item.get("quotation_id")
    ]
    return {"quotation_ids": quotation_ids, "current_node": "verify_extracted_fields"}


def verify_extracted_fields(state: ProcurementGraphState) -> NodeUpdate:
    missing = list(state["missing_information"])
    for vendor_id, quotation in state["extracted_quotations"].items():
        for field_name in quotation.get("missing_fields", []):
            missing.append({"vendor_id": vendor_id, "field": field_name})
    return {"missing_information": missing, "current_node": "evaluate_vendors"}


async def evaluate_vendor_subgraphs(state: ProcurementGraphState) -> NodeUpdate:
    evaluations, failures = await evaluate_vendors(state["vendors"], concurrency_limit=4)
    return {
        "vendor_evaluations": evaluations,
        "errors": [*state["errors"], *failures],
        "current_node": "detect_conflicts",
    }


def detect_conflicts_node(state: ProcurementGraphState) -> NodeUpdate:
    conflicts = detect_conflicts(state["extracted_quotations"])
    return {"conflicts": conflicts, "current_node": "generate_clarifications"}


def _after_conflicts(state: ProcurementGraphState) -> Literal["clarify", "score"]:
    missing = any(item.get("field") != "requirements" for item in state["missing_information"])
    return "clarify" if state["conflicts"] or missing else "score"


def generate_clarification_questions(state: ProcurementGraphState) -> NodeUpdate:
    questions = generate_clarifications(
        state["extracted_quotations"],
        state["conflicts"],
        state["clarification_requests"],
        attempt=0,
        maximum_attempts=2,
    )
    return {
        "clarification_requests": [*state["clarification_requests"], *questions],
        "status": "clarification_required",
        "current_node": "await_clarification",
    }


def calculate_scores(state: ProcurementGraphState) -> NodeUpdate:
    evaluations = dict(state["vendor_evaluations"])
    for vendor in state["vendors"]:
        vendor_id = str(vendor["vendor_id"])
        if evaluations.get(vendor_id, {}).get("status") == "completed":
            evaluations[vendor_id] = {
                "status": "completed",
                **calculate_score(vendor, vendor.get("weights")).as_dict(),
            }
    return {"vendor_evaluations": evaluations, "current_node": "rank_vendors"}


def rank_vendor_results(state: ProcurementGraphState) -> NodeUpdate:
    score_results: list[ScoreResult] = []
    for vendor in state["vendors"]:
        vendor_id = str(vendor["vendor_id"])
        if state["vendor_evaluations"].get(vendor_id, {}).get("status") == "completed":
            score_results.append(calculate_score(vendor, vendor.get("weights")))
    return {"ranking": rank_vendors(score_results), "current_node": "recommend"}


def generate_recommendation_node(state: ProcurementGraphState) -> NodeUpdate:
    results = [calculate_score(vendor, vendor.get("weights")) for vendor in state["vendors"]]
    return {
        "recommendation": build_recommendation(state["ranking"], results),
        "current_node": "request_human_approval",
    }


def request_human_approval(state: ProcurementGraphState) -> NodeUpdate:
    return {
        "approval_required": True,
        "approval_status": "pending",
        "status": "awaiting_approval",
        "current_node": "await_approval",
    }


def fail_safely(state: ProcurementGraphState) -> NodeUpdate:
    errors = state["errors"] or [{"code": "workflow_failed"}]
    return {"errors": errors, "status": "failed", "current_node": "failed"}


def build_procurement_graph() -> CompiledStateGraph[ProcurementGraphState, Any, Any, Any]:
    """Compile the bounded graph; external writes remain behind the approval interrupt."""

    graph = StateGraph(ProcurementGraphState)
    graph.add_node("initialize_workflow", initialize_workflow)
    graph.add_node("extract_requirements", extract_requirements)
    graph.add_node("validate_requirements", validate_requirements_node)
    graph.add_node("load_vendor_context", load_vendor_context)
    graph.add_node("extract_quotation", extract_quotation)
    graph.add_node("verify_extracted_fields", verify_extracted_fields)
    graph.add_node("evaluate_vendor_subgraphs", evaluate_vendor_subgraphs)
    graph.add_node("detect_conflicts", detect_conflicts_node)
    graph.add_node("generate_clarifications", generate_clarification_questions)
    graph.add_node("calculate_scores", calculate_scores)
    graph.add_node("rank_vendors", rank_vendor_results)
    graph.add_node("generate_recommendation", generate_recommendation_node)
    graph.add_node("request_human_approval", request_human_approval)
    graph.add_node("fail_safely", fail_safely)

    graph.add_edge(START, "initialize_workflow")
    graph.add_edge("initialize_workflow", "extract_requirements")
    graph.add_edge("extract_requirements", "validate_requirements")
    graph.add_edge("validate_requirements", "load_vendor_context")
    graph.add_conditional_edges(
        "load_vendor_context",
        lambda state: "fail" if state["status"] == "failed" else "continue",
        {"fail": "fail_safely", "continue": "extract_quotation"},
    )
    graph.add_edge("extract_quotation", "verify_extracted_fields")
    graph.add_edge("verify_extracted_fields", "evaluate_vendor_subgraphs")
    graph.add_edge("evaluate_vendor_subgraphs", "detect_conflicts")
    graph.add_conditional_edges(
        "detect_conflicts",
        _after_conflicts,
        {"clarify": "generate_clarifications", "score": "calculate_scores"},
    )
    graph.add_edge("generate_clarifications", END)
    graph.add_edge("calculate_scores", "rank_vendors")
    graph.add_edge("rank_vendors", "generate_recommendation")
    graph.add_edge("generate_recommendation", "request_human_approval")
    graph.add_edge("request_human_approval", END)
    graph.add_edge("fail_safely", END)
    return graph.compile()


procurement_graph = build_procurement_graph()
