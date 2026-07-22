"""CLI entry point for the deterministic ProcureFlow evaluation gate."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=PROJECT_ROOT / "packages" / "evaluation" / "dataset" / "benchmark.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "packages" / "evaluation" / "results" / "baseline.json",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=PROJECT_ROOT / "docs" / "evaluation.md",
    )
    parser.add_argument(
        "--regenerate",
        action="store_true",
        help="Regenerate the seeded dataset before evaluating it.",
    )
    parser.add_argument(
        "--no-enforce-thresholds",
        action="store_true",
        help="Write failed results without a non-zero exit (for investigation only).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from packages.evaluation.generator import write_dataset
    from packages.evaluation.runner import RegressionFailure, run_evaluation

    args = _parser().parse_args(argv)
    if args.regenerate or not args.dataset.exists():
        write_dataset(args.dataset)
    try:
        report = run_evaluation(
            dataset_path=args.dataset,
            results_path=args.output,
            report_path=args.report,
            enforce_thresholds=not args.no_enforce_thresholds,
        )
    except RegressionFailure as exc:
        print(str(exc))
        return 1
    status = "PASS" if report["regression"]["passed"] else "FAIL"
    print(f"ProcureFlow evaluation: {status}")
    print(f"Dataset: {args.dataset}")
    print(f"Results: {args.output}")
    print(f"Report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
