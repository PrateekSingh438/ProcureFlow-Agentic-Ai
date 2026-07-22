"""Evidence conflict detection and bounded clarification generation."""

from __future__ import annotations

from typing import Any


def detect_conflicts(quotations: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Return every contradictory/disputed field with its exact evidence candidates.

    A quotation may expose normalized ``repeated_fields`` or a ``documents`` list
    containing per-document ``fields``. Supporting both shapes keeps the verifier
    independent of a particular extraction provider.
    """

    conflicts: list[dict[str, Any]] = []
    for vendor_id, quotation in sorted(quotations.items()):
        repeated: dict[str, list[dict[str, Any]]] = {}
        raw_repeated = quotation.get("repeated_fields", {})
        if isinstance(raw_repeated, dict):
            for field_name, candidates in raw_repeated.items():
                if isinstance(candidates, list):
                    repeated[str(field_name)] = [
                        candidate for candidate in candidates if isinstance(candidate, dict)
                    ]
        documents = quotation.get("documents", [])
        if isinstance(documents, list):
            for document_index, document in enumerate(documents):
                if not isinstance(document, dict) or not isinstance(document.get("fields"), dict):
                    continue
                for field_name, value in document["fields"].items():
                    repeated.setdefault(str(field_name), []).append(
                        {
                            "value": value,
                            "document_id": str(document.get("document_id", document_index)),
                            "page": document.get("page"),
                        }
                    )
        if repeated:
            for field_name, candidates in sorted(repeated.items()):
                values = {
                    str(candidate.get("value")).strip().casefold()
                    for candidate in candidates
                    if isinstance(candidate, dict) and candidate.get("value") is not None
                }
                if len(values) > 1:
                    conflicts.append(
                        {
                            "vendor_id": vendor_id,
                            "field": field_name,
                            "kind": "contradictory_values",
                            "candidates": candidates,
                            "status": "unresolved",
                        }
                    )
        for field_name in sorted(set(quotation.get("disputed_fields", []))):
            conflicts.append(
                {
                    "vendor_id": vendor_id,
                    "field": field_name,
                    "kind": "disputed_extraction",
                    "candidates": [],
                    "status": "unresolved",
                }
            )
    return conflicts


def unresolved_outcome(
    conflicts: list[dict[str, Any]],
    clarifications: list[dict[str, Any]],
    *,
    attempt: int,
    maximum_attempts: int,
) -> str:
    """Classify the bounded loop without ever silently dropping a conflict."""

    if not conflicts:
        return "resolved"
    if any(item.get("status") in {"sent", "awaiting_approval"} for item in clarifications):
        return "unresolved"
    if attempt >= maximum_attempts:
        return "insufficient_evidence"
    return "unresolved"


def generate_clarifications(
    quotations: dict[str, dict[str, Any]],
    conflicts: list[dict[str, Any]],
    already_asked: list[dict[str, Any]],
    *,
    attempt: int,
    maximum_attempts: int = 2,
) -> list[dict[str, Any]]:
    if attempt >= maximum_attempts:
        return []
    asked_keys = {
        (str(item.get("vendor_id")), str(item.get("related_field"))) for item in already_asked
    }
    questions: list[dict[str, Any]] = []
    needs: set[tuple[str, str, str]] = set()
    for vendor_id, quotation in quotations.items():
        for field_name in quotation.get("missing_fields", []):
            needs.add((vendor_id, str(field_name), "missing"))
    for conflict in conflicts:
        needs.add((str(conflict["vendor_id"]), str(conflict["field"]), "conflicting"))
    for vendor_id, field_name, reason in sorted(needs):
        if (vendor_id, field_name) in asked_keys:
            continue
        questions.append(
            {
                "vendor_id": vendor_id,
                "related_field": field_name,
                "question": (
                    f"Please confirm the {field_name} value and provide the supporting "
                    f"quotation page because the current evidence is {reason}."
                ),
                "status": "awaiting_approval",
                "attempt": attempt + 1,
            }
        )
    return questions
