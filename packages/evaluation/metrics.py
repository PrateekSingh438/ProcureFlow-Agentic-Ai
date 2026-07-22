"""Small dependency-free metrics used by the offline evaluation runner."""

from __future__ import annotations

import math
from collections.abc import Iterable


def safe_divide(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 1.0


def f1_score(precision: float, recall: float) -> float:
    return safe_divide(2 * precision * recall, precision + recall)


def mean(values: Iterable[float]) -> float:
    materialized = list(values)
    return safe_divide(sum(materialized), float(len(materialized)))


def percentile(values: Iterable[float], percentile_value: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = (len(ordered) - 1) * percentile_value
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def ndcg_at_k(expected: list[str], predicted: list[str], *, k: int = 3) -> float:
    if not expected:
        return 1.0 if not predicted else 0.0
    relevance = {item: len(expected) - index for index, item in enumerate(expected)}

    def discounted_gain(order: list[str]) -> float:
        return float(
            sum(
                (2 ** relevance.get(item, 0) - 1) / math.log2(index + 2)
                for index, item in enumerate(order[:k])
            )
        )

    ideal = discounted_gain(expected)
    return safe_divide(discounted_gain(predicted), ideal)


def spearman_rank_correlation(expected: list[str], predicted: list[str]) -> float:
    if len(expected) <= 1:
        return 1.0
    expected_positions = {item: index + 1 for index, item in enumerate(expected)}
    predicted_positions = {item: index + 1 for index, item in enumerate(predicted)}
    missing_position = len(expected) + 1
    squared_difference = sum(
        (expected_positions[item] - predicted_positions.get(item, missing_position)) ** 2
        for item in expected
    )
    denominator = len(expected) * (len(expected) ** 2 - 1)
    return max(-1.0, 1 - (6 * squared_difference / denominator))
