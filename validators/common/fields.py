"""Read numeric fields from a spec mapping. No CAD kernel."""

from __future__ import annotations

import math
from typing import Any


def require_mapping(spec: dict[str, Any], key: str) -> dict[str, Any]:
    value = spec.get(key)
    if not isinstance(value, dict):
        raise ValueError(f"spec is missing required mapping {key!r}")
    return value


def as_number(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite, got {value!r}")
    return number


def require_number(mapping: dict[str, Any], key: str, label: str) -> float:
    if key not in mapping:
        raise ValueError(f"{label} is missing required key {key!r}")
    return as_number(mapping[key], f"{label}.{key}")


def require_positive(number: float, label: str) -> float:
    if number <= 0:
        raise ValueError(f"{label} must be positive, got {number}")
    return number
