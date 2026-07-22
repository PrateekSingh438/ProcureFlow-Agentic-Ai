"""Deterministic, offline evaluation toolkit for ProcureFlow."""

from packages.evaluation.generator import build_dataset
from packages.evaluation.runner import (
    DEFAULT_DATASET_PATH,
    DEFAULT_RESULTS_PATH,
    RegressionFailure,
    evaluate_dataset,
    load_dataset,
    render_markdown_report,
    run_evaluation,
)

__all__ = [
    "DEFAULT_DATASET_PATH",
    "DEFAULT_RESULTS_PATH",
    "RegressionFailure",
    "build_dataset",
    "evaluate_dataset",
    "load_dataset",
    "render_markdown_report",
    "run_evaluation",
]
