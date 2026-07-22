"""Reproducible vendor scoring, eligibility, and deterministic ranking."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

DIMENSIONS = ("technical", "commercial", "delivery", "risk", "compliance")
DEFAULT_WEIGHTS: dict[str, Decimal] = {
    "technical": Decimal("30"),
    "commercial": Decimal("30"),
    "delivery": Decimal("15"),
    "risk": Decimal("10"),
    "compliance": Decimal("15"),
}


class ScoringError(ValueError):
    """A scoring input cannot produce a trustworthy rank."""


@dataclass(frozen=True, slots=True)
class ScoreResult:
    vendor_id: str
    vendor_name: str
    scores: dict[str, Decimal]
    final_score: Decimal
    disqualified: bool
    mandatory_passes: tuple[str, ...]
    mandatory_failures: tuple[str, ...]
    missing_fields: tuple[str, ...]
    disputed_fields: tuple[str, ...]
    evidence: tuple[dict[str, Any], ...]
    quotation_id: str | None
    amount: str | None
    currency: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "vendor_id": self.vendor_id,
            "vendor_name": self.vendor_name,
            **{f"{name}_score": float(value) for name, value in self.scores.items()},
            "final_score": float(self.final_score),
            "disqualified": self.disqualified,
            "mandatory_passes": list(self.mandatory_passes),
            "mandatory_failures": list(self.mandatory_failures),
            "missing_fields": list(self.missing_fields),
            "disputed_fields": list(self.disputed_fields),
            "evidence": list(self.evidence),
            "quotation_id": self.quotation_id,
            "amount": self.amount,
            "currency": self.currency,
        }


def validate_weights(weights: dict[str, float | int | Decimal] | None) -> dict[str, Decimal]:
    if not weights:
        return DEFAULT_WEIGHTS.copy()
    if set(weights) != set(DIMENSIONS):
        raise ScoringError(f"weights must contain exactly: {', '.join(DIMENSIONS)}")
    if any(isinstance(value, bool) for value in weights.values()):
        raise ScoringError("weights must be numeric")
    try:
        converted = {name: Decimal(str(value)) for name, value in weights.items()}
    except InvalidOperation as exc:
        raise ScoringError("weights must be finite numbers") from exc
    if any(not value.is_finite() for value in converted.values()):
        raise ScoringError("weights must be finite numbers")
    if any(value < 0 or value > 100 for value in converted.values()):
        raise ScoringError("each weight must be between 0 and 100")
    if sum(converted.values()) != Decimal("100"):
        raise ScoringError("weights must total 100")
    return converted


def _score(value: Any, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ScoringError(f"{name}_score must be numeric")
    result = Decimal(str(value))
    if not result.is_finite():
        raise ScoringError(f"{name}_score must be finite")
    if not Decimal("0") <= result <= Decimal("100"):
        raise ScoringError(f"{name}_score must be between 0 and 100")
    return result


def calculate_score(
    vendor: dict[str, Any],
    weights: dict[str, float | int | Decimal] | None = None,
) -> ScoreResult:
    normalized_weights = validate_weights(weights)
    dimension_scores = {
        dimension: _score(vendor.get(f"{dimension}_score"), dimension)
        for dimension in DIMENSIONS
    }
    mandatory_failures_set = {str(item) for item in vendor.get("mandatory_failures", [])}
    if vendor.get("currency_comparable") is False:
        mandatory_failures_set.add("exchange_rate_unavailable")
    mandatory_failures = tuple(sorted(mandatory_failures_set))
    missing_fields = tuple(sorted(set(vendor.get("missing_fields", []))))
    disputed_fields = tuple(sorted(set(vendor.get("disputed_fields", []))))
    disqualified = bool(mandatory_failures) or bool(vendor.get("disqualified", False))
    weighted = sum(
        dimension_scores[name] * normalized_weights[name] for name in DIMENSIONS
    ) / Decimal("100")
    final = weighted.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if disqualified:
        final = Decimal("0.00")
    return ScoreResult(
        vendor_id=str(vendor["vendor_id"]),
        vendor_name=str(vendor.get("vendor_name", vendor["vendor_id"])),
        scores=dimension_scores,
        final_score=final,
        disqualified=disqualified,
        mandatory_passes=tuple(
            sorted({str(item) for item in vendor.get("mandatory_passes", [])})
        ),
        mandatory_failures=mandatory_failures,
        missing_fields=missing_fields,
        disputed_fields=disputed_fields,
        evidence=tuple(vendor.get("evidence", [])),
        quotation_id=(
            str(vendor["quotation_id"]) if vendor.get("quotation_id") is not None else None
        ),
        amount=str(vendor["amount"]) if vendor.get("amount") is not None else None,
        currency=str(vendor["currency"]) if vendor.get("currency") is not None else None,
    )


def rank_vendors(results: list[ScoreResult]) -> list[dict[str, Any]]:
    eligible = [result for result in results if not result.disqualified]
    ranked = sorted(
        eligible,
        key=lambda result: (
            -result.final_score,
            -result.scores["technical"],
            -result.scores["commercial"],
            result.vendor_name.casefold(),
            result.vendor_id,
        ),
    )
    return [dict(result.as_dict(), rank=index) for index, result in enumerate(ranked, start=1)]


def build_recommendation(
    ranking: list[dict[str, Any]],
    all_results: list[ScoreResult],
) -> dict[str, Any]:
    if not ranking:
        return {
            "outcome": "insufficient_evidence",
            "reason": "No eligible vendor remains after mandatory requirement checks.",
            "confidence": "low",
            "evidence": [],
            "eligible_vendor_count": 0,
            "disqualified_vendor_count": sum(item.disqualified for item in all_results),
            "approval_action": None,
        }
    winner = ranking[0]
    unresolved = winner["missing_fields"] or winner["disputed_fields"] or not winner["evidence"]
    confidence = "low" if unresolved else ("high" if winner["final_score"] >= 80 else "medium")
    approval_action = None
    if not unresolved:
        approval_action = {
            "vendor_id": winner["vendor_id"],
            "quotation_id": winner.get("quotation_id"),
            "amount": winner.get("amount"),
            "currency": winner.get("currency"),
            "final_score": winner["final_score"],
        }
    return {
        "outcome": "recommend_vendor" if not unresolved else "insufficient_evidence",
        "vendor_id": winner["vendor_id"],
        "vendor_name": winner["vendor_name"],
        "final_score": winner["final_score"],
        "quotation_id": winner.get("quotation_id"),
        "amount": winner.get("amount"),
        "currency": winner.get("currency"),
        "confidence": confidence,
        "reason": (
            "Highest deterministic score among eligible vendors."
            if not unresolved
            else "Top vendor still has unresolved or missing supporting evidence."
        ),
        "evidence": winner["evidence"],
        "score_breakdown": {
            name: winner[f"{name}_score"] for name in DIMENSIONS
        },
        "eligible_vendor_count": len(ranking),
        "disqualified_vendor_count": sum(item.disqualified for item in all_results),
        "approval_action": approval_action,
    }
