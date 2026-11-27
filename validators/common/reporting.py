"""Printed geometry-check report. A pass is a measurement match, not a shop release."""

from __future__ import annotations

import math
from pathlib import Path


NOT_RUN = "threads, product-limit bands, kerf, manufacturing review"
ENCLOSURE_NOT_RUN = "threads, product-limit bands, kerf, self-intersection, manufacturing review"


def measurement_within_tolerance(actual: float, expected: float, tolerance: float) -> bool:
    return (
        math.isfinite(actual)
        and math.isfinite(expected)
        and math.isfinite(tolerance)
        and abs(actual - expected) <= tolerance
    )


def check_close(
    errors: list[str],
    label: str,
    actual: float,
    expected: float,
    tolerance: float,
    unit: str,
) -> None:
    if not measurement_within_tolerance(actual, expected, tolerance):
        errors.append(
            f"{label}: expected {expected:.4f} {unit}, measured {actual:.4f} {unit}, "
            f"tolerance {tolerance:.4f} {unit}"
        )


def print_geometry_report(
    spec_path: str | Path,
    tolerances: list[str],
    checks: list[str],
    errors: list[str],
    measured: list[str] | None = None,
    not_run: str | None = None,
) -> None:
    """Print the checks that ran, the tolerance, and the spec path."""
    print(f"spec: {spec_path}")
    print("tolerance: " + ", ".join(tolerances))
    print("checks run:")
    for check in checks:
        print(f"  - {check}")
    if measured:
        print("measured:")
        for line in measured:
            print(f"  - {line}")
    print(f"not run: {not_run or NOT_RUN}")
    if errors:
        print("result: fail")
        for error in errors:
            print(f"  {error}")
        return
    print("result: pass")
    print("The measurements above matched. This is a geometry check, not a production release.")
