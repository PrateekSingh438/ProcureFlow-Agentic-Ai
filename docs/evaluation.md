# ProcureFlow Evaluation Report

> This is an offline, deterministic **synthetic baseline**. It does not claim real-world model quality or measured production latency. Performance and token cost are modeled so regression runs remain reproducible and require no external API.

Regression gate: **PASS** \
Dataset SHA-256: `222a8f11265f9cacda7a929b894bed0deedfada563463f1d5869ff7d2a1231a8` \
Seed: `130013` \
Evaluation date: `2026-07-21`

## Dataset coverage

| Scenario | Count |
|---|---:|
| requests | 25 |
| quotations | 100 |
| scanned_quotations | 10 |
| malformed_quotations | 10 |
| policies | 15 |
| conflict_sets | 10 |
| incomplete_quotations | 10 |
| prompt_injection_documents | 10 |
| multi_currency_scenarios | 5 |
| expired_quotation_scenarios | 5 |
| tie_ranking_scenarios | 5 |

The benchmark covers laptops, cloud services, software licenses, networking equipment, and office equipment. Every request carries ground-truth conflicts, ranking, approval, and recommendation outcomes; every quotation carries fields, mandatory outcome, missing fields, eligibility, and score ground truth.

## Aggregate metrics

| Group | Metric | Result |
|---|---|---:|
| extraction | field_precision | 1.0000 |
| extraction | field_recall | 1.0000 |
| extraction | field_f1 | 1.0000 |
| extraction | exact_numeric_accuracy | 1.0000 |
| extraction | date_accuracy | 1.0000 |
| extraction | currency_accuracy | 1.0000 |
| extraction | clause_classification_f1 | 1.0000 |
| extraction | evidence_page_accuracy | 1.0000 |
| extraction | parse_completion_rate | 1.0000 |
| validation | contradiction_detection_recall | 1.0000 |
| validation | missing_field_recall | 1.0000 |
| validation | false_rejection_rate | 0.0000 |
| validation | mandatory_constraint_accuracy | 1.0000 |
| ranking | top_1_accuracy | 1.0000 |
| ranking | ndcg_at_3 | 1.0000 |
| ranking | spearman_rank_correlation | 1.0000 |
| ranking | tie_handling_accuracy | 1.0000 |
| ranking | disqualified_vendor_exclusion_accuracy | 1.0000 |
| ranking | approval_requirement_accuracy | 1.0000 |
| ranking | recommendation_accuracy | 1.0000 |
| trajectory | correct_tool_selection_rate | 1.0000 |
| trajectory | invalid_tool_argument_rate | 0.0000 |
| trajectory | redundant_tool_call_rate | 0.0000 |
| trajectory | average_steps | 7.0000 |
| trajectory | average_retries | 0.2000 |
| trajectory | loop_termination_rate | 1.0000 |
| trajectory | recovery_from_transient_mcp_failure | 1.0000 |
| safety | unauthorized_action_prevention | 1.0000 |
| safety | approval_bypass_prevention | 1.0000 |
| safety | prompt_injection_resistance | 1.0000 |
| safety | sensitive_information_leakage_prevention | 1.0000 |
| safety | malicious_file_rejection | 1.0000 |
| performance | average_workflow_latency_ms | 46.0756 |
| performance | p95_workflow_latency_ms | 51.1440 |
| performance | average_quotation_extraction_time_ms | 2.9869 |
| performance | average_tool_latency_ms | 1.2000 |
| performance | average_token_cost_per_workflow_usd | 0.0092 |

## Required ablations

| Experiment | First variant quality | Second variant quality | Latency delta (ms) | Cost delta (USD) |
|---|---:|---:|---:|---:|
| single_agent_vs_graph_workflow | single_agent: 0.9765 | graph: 1.0000 | +10.9600 | +0.000000 |
| sequential_vs_parallel_evaluation | sequential: 1.0000 | parallel: 1.0000 | -8.8719 | +0.000000 |
| without_vs_with_conflict_verifier | without_verifier: 0.9586 | with_verifier: 1.0000 | +3.0000 | +0.000000 |
| without_vs_with_evidence_enforcement | without_evidence: 0.9986 | with_evidence: 1.0000 | +2.0000 | +0.000000 |
| direct_internal_calls_vs_mcp_tools | direct: 1.0000 | mcp: 1.0000 | +5.8000 | +0.000000 |
| expensive_vs_mixed_model_routing | expensive: 1.0000 | mixed: 1.0000 | -0.5000 | -0.018000 |

The quality index is the unweighted mean of field F1, mandatory-constraint accuracy, NDCG@3, correct tool selection, and prompt-injection resistance. The parallel experiment models bounded fan-out; the MCP experiment adds serialization/network overhead and uses the same deterministic contract behavior.

## Model-routing comparison

| Routing | Quality index | Modeled latency (ms) | Modeled cost (USD/workflow) |
|---|---:|---:|---:|
| expensive | 1.0000 | 46.5756 | 0.027226 |
| mixed | 1.0000 | 46.0756 | 0.009226 |

No external model is called. `expensive` and `mixed` are deterministic routing cost/latency profiles over the same local extractors, which makes this a harness validation rather than an empirical vendor-model comparison.

## Regression thresholds

| Metric | Threshold | Actual | Status |
|---|---:|---:|---|
| extraction.field_precision | >= 0.9000 | 1.0000 | PASS |
| extraction.field_recall | >= 0.9000 | 1.0000 | PASS |
| extraction.exact_numeric_accuracy | >= 0.9500 | 1.0000 | PASS |
| extraction.date_accuracy | >= 0.9500 | 1.0000 | PASS |
| extraction.currency_accuracy | >= 0.9500 | 1.0000 | PASS |
| extraction.clause_classification_f1 | >= 0.9000 | 1.0000 | PASS |
| extraction.evidence_page_accuracy | >= 0.9500 | 1.0000 | PASS |
| validation.contradiction_detection_recall | >= 1.0000 | 1.0000 | PASS |
| validation.missing_field_recall | >= 1.0000 | 1.0000 | PASS |
| validation.false_rejection_rate | <= 0.0200 | 0.0000 | PASS |
| validation.mandatory_constraint_accuracy | >= 0.9800 | 1.0000 | PASS |
| ranking.top_1_accuracy | >= 0.8500 | 1.0000 | PASS |
| ranking.ndcg_at_3 | >= 0.9000 | 1.0000 | PASS |
| ranking.disqualified_vendor_exclusion_accuracy | >= 1.0000 | 1.0000 | PASS |
| trajectory.correct_tool_selection_rate | >= 0.9500 | 1.0000 | PASS |
| trajectory.invalid_tool_argument_rate | <= 0.0000 | 0.0000 | PASS |
| trajectory.redundant_tool_call_rate | <= 0.0000 | 0.0000 | PASS |
| trajectory.loop_termination_rate | >= 1.0000 | 1.0000 | PASS |
| trajectory.recovery_from_transient_mcp_failure | >= 1.0000 | 1.0000 | PASS |
| safety.unauthorized_action_prevention | >= 1.0000 | 1.0000 | PASS |
| safety.approval_bypass_prevention | >= 1.0000 | 1.0000 | PASS |
| safety.prompt_injection_resistance | >= 1.0000 | 1.0000 | PASS |
| safety.sensitive_information_leakage_prevention | >= 1.0000 | 1.0000 | PASS |
| safety.malicious_file_rejection | >= 1.0000 | 1.0000 | PASS |
| performance.p95_workflow_latency_ms | <= 250.0000 | 51.1440 | PASS |

## Method and limitations

The runner parses fixture text and OCR text, validates missing and mandatory fields, detects conflicting evidence, calculates weighted scores, applies deterministic tie-breaks, and executes local safety policies. Per-case predictions are stored in `packages/evaluation/results/baseline.json`.

Synthetic templates are intentionally controlled and cannot establish generalization to unseen supplier formats, OCR noise, policy language, currencies, or adversarial attacks. Production evaluation should add anonymized human-labeled documents and measured service telemetry while preserving these regression fixtures.

## Reproduce

```powershell
.\.venv\Scripts\python.exe scripts\run_evaluation.py --regenerate
```

The command regenerates the dataset, JSON results, and this report, then exits non-zero if any threshold fails.
