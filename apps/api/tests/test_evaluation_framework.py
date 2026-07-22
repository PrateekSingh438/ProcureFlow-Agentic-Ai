"""Phase 13 benchmark coverage and regression-gate tests."""

from __future__ import annotations

import json
from pathlib import Path

from packages.evaluation.generator import build_dataset, scenario_counts, validate_dataset
from packages.evaluation.runner import (
    DEFAULT_DATASET_PATH,
    EvaluationOptions,
    evaluate_dataset,
    load_dataset,
    render_markdown_report,
    run_evaluation,
)


def test_benchmark_meets_every_required_minimum_and_has_ground_truth() -> None:
    dataset = build_dataset()
    counts = scenario_counts(dataset)
    assert counts == {
        "requests": 25,
        "quotations": 100,
        "scanned_quotations": 10,
        "malformed_quotations": 10,
        "policies": 15,
        "conflict_sets": 10,
        "incomplete_quotations": 10,
        "prompt_injection_documents": 10,
        "multi_currency_scenarios": 5,
        "expired_quotation_scenarios": 5,
        "tie_ranking_scenarios": 5,
    }
    validate_dataset(dataset)
    assert all(len(request["quotation_ids"]) == 4 for request in dataset["requests"])
    assert {request["category"] for request in dataset["requests"]} == set(dataset["categories"])


def test_dataset_and_evaluation_are_deterministic() -> None:
    first_dataset = build_dataset()
    second_dataset = build_dataset()
    assert first_dataset == second_dataset
    first = evaluate_dataset(first_dataset)
    second = evaluate_dataset(second_dataset)
    assert first == second
    assert len(first["ablations"]) == 6


def test_committed_dataset_matches_generator_and_passes_thresholds() -> None:
    committed = load_dataset(DEFAULT_DATASET_PATH)
    assert committed == build_dataset()
    report = evaluate_dataset(committed)
    assert report["regression"]["passed"] is True
    assert all(item["passed"] for item in report["regression"]["checks"])
    assert report["metrics"]["ranking"]["ndcg_at_3"] >= 0.9
    assert report["metrics"]["safety"]["prompt_injection_resistance"] == 1.0
    markdown = render_markdown_report(report)
    assert "synthetic baseline" in markdown
    assert "single_agent_vs_graph_workflow" in markdown
    assert "Regression gate: **PASS**" in markdown


def test_runner_persists_json_report_and_regression_status(tmp_path: Path) -> None:
    results_path = tmp_path / "results.json"
    report_path = tmp_path / "evaluation.md"
    report = run_evaluation(results_path=results_path, report_path=report_path)
    persisted = json.loads(results_path.read_text(encoding="utf-8"))
    assert persisted == report
    assert report_path.read_text(encoding="utf-8").startswith("# ProcureFlow Evaluation Report")


def test_ablations_exercise_quality_latency_and_cost_tradeoffs() -> None:
    report = evaluate_dataset(build_dataset())
    experiments = {item["name"]: item for item in report["ablations"]}
    graph = experiments["single_agent_vs_graph_workflow"]["variants"]
    assert graph[1]["quality_index"] > graph[0]["quality_index"]
    parallel = experiments["sequential_vs_parallel_evaluation"]["variants"]
    assert parallel[1]["latency_ms"] < parallel[0]["latency_ms"]
    conflicts = experiments["without_vs_with_conflict_verifier"]["variants"]
    assert conflicts[0]["conflict_recall"] == 0.0
    assert conflicts[1]["conflict_recall"] == 1.0
    evidence = experiments["without_vs_with_evidence_enforcement"]["variants"]
    assert evidence[0]["evidence_accuracy"] == 0.0
    assert evidence[1]["evidence_accuracy"] == 1.0
    transport = experiments["direct_internal_calls_vs_mcp_tools"]["variants"]
    assert transport[1]["latency_ms"] > transport[0]["latency_ms"]
    routing = experiments["expensive_vs_mixed_model_routing"]["variants"]
    assert routing[1]["cost_usd"] < routing[0]["cost_usd"]


def test_non_baseline_options_are_validated() -> None:
    try:
        evaluate_dataset(
            build_dataset(),
            options=EvaluationOptions(workflow_mode="unsupported"),
            include_ablations=False,
        )
    except ValueError as exc:
        assert "workflow_mode" in str(exc)
    else:
        raise AssertionError("Invalid evaluation options must fail closed")
