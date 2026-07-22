"""Bounded parallel evaluation where one vendor failure stays isolated."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from app.workflow.scoring import ScoreResult, calculate_score

Evaluator = Callable[[dict[str, Any]], Awaitable[ScoreResult]]


async def deterministic_evaluator(vendor: dict[str, Any]) -> ScoreResult:
    await asyncio.sleep(0)
    return calculate_score(vendor, vendor.get("weights"))


async def evaluate_vendors(
    vendors: list[dict[str, Any]],
    *,
    evaluator: Evaluator = deterministic_evaluator,
    concurrency_limit: int = 4,
    timeout_seconds: float = 15.0,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    if concurrency_limit < 1:
        raise ValueError("concurrency_limit must be positive")
    semaphore = asyncio.Semaphore(concurrency_limit)

    async def evaluate(vendor: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        vendor_id = str(vendor.get("vendor_id", "unknown"))
        async with semaphore:
            try:
                result = await asyncio.wait_for(evaluator(vendor), timeout=timeout_seconds)
                return vendor_id, {"status": "completed", **result.as_dict()}
            except TimeoutError:
                return vendor_id, {
                    "status": "failed",
                    "error": {"code": "evaluation_timeout", "retryable": True},
                }
            except Exception as exc:
                return vendor_id, {
                    "status": "failed",
                    "error": {
                        "code": (
                            "invalid_vendor_data"
                            if isinstance(exc, (KeyError, TypeError, ValueError))
                            else "vendor_evaluation_failed"
                        ),
                        "message": str(exc)[:500],
                        "retryable": not isinstance(exc, (KeyError, TypeError, ValueError)),
                    },
                }

    pairs = await asyncio.gather(*(evaluate(vendor) for vendor in vendors))
    evaluations = dict(pairs)
    failures = [
        {"vendor_id": vendor_id, **result["error"]}
        for vendor_id, result in pairs
        if result["status"] == "failed"
    ]
    return evaluations, failures
