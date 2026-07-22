"""Deterministic extraction, validation, and persistence for requirements."""

from __future__ import annotations

import builtins
import json
import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.procurement_request import ProcurementRequest
from app.models.requirement import (
    Requirement,
    RequirementDataType,
    RequirementOperator,
    RequirementPriority,
    RequirementType,
    RequirementVerificationState,
)
from app.models.user import User
from app.schemas.procurement import SUPPORTED_CURRENCIES
from app.schemas.requirements import (
    RequirementCreate,
    RequirementDraft,
    RequirementExtractionRequest,
    RequirementUpdate,
    RequirementValidationIssue,
    RequirementValidationResult,
)


class ProcurementRequestNotFoundError(LookupError):
    """Raised for absent and cross-organization procurement request IDs."""


class RequirementNotFoundError(LookupError):
    """Raised for absent and cross-request requirement IDs."""


class RequirementEditForbiddenError(PermissionError):
    """Raised when a user may view but not change a request's requirements."""


class DuplicateRequirementError(ValueError):
    """Raised when a manual write duplicates an existing structured rule."""


@dataclass(frozen=True, slots=True)
class ExtractionOutcome:
    """Safe extractor output before persistence."""

    requirements: list[RequirementDraft]
    warnings: list[str]


_NORMALIZATION: dict[str, tuple[str, float]] = {
    "B": ("GB", 1 / (1024**3)),
    "KB": ("GB", 1 / (1024**2)),
    "MB": ("GB", 1 / 1024),
    "GB": ("GB", 1),
    "TB": ("GB", 1024),
    "hours": ("days", 1 / 24),
    "days": ("days", 1),
    "weeks": ("days", 7),
    "months": ("days", 30),
    "years": ("days", 365),
    "g": ("kg", 1 / 1000),
    "kg": ("kg", 1),
    "mm": ("mm", 1),
    "cm": ("mm", 10),
    "m": ("mm", 1000),
    "in": ("mm", 25.4),
    "%": ("%", 1),
}

_VAGUE_PATTERN = re.compile(
    r"\b(?:best|good|great|high[- ]quality|latest|modern|fast|reasonable|"
    r"user[- ]friendly|as soon as possible|asap)\b",
    re.IGNORECASE,
)


def _stable_number(value: float) -> int | float:
    rounded = round(value, 6)
    if rounded.is_integer():
        return int(rounded)
    return rounded


def normalize_requirement(requirement: RequirementDraft) -> RequirementDraft:
    """Normalize comparable measurement families to stable canonical units."""

    if requirement.data_type is not RequirementDataType.number or requirement.unit is None:
        return requirement
    normalization = _NORMALIZATION.get(requirement.unit)
    if normalization is None:  # Currencies are already canonical and do not need conversion.
        return requirement
    canonical_unit, factor = normalization
    values = (
        requirement.expected_value
        if isinstance(requirement.expected_value, list)
        else [requirement.expected_value]
    )
    normalized_values = [
        _stable_number(float(value) * factor)
        for value in values
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    normalized_value: Any = (
        normalized_values if isinstance(requirement.expected_value, list) else normalized_values[0]
    )
    return requirement.model_copy(
        update={"expected_value": normalized_value, "unit": canonical_unit}
    )


def _semantic_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()
    aliases = {
        "memory": "ram",
        "ram capacity": "ram",
        "disk": "storage",
        "disk capacity": "storage",
        "ssd": "storage",
        "lead time": "delivery time",
        "delivery": "delivery time",
        "warranty period": "warranty",
        "service uptime": "uptime",
    }
    return aliases.get(cleaned, cleaned)


def _value_key(value: Any) -> str:
    if isinstance(value, str):
        value = value.casefold().strip()
    if isinstance(value, list):
        value = sorted(
            (item.casefold().strip() if isinstance(item, str) else item for item in value),
            key=str,
        )
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _signature(requirement: RequirementDraft) -> tuple[str, ...]:
    return (
        _semantic_name(requirement.name),
        requirement.type.value,
        requirement.data_type.value,
        requirement.operator.value,
        _value_key(requirement.expected_value),
        requirement.unit or "",
        requirement.priority.value,
    )


def _contradiction_message(requirements: list[RequirementDraft]) -> str | None:
    """Return a reason when a mandatory semantic group has no possible solution."""

    if len(requirements) < 2:
        return None
    data_type = requirements[0].data_type
    if any(item.data_type is not data_type for item in requirements[1:]):
        return "The same requirement uses incompatible data types"

    if data_type is RequirementDataType.boolean:
        states = {item.operator for item in requirements}
        if {
            RequirementOperator.boolean_true,
            RequirementOperator.boolean_false,
        }.issubset(states):
            return "The same mandatory boolean requirement must be both true and false"
        return None

    equals = [
        item
        for item in requirements
        if item.operator is RequirementOperator.equals
    ]
    if len({_value_key(item.expected_value) for item in equals}) > 1:
        return "The same mandatory requirement has different exact values"
    for equal in equals:
        for item in requirements:
            if (
                item.operator is RequirementOperator.not_equals
                and _value_key(item.expected_value) == _value_key(equal.expected_value)
            ):
                return "A mandatory exact value is also explicitly forbidden"

    one_of_sets = [
        {_value_key(value) for value in item.expected_value}
        for item in requirements
        if item.operator is RequirementOperator.one_of
        and isinstance(item.expected_value, list)
    ]
    if one_of_sets and not set.intersection(*one_of_sets):
        return "Mandatory allowed-value lists have no value in common"

    if data_type is not RequirementDataType.number:
        return None
    units = {item.unit for item in requirements}
    if len(units) > 1:
        return "Comparable numeric requirements use incompatible units"

    lower: tuple[float, bool] | None = None
    upper: tuple[float, bool] | None = None
    exact: float | None = None
    for item in requirements:
        if isinstance(item.expected_value, bool) or not isinstance(
            item.expected_value, (int, float)
        ):
            continue
        numeric = float(item.expected_value)
        if item.operator is RequirementOperator.equals:
            exact = numeric
        elif item.operator in {
            RequirementOperator.greater_than,
            RequirementOperator.greater_than_or_equal,
        }:
            candidate = (numeric, item.operator is RequirementOperator.greater_than_or_equal)
            if lower is None or candidate[0] > lower[0] or (
                candidate[0] == lower[0] and not candidate[1]
            ):
                lower = candidate
        elif item.operator in {
            RequirementOperator.less_than,
            RequirementOperator.less_than_or_equal,
        }:
            candidate = (numeric, item.operator is RequirementOperator.less_than_or_equal)
            if upper is None or candidate[0] < upper[0] or (
                candidate[0] == upper[0] and not candidate[1]
            ):
                upper = candidate

    if exact is not None:
        if lower is not None and (exact < lower[0] or (exact == lower[0] and not lower[1])):
            return "An exact mandatory value is below the allowed minimum"
        if upper is not None and (exact > upper[0] or (exact == upper[0] and not upper[1])):
            return "An exact mandatory value exceeds the allowed maximum"
    if lower is not None and upper is not None:
        if lower[0] > upper[0] or (
            lower[0] == upper[0] and (not lower[1] or not upper[1])
        ):
            return "Mandatory minimum and maximum constraints cannot both be satisfied"
    return None


def validate_requirements(
    requirements: list[RequirementDraft],
    *,
    extraction_warnings: list[str] | None = None,
) -> RequirementValidationResult:
    """Validate duplicates, ambiguity, contradictions, and impossible values."""

    issues: list[RequirementValidationIssue] = []
    if not requirements:
        issues.append(
            RequirementValidationIssue(
                code="MISSING_STRUCTURED_REQUIREMENTS",
                message="No structured requirement could be extracted",
                severity="error",
            )
        )

    signatures: dict[tuple[str, ...], RequirementDraft] = {}
    for requirement in requirements:
        signature = _signature(requirement)
        previous = signatures.get(signature)
        if previous is not None:
            issues.append(
                RequirementValidationIssue(
                    code="DUPLICATE_REQUIREMENT",
                    message="An equivalent requirement appears more than once",
                    severity="warning",
                    requirement_names=[previous.name, requirement.name],
                )
            )
        else:
            signatures[signature] = requirement

        if _VAGUE_PATTERN.search(requirement.source_text) and not re.search(
            r"\d", requirement.source_text
        ):
            issues.append(
                RequirementValidationIssue(
                    code="VAGUE_REQUIREMENT",
                    message="The requirement is qualitative and needs a measurable target",
                    severity="warning",
                    requirement_names=[requirement.name],
                )
            )
        if requirement.data_type is RequirementDataType.number:
            values = (
                requirement.expected_value
                if isinstance(requirement.expected_value, list)
                else [requirement.expected_value]
            )
            if any(
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and float(value) < 0
                for value in values
            ):
                issues.append(
                    RequirementValidationIssue(
                        code="IMPOSSIBLE_NEGATIVE_VALUE",
                        message="Measured requirement values cannot be negative",
                        severity="error",
                        requirement_names=[requirement.name],
                    )
                )

    grouped: dict[tuple[str, RequirementType], list[RequirementDraft]] = {}
    for requirement in requirements:
        if requirement.priority is RequirementPriority.mandatory:
            grouped.setdefault(
                (_semantic_name(requirement.name), requirement.type), []
            ).append(requirement)
    for group in grouped.values():
        message = _contradiction_message(group)
        if message is not None:
            issues.append(
                RequirementValidationIssue(
                    code="CONTRADICTORY_REQUIREMENTS",
                    message=message,
                    severity="error",
                    requirement_names=[item.name for item in group],
                )
            )

    for warning in extraction_warnings or []:
        issues.append(
            RequirementValidationIssue(
                code="EXTRACTION_WARNING",
                message=warning,
                severity="warning",
            )
        )

    has_error = any(issue.severity == "error" for issue in issues)
    needs_clarification = has_error or any(
        issue.code in {"VAGUE_REQUIREMENT", "EXTRACTION_WARNING"} for issue in issues
    )
    return RequirementValidationResult(
        valid=not has_error,
        needs_clarification=needs_clarification,
        issues=issues,
    )


_QUALIFIER_PATTERN = (
    r"at\s+least|minimum(?:\s+of)?|no\s+less\s+than|more\s+than|over|"
    r"greater\s+than|at\s+most|maximum(?:\s+of)?|no\s+more\s+than|within|"
    r"less\s+than|under|below|exactly|equal\s+to"
)
_MEASUREMENT_PATTERN = re.compile(
    rf"(?:(?P<qualifier>{_QUALIFIER_PATTERN})\s+)?"
    r"(?P<value>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>terabytes?|tb|gigabytes?|gb|megabytes?|mb|kilobytes?|kb|"
    r"years?|months?|weeks?|days?|hours?|hrs?|hr|kilograms?|kg|grams?|g|"
    r"millimeters?|mm|centimeters?|cm|meters?|inches?|inch|in|%|percent)"
    r"(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _Feature:
    name: str
    aliases: re.Pattern[str]
    type: RequirementType
    allowed_units: frozenset[str]
    default_operator: RequirementOperator


_FEATURES = (
    _Feature(
        "RAM",
        re.compile(r"\b(?:ram|memory(?:\s+capacity)?)\b", re.IGNORECASE),
        RequirementType.technical,
        frozenset({"B", "KB", "MB", "GB", "TB"}),
        RequirementOperator.greater_than_or_equal,
    ),
    _Feature(
        "Storage",
        re.compile(r"\b(?:storage|ssd|disk(?:\s+capacity)?)\b", re.IGNORECASE),
        RequirementType.technical,
        frozenset({"B", "KB", "MB", "GB", "TB"}),
        RequirementOperator.greater_than_or_equal,
    ),
    _Feature(
        "Delivery time",
        re.compile(r"\b(?:delivery(?:\s+time)?|lead\s+time)\b", re.IGNORECASE),
        RequirementType.delivery,
        frozenset({"hours", "days", "weeks", "months"}),
        RequirementOperator.less_than_or_equal,
    ),
    _Feature(
        "Warranty",
        re.compile(r"\bwarranty(?:\s+period)?\b", re.IGNORECASE),
        RequirementType.contractual,
        frozenset({"days", "weeks", "months", "years"}),
        RequirementOperator.greater_than_or_equal,
    ),
    _Feature(
        "Uptime",
        re.compile(r"\b(?:service\s+)?uptime\b", re.IGNORECASE),
        RequirementType.support,
        frozenset({"%"}),
        RequirementOperator.greater_than_or_equal,
    ),
    _Feature(
        "Screen size",
        re.compile(r"\b(?:screen|display)(?:\s+size)?\b", re.IGNORECASE),
        RequirementType.technical,
        frozenset({"mm", "cm", "m", "in"}),
        RequirementOperator.greater_than_or_equal,
    ),
    _Feature(
        "Weight",
        re.compile(r"\bweight\b", re.IGNORECASE),
        RequirementType.technical,
        frozenset({"g", "kg"}),
        RequirementOperator.less_than_or_equal,
    ),
    _Feature(
        "Battery life",
        re.compile(r"\bbattery(?:\s+life)?\b", re.IGNORECASE),
        RequirementType.technical,
        frozenset({"hours", "days"}),
        RequirementOperator.greater_than_or_equal,
    ),
)


def _operator_for_qualifier(
    qualifier: str | None,
    default: RequirementOperator,
) -> RequirementOperator:
    if qualifier is None:
        return default
    normalized = re.sub(r"\s+", " ", qualifier.casefold()).strip()
    if normalized in {"at least", "minimum", "minimum of", "no less than"}:
        return RequirementOperator.greater_than_or_equal
    if normalized in {"more than", "over", "greater than"}:
        return RequirementOperator.greater_than
    if normalized in {"at most", "maximum", "maximum of", "no more than", "within"}:
        return RequirementOperator.less_than_or_equal
    if normalized in {"less than", "under", "below"}:
        return RequirementOperator.less_than
    return RequirementOperator.equals


def _priority_for_source(source: str) -> RequirementPriority:
    lowered = source.casefold()
    if re.search(r"\b(?:preferred|ideally|nice to have|should)\b", lowered):
        return RequirementPriority.preferred
    if re.search(r"\b(?:optional|informational|for information)\b", lowered):
        return RequirementPriority.informational
    return RequirementPriority.mandatory


class RequirementExtractor:
    """Explainable local extractor used when no external LLM is configured."""

    def extract(self, text: object) -> ExtractionOutcome:
        """Extract known procurement constraints without raising on malformed input."""

        if not isinstance(text, str):
            return ExtractionOutcome([], ["Requirement description must be text"])
        cleaned_text = " ".join(text.replace("\x00", " ").split())
        if not cleaned_text:
            return ExtractionOutcome([], ["Requirement description is empty"])

        requirements: list[RequirementDraft] = []
        warnings: list[str] = []
        currency_mentions = {
            token.upper()
            for token in re.findall(r"\b[A-Za-z]{3}\b", cleaned_text)
            if token.upper() in SUPPORTED_CURRENCIES
        }
        currency_mentions.update(
            symbol_currency
            for symbol, symbol_currency in {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR"}.items()
            if symbol in cleaned_text
        )
        if len(currency_mentions) > 1:
            warnings.append(
                "Multiple currencies need clarification: "
                + ", ".join(sorted(currency_mentions))
            )
        sentences = [
            sentence.strip(" ,")
            for sentence in re.split(r"(?<=[.!?;])\s+|[\r\n]+", cleaned_text)
            if sentence.strip(" ,")
        ]
        for sentence in sentences:
            requirements.extend(self._extract_measurements(sentence))
            requirements.extend(self._extract_certifications(sentence))
            support = self._extract_support(sentence)
            if support is not None:
                requirements.append(support)
            compatibility = self._extract_compatibility(sentence)
            if compatibility is not None:
                requirements.append(compatibility)

            if _VAGUE_PATTERN.search(sentence) and not any(
                item.source_text == sentence for item in requirements
            ):
                warnings.append(f"Vague statement needs clarification: {sentence[:180]}")
            if re.search(r"\b(?:next\s+(?:week|month)|soon|asap)\b", sentence, re.IGNORECASE):
                warnings.append(f"Relative date needs an absolute deadline: {sentence[:180]}")

        unique: list[RequirementDraft] = []
        seen: set[tuple[str, ...]] = set()
        for requirement in requirements:
            normalized = normalize_requirement(requirement)
            signature = _signature(normalized)
            if signature not in seen:
                seen.add(signature)
                unique.append(normalized)
        if not unique and not warnings:
            warnings.append("No supported measurable requirement was found")
        return ExtractionOutcome(unique, warnings)

    @staticmethod
    def _extract_measurements(sentence: str) -> list[RequirementDraft]:
        located: list[tuple[int, int, _Feature]] = []
        for feature in _FEATURES:
            located.extend(
                (match.start(), match.end(), feature)
                for match in feature.aliases.finditer(sentence)
            )
        located.sort(key=lambda item: item[0])
        extracted: list[RequirementDraft] = []
        consumed: set[tuple[str, int, int]] = set()

        for index, (feature_start, feature_end, feature) in enumerate(located):
            previous_end = located[index - 1][1] if index else 0
            next_start = located[index + 1][0] if index + 1 < len(located) else len(sentence)
            regions = (
                (previous_end, feature_start, sentence[previous_end:feature_start]),
                (feature_end, next_start, sentence[feature_end:next_start]),
            )
            region_candidates: list[list[tuple[int, int, re.Match[str]]]] = []
            for region_start, _region_end, region in regions:
                candidates: list[tuple[int, int, re.Match[str]]] = []
                for match in _MEASUREMENT_PATTERN.finditer(region):
                    candidates.append(
                        (region_start + match.start(), region_start + match.end(), match)
                    )
                region_candidates.append(candidates)
            # A value immediately before a feature name ("16 GB RAM") belongs to that
            # feature. In that form, measurements after the name usually introduce the
            # next feature ("RAM and 512 GB SSD") and must not leak backwards.
            before_candidates = [
                candidate
                for candidate in region_candidates[0]
                if re.fullmatch(
                    r"\s*(?:of\s+)?[-\u2013\u2014]?\s*",
                    sentence[candidate[1] : feature_start],
                    re.IGNORECASE,
                )
            ]
            candidates = before_candidates[-1:] or region_candidates[1]
            for absolute_start, absolute_end, match in candidates:
                raw_unit = match.group("unit")
                unit = _canonical_extracted_unit(raw_unit)
                if unit not in feature.allowed_units:
                    continue
                key = (feature.name, absolute_start, absolute_end)
                if key in consumed:
                    continue
                consumed.add(key)
                numeric = _stable_number(float(match.group("value")))
                operator = _operator_for_qualifier(
                    match.group("qualifier"), feature.default_operator
                )
                priority = _priority_for_source(sentence)
                extracted.append(
                    RequirementDraft(
                        name=feature.name,
                        description=(
                            f"{feature.name} {operator.value.replace('_', ' ')} "
                            f"{numeric} {unit}"
                        ),
                        type=feature.type,
                        data_type=RequirementDataType.number,
                        operator=operator,
                        expected_value=numeric,
                        unit=unit,
                        priority=priority,
                        weight=1.0,
                        source_text=sentence,
                    )
                )
        return extracted

    @staticmethod
    def _extract_certifications(sentence: str) -> list[RequirementDraft]:
        certifications: list[str] = []
        patterns = (
            r"\bISO\s*\d{4,5}(?::\d{4})?\b",
            r"\bSOC\s*2(?:\s+Type\s+[12])?\b",
            r"\bRoHS\b",
            r"\bCE(?:\s+certified|\s+certification)?\b",
        )
        for pattern in patterns:
            certifications.extend(
                match.group(0).upper().replace("  ", " ")
                for match in re.finditer(pattern, sentence, re.IGNORECASE)
            )
        return [
            RequirementDraft(
                name="Certification",
                description=f"Vendor or product must satisfy {certification}",
                type=RequirementType.compliance,
                data_type=RequirementDataType.string,
                operator=RequirementOperator.contains,
                expected_value=certification,
                priority=_priority_for_source(sentence),
                weight=1.0,
                source_text=sentence,
            )
            for certification in dict.fromkeys(certifications)
        ]

    @staticmethod
    def _extract_support(sentence: str) -> RequirementDraft | None:
        if not re.search(r"\bsupport\b", sentence, re.IGNORECASE) or not re.search(
            r"\b24\s*(?:x|/|by)\s*7\b", sentence, re.IGNORECASE
        ):
            return None
        return RequirementDraft(
            name="24x7 support",
            description="Round-the-clock support must be available",
            type=RequirementType.support,
            data_type=RequirementDataType.boolean,
            operator=RequirementOperator.boolean_true,
            expected_value=True,
            priority=_priority_for_source(sentence),
            weight=1.0,
            source_text=sentence,
        )

    @staticmethod
    def _extract_compatibility(sentence: str) -> RequirementDraft | None:
        match = re.search(
            r"\bcompatible\s+with\s+(?P<value>[A-Za-z][A-Za-z0-9 .+_-]{1,60}?)(?:,|\band\b|$)",
            sentence,
            re.IGNORECASE,
        )
        if match is None:
            return None
        value = match.group("value").strip(" .")
        return RequirementDraft(
            name="Compatibility",
            description=f"Must be compatible with {value}",
            type=RequirementType.technical,
            data_type=RequirementDataType.string,
            operator=RequirementOperator.contains,
            expected_value=value,
            priority=_priority_for_source(sentence),
            weight=1.0,
            source_text=sentence,
        )


def _canonical_extracted_unit(raw_unit: str) -> str:
    lowered = raw_unit.casefold()
    aliases = {
        "byte": "B",
        "bytes": "B",
        "b": "B",
        "kilobyte": "KB",
        "kilobytes": "KB",
        "kb": "KB",
        "megabyte": "MB",
        "megabytes": "MB",
        "mb": "MB",
        "gigabyte": "GB",
        "gigabytes": "GB",
        "gb": "GB",
        "terabyte": "TB",
        "terabytes": "TB",
        "tb": "TB",
        "hour": "hours",
        "hours": "hours",
        "hr": "hours",
        "hrs": "hours",
        "day": "days",
        "days": "days",
        "week": "weeks",
        "weeks": "weeks",
        "month": "months",
        "months": "months",
        "year": "years",
        "years": "years",
        "kilogram": "kg",
        "kilograms": "kg",
        "kg": "kg",
        "gram": "g",
        "grams": "g",
        "g": "g",
        "millimeter": "mm",
        "millimeters": "mm",
        "mm": "mm",
        "centimeter": "cm",
        "centimeters": "cm",
        "cm": "cm",
        "meter": "m",
        "meters": "m",
        "m": "m",
        "inch": "in",
        "inches": "in",
        "in": "in",
        "%": "%",
        "percent": "%",
    }
    return aliases[lowered]


class RequirementService:
    """Organization-scoped CRUD and extraction workflow."""

    _elevated_edit_roles = frozenset({"manager", "director", "admin"})

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._extractor = RequirementExtractor()

    async def list(self, request_id: UUID, current_user: User) -> list[Requirement]:
        await self._get_request(request_id, current_user)
        result = await self._session.execute(
            select(Requirement)
            .where(Requirement.procurement_request_id == request_id)
            .order_by(Requirement.created_at, Requirement.id)
        )
        return list(result.scalars().all())

    async def get(
        self,
        request_id: UUID,
        requirement_id: UUID,
        current_user: User,
    ) -> Requirement:
        await self._get_request(request_id, current_user)
        result = await self._session.execute(
            select(Requirement).where(
                Requirement.id == requirement_id,
                Requirement.procurement_request_id == request_id,
            )
        )
        requirement = result.scalar_one_or_none()
        if requirement is None:
            raise RequirementNotFoundError
        return requirement

    async def create(
        self,
        request_id: UUID,
        payload: RequirementCreate,
        current_user: User,
    ) -> Requirement:
        procurement_request = await self._get_request(request_id, current_user)
        self._require_edit(procurement_request, current_user)
        current = await self.list(request_id, current_user)
        draft = normalize_requirement(
            RequirementDraft(
                **payload.model_dump(),
                verification_state=RequirementVerificationState.pending,
            )
        )
        current_drafts = [self._to_draft(item) for item in current]
        if _signature(draft) in {_signature(item) for item in current_drafts}:
            raise DuplicateRequirementError
        validation = validate_requirements([*current_drafts, draft])
        requirement = self._from_draft(request_id, draft)
        self._session.add(requirement)
        all_models = [*current, requirement]
        self._apply_states(all_models, validation)
        await self._session.commit()
        await self._session.refresh(requirement)
        return requirement

    async def update(
        self,
        request_id: UUID,
        requirement_id: UUID,
        payload: RequirementUpdate,
        current_user: User,
    ) -> Requirement:
        procurement_request = await self._get_request(request_id, current_user)
        self._require_edit(procurement_request, current_user)
        requirement = await self.get(request_id, requirement_id, current_user)
        merged = self._to_draft(requirement).model_dump(exclude={"verification_state"})
        merged.update(payload.model_dump(exclude_unset=True))
        draft = normalize_requirement(RequirementDraft(**merged))
        current = await self.list(request_id, current_user)
        others = [item for item in current if item.id != requirement_id]
        other_drafts = [self._to_draft(item) for item in others]
        if _signature(draft) in {_signature(item) for item in other_drafts}:
            raise DuplicateRequirementError
        for field_name, value in draft.model_dump(exclude={"verification_state"}).items():
            setattr(requirement, field_name, value)
        validation = validate_requirements([*other_drafts, draft])
        self._apply_states([*others, requirement], validation)
        await self._session.commit()
        await self._session.refresh(requirement)
        return requirement

    async def delete(
        self,
        request_id: UUID,
        requirement_id: UUID,
        current_user: User,
    ) -> None:
        procurement_request = await self._get_request(request_id, current_user)
        self._require_edit(procurement_request, current_user)
        requirement = await self.get(request_id, requirement_id, current_user)
        remaining = [
            item
            for item in await self.list(request_id, current_user)
            if item.id != requirement_id
        ]
        await self._session.delete(requirement)
        if remaining:
            self._apply_states(
                remaining,
                validate_requirements([self._to_draft(item) for item in remaining]),
            )
        await self._session.commit()

    async def extract(
        self,
        request_id: UUID,
        payload: RequirementExtractionRequest,
        current_user: User,
    ) -> tuple[
        builtins.list[Requirement],
        RequirementValidationResult,
        builtins.list[str],
    ]:
        procurement_request = await self._get_request(request_id, current_user)
        self._require_edit(procurement_request, current_user)
        outcome = self._extractor.extract(payload.text or procurement_request.description)
        current = await self.list(request_id, current_user)
        if payload.replace_existing:
            await self._session.execute(
                delete(Requirement).where(Requirement.procurement_request_id == request_id)
            )
            current = []

        current_drafts = [self._to_draft(item) for item in current]
        seen = {_signature(item) for item in current_drafts}
        candidates: builtins.list[RequirementDraft] = []
        warnings = [*outcome.warnings]
        for candidate in outcome.requirements:
            signature = _signature(candidate)
            if signature in seen:
                warnings.append(f"Skipped duplicate extracted requirement: {candidate.name}")
                continue
            seen.add(signature)
            candidates.append(candidate)

        combined_drafts = [*current_drafts, *candidates]
        validation = validate_requirements(combined_drafts, extraction_warnings=warnings)
        created = [self._from_draft(request_id, draft) for draft in candidates]
        self._session.add_all(created)
        self._apply_states([*current, *created], validation)
        await self._session.commit()
        for requirement in created:
            await self._session.refresh(requirement)
        return created, validation, warnings

    async def _get_request(
        self,
        request_id: UUID,
        current_user: User,
    ) -> ProcurementRequest:
        result = await self._session.execute(
            select(ProcurementRequest).where(
                ProcurementRequest.id == request_id,
                ProcurementRequest.organization_id == current_user.organization_id,
            )
        )
        procurement_request = result.scalar_one_or_none()
        if procurement_request is None:
            raise ProcurementRequestNotFoundError
        return procurement_request

    @classmethod
    def _require_edit(cls, procurement_request: ProcurementRequest, current_user: User) -> None:
        role: Any = current_user.role
        role_value = str(getattr(role, "value", role)).casefold()
        if (
            procurement_request.created_by != current_user.id
            and role_value not in cls._elevated_edit_roles
        ):
            raise RequirementEditForbiddenError

    @staticmethod
    def _to_draft(requirement: Requirement) -> RequirementDraft:
        return RequirementDraft(
            name=requirement.name,
            description=requirement.description,
            type=requirement.type,
            data_type=requirement.data_type,
            operator=requirement.operator,
            expected_value=requirement.expected_value,
            unit=requirement.unit,
            priority=requirement.priority,
            weight=float(requirement.weight),
            source_text=requirement.source_text,
            verification_state=requirement.verification_state,
        )

    @staticmethod
    def _from_draft(request_id: UUID, draft: RequirementDraft) -> Requirement:
        return Requirement(
            procurement_request_id=request_id,
            **draft.model_dump(),
        )

    @staticmethod
    def _apply_states(
        requirements: builtins.list[Requirement],
        validation: RequirementValidationResult,
    ) -> None:
        conflict_names = {
            name.casefold()
            for issue in validation.issues
            if issue.code == "CONTRADICTORY_REQUIREMENTS"
            for name in issue.requirement_names
        }
        vague_names = {
            name.casefold()
            for issue in validation.issues
            if issue.code == "VAGUE_REQUIREMENT"
            for name in issue.requirement_names
        }
        invalid_names = {
            name.casefold()
            for issue in validation.issues
            if issue.severity == "error" and issue.code != "CONTRADICTORY_REQUIREMENTS"
            for name in issue.requirement_names
        }
        for requirement in requirements:
            if requirement.name.casefold() in conflict_names:
                requirement.verification_state = RequirementVerificationState.conflict
            elif requirement.name.casefold() in invalid_names:
                requirement.verification_state = RequirementVerificationState.invalid
            elif requirement.name.casefold() in vague_names:
                requirement.verification_state = RequirementVerificationState.ambiguous
            else:
                requirement.verification_state = RequirementVerificationState.valid
