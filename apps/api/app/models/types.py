"""Helpers shared by persisted Python enums."""

from __future__ import annotations

from enum import Enum


def enum_values(enum_type: type[Enum]) -> list[str]:
    """Persist enum values (the public lowercase API strings), not member names."""

    return [str(member.value) for member in enum_type]
