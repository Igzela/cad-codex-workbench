"""Clean-room ISO 286-1 (GB/T 1800.2) fits, ISO 2768-1 (GB/T 1804) general tolerances & stable BOM/balloon reconciler.

Pure Python standard library (zero OCCT / external dependency). Provides four composable
zero-OCCT engineering QA primitives:

1. **ISO 286-1 / GB/T 1800.2 Limits & Fits (`iso286_limit`, `iso286_fit`)**:
   - Standard tolerance grades `IT5`–`IT12` across all 13 nominal diameter bands `(0, 500] mm`.
   - Fundamental deviations for common shafts (`d, e, f, g, h, js, k, m, n, p`) and holes
     (`D, E, F, G, H, JS, K, M, N, P`), including the exact `Delta = IT(n) - IT(n-1)` rule for
     `K/M/N/P` holes (`<= IT8`, plus `K` up to `IT8`, `M/N` up to `IT8`, `P` up to `IT7`) and
     the ISO 286-1 unique exception for `250 < d <= 315 mm` `M6` hole (`ES = -9 um`).
   - Exact `js/JS` symmetric rounding (`±(IT // 2)` for odd-micron IT grades per ISO 286-1).

2. **Defensive Fit-Callout Auditor (`audit_fit_callout`)**:
   - Parses drawing callout strings such as `"Ø25 H7 (+0.021/0)"` or `"200 H7/g6"`, recomputes
     authoritative ISO 286 limits from the nominal + class code, and flags stale/mismatched
     parenthetical deviations printed on drawings.

3. **ISO 2768-1 / GB/T 1804 General Tolerances (`iso2768_general_tolerance`)**:
   - `f` (fine), `m` (medium), `c` (coarse), `v` (very coarse) for linear dimensions
     (`0.5–4000 mm`), broken edges (chamfer/fillet), and angular dimensions (by shorter leg).
   - Explicit fail-safe handling for `< 0.5 mm` (`requires_explicit_tolerance=True`, `tol_mm=None`)
     instead of raising `TypeError` on negation.

4. **Stable Ballooning, ISO 5457 / GB/T 14689 Zoning & BOM Reconciliation**:
   - `assign_stable_balloons(prev_order, current_ids)`: preserves existing balloon numbers when
     items are deleted and appends new items at the end (no cascading renumbering).
   - `compute_sheet_zone(x, y, width, height)`: maps sheet coordinates to ISO 5457 grid zones
     (e.g., `"B3"`), skipping ambiguous letters `I` and `O`.
   - `reconcile_bom_balloons(bom_items, balloons)`: bidirectional BOM-vs-balloon QA gate with
     `ConfidenceBudget` and structured exit codes (`0` pass, `1` fail, `2` warnings-only).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import json
import math
import re
from typing import Any, Literal, Sequence

GATE_METHOD_VERSION = "iso_fits_and_balloons/v1.0"

FitKind = Literal["clearance", "transition", "interference"]
GeneralClass = Literal["f", "m", "c", "v"]
GeneralKind = Literal["linear", "chamfer", "angular"]
Severity = Literal["error", "warning", "advisory"]

# ---------------------------------------------------------------------------
# ISO 286-1 / GB/T 1800.2 Tables (0 < d <= 500 mm, values in micrometres)
# ---------------------------------------------------------------------------

# Upper bounds of the 13 standard diameter bands (mm):
# (0,3], (3,6], (6,10], (10,18], (18,30], (30,50], (50,80],
# (80,120], (120,180], (180,250], (250,315], (315,400], (400,500]
_ISO286_BANDS_MM: tuple[float, ...] = (
    3.0, 6.0, 10.0, 18.0, 30.0, 50.0, 80.0, 120.0, 180.0, 250.0, 315.0, 400.0, 500.0
)

# Standard tolerance grades IT4..IT12 (um); IT4 included to compute Delta = IT5 - IT4
_IT_GRADES_UM: dict[int, tuple[int, ...]] = {
    4:  (3,   4,   4,   5,   6,   7,   8,  10,  12,  14,  16,  18,  20),
    5:  (4,   5,   6,   8,   9,  11,  13,  15,  18,  20,  23,  25,  27),
    6:  (6,   8,   9,  11,  13,  16,  19,  22,  25,  29,  32,  36,  40),
    7:  (10, 12,  15,  18,  21,  25,  30,  35,  40,  46,  52,  57,  63),
    8:  (14, 18,  22,  27,  33,  39,  46,  54,  63,  72,  81,  89,  97),
    9:  (25, 30,  36,  43,  52,  62,  74,  87, 100, 115, 130, 140, 155),
    10: (40, 48,  58,  70,  84, 100, 120, 140, 160, 185, 210, 230, 250),
    11: (60, 75,  90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400),
    12: (100, 120, 150, 180, 210, 250, 300, 350, 400, 460, 520, 570, 630),
}

# Shaft upper deviation `es` (um) for clearance shafts d, e, f, g, h
_SHAFT_ES_UM: dict[str, tuple[int, ...]] = {
    "d": (-20, -30, -40, -50, -65, -80, -100, -120, -145, -170, -190, -210, -230),
    "e": (-14, -20, -25, -32, -40, -50,  -60,  -72,  -85, -100, -110, -125, -135),
    "f": ( -6, -10, -13, -16, -20, -25,  -30,  -36,  -43,  -50,  -56,  -62,  -68),
    "g": ( -2,  -4,  -5,  -6,  -7,  -9,  -10,  -12,  -14,  -15,  -17,  -18,  -20),
    "h": (  0,   0,   0,   0,   0,   0,    0,    0,    0,    0,    0,    0,    0),
}

# Shaft lower deviation `ei` (um) for transition/interference shafts k (IT4..IT7), m, n, p
# Note: for `k` at grades >= IT8, ISO 286-1 defines ei = 0 for all bands.
_SHAFT_EI_UM: dict[str, tuple[int, ...]] = {
    "k": (0,  1,  1,  1,  2,  2,  2,  3,  3,  4,  4,  4,  4),
    "m": (2,  4,  6,  7,  8,  9, 11, 13, 15, 17, 20, 21, 23),
    "n": (4,  8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40),
    "p": (6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68),
}

_FIT_CLASS_RE = re.compile(r"^([A-Za-z]{1,2})(\d{1,2})$")
_CALLOUT_FIT_RE = re.compile(
    r"(?:[Øø⌀]\s*)?(\d+(?:\.\d+)?)\s*([A-Za-z]{1,2}\d{1,2})(?:\s*/\s*([a-z]{1,2}\d{1,2}))?"
    r"(?:\s*\(\s*([+-]?\d+(?:\.\d+)?)\s*/\s*([+-]?\d+(?:\.\d+)?)\s*\))?"
)


@dataclass(frozen=True)
class LimitSpec:
    nominal_mm: float
    tolerance_class: str
    is_hole: bool
    grade: int
    it_um: int
    upper_um: float
    lower_um: float
    upper_mm: float
    lower_mm: float
    max_mm: float
    min_mm: float


@dataclass(frozen=True)
class FitResult:
    nominal_mm: float
    hole: LimitSpec
    shaft: LimitSpec
    fit_kind: FitKind
    max_clearance_um: float
    min_clearance_um: float
    max_clearance_mm: float
    min_clearance_mm: float


@dataclass(frozen=True)
class CalloutAuditResult:
    raw_callout: str
    passed: bool
    nominal_mm: float | None
    hole_or_single_class: str | None
    shaft_class: str | None
    expected_upper_mm: float | None
    expected_lower_mm: float | None
    printed_upper_mm: float | None
    printed_lower_mm: float | None
    message: str


def _band_index(nominal_mm: float) -> int:
    if not math.isfinite(nominal_mm) or nominal_mm <= 0.0 or nominal_mm > 500.0:
        raise ValueError(f"ISO 286-1 nominal diameter must be in (0, 500] mm, got {nominal_mm}.")
    for idx, upper in enumerate(_ISO286_BANDS_MM):
        if nominal_mm <= upper:
            return idx
    raise ValueError(f"Nominal diameter {nominal_mm} out of ISO 286-1 range.")


def iso286_limit(nominal_mm: float, tolerance_class: str) -> LimitSpec:
    """Compute ISO 286-1 / GB/T 1800.2 upper & lower deviations for a hole or shaft class."""
    cls = tolerance_class.strip()
    m = _FIT_CLASS_RE.match(cls)
    if not m:
        raise ValueError(f"Invalid ISO 286 tolerance class: {tolerance_class!r}")
    letters, grade_str = m.group(1), m.group(2)
    grade = int(grade_str)
    if grade < 5 or grade > 12:
        raise ValueError(f"Supported ISO 286 IT grades are IT5..IT12, got IT{grade}.")

    is_hole = letters.isupper()
    if not is_hole and not letters.islower():
        raise ValueError(f"Tolerance class letters must be all uppercase (hole) or lowercase (shaft): {cls!r}")

    idx = _band_index(nominal_mm)
    it_um = _IT_GRADES_UM[grade][idx]
    delta_um = it_um - _IT_GRADES_UM[grade - 1][idx]
    key = letters.lower()

    if key == "js":
        half = it_um // 2 if (it_um % 2 == 1 and grade >= 7) else it_um / 2.0
        upper_um = float(half)
        lower_um = float(-half)
    elif not is_hole:
        if key in _SHAFT_ES_UM:
            es = _SHAFT_ES_UM[key][idx]
            upper_um = float(es)
            lower_um = float(es - it_um)
        elif key in _SHAFT_EI_UM:
            ei = 0 if (key == "k" and grade >= 8) else _SHAFT_EI_UM[key][idx]
            lower_um = float(ei)
            upper_um = float(ei + it_um)
        else:
            raise ValueError(f"Unsupported shaft fundamental deviation {letters!r}.")
    else:
        if key in _SHAFT_ES_UM:
            # Hole A..H: EI = -es, ES = EI + IT
            ei = -_SHAFT_ES_UM[key][idx]
            lower_um = float(ei)
            upper_um = float(ei + it_um)
        elif key in _SHAFT_EI_UM:
            # Hole K, M, N, P: ES = -ei (+ Delta for applicable grades)
            base_ei = _SHAFT_EI_UM[key][idx]
            if key == "k":
                es = (-base_ei + delta_um) if grade <= 8 else 0
            elif key == "m":
                if idx == 10 and grade == 6:
                    # ISO 286-1 unique exception: 250 < d <= 315 mm M6 hole has ES = -9 um
                    es = -9
                else:
                    es = (-base_ei + delta_um) if grade <= 8 else -base_ei
            elif key == "n":
                if idx == 0 and grade <= 8:
                    # ISO 286-1: <= 3 mm N hole has ES = -4 (no delta for <=3 mm)
                    es = -base_ei
                else:
                    es = (-base_ei + delta_um) if grade <= 8 else -base_ei
            else:  # key == "p"
                es = (-base_ei + delta_um) if grade <= 7 else -base_ei
            upper_um = float(es)
            lower_um = float(es - it_um)
        else:
            raise ValueError(f"Unsupported hole fundamental deviation {letters!r}.")

    upper_mm = round(upper_um / 1000.0, 6)
    lower_mm = round(lower_um / 1000.0, 6)
    return LimitSpec(
        nominal_mm=float(nominal_mm),
        tolerance_class=cls,
        is_hole=is_hole,
        grade=grade,
        it_um=it_um,
        upper_um=upper_um,
        lower_um=lower_um,
        upper_mm=upper_mm,
        lower_mm=lower_mm,
        max_mm=round(nominal_mm + upper_mm, 6),
        min_mm=round(nominal_mm + lower_mm, 6),
    )


def iso286_fit(nominal_mm: float, hole_class: str, shaft_class: str) -> FitResult:
    """Evaluate a hole/shaft ISO 286-1 fit pair and classify clearance/transition/interference."""
    hole = iso286_limit(nominal_mm, hole_class)
    shaft = iso286_limit(nominal_mm, shaft_class)
    if not hole.is_hole:
        raise ValueError(f"Expected uppercase hole class, got {hole_class!r}.")
    if shaft.is_hole:
        raise ValueError(f"Expected lowercase shaft class, got {shaft_class!r}.")

    max_clr_um = hole.upper_um - shaft.lower_um
    min_clr_um = hole.lower_um - shaft.upper_um
    if min_clr_um >= 0.0:
        kind: FitKind = "clearance"
    elif max_clr_um <= 0.0:
        kind = "interference"
    else:
        kind = "transition"

    return FitResult(
        nominal_mm=float(nominal_mm),
        hole=hole,
        shaft=shaft,
        fit_kind=kind,
        max_clearance_um=max_clr_um,
        min_clearance_um=min_clr_um,
        max_clearance_mm=round(max_clr_um / 1000.0, 6),
        min_clearance_mm=round(min_clr_um / 1000.0, 6),
    )


def audit_fit_callout(callout: str, *, tol_mm: float = 1e-4) -> CalloutAuditResult:
    """Re-derive ISO 286 deviations from a drawing callout and flag stale/mismatched text."""
    if not math.isfinite(tol_mm) or tol_mm < 0:
        raise ValueError("tol_mm must be finite and nonnegative")
    # Reject a valid prefix followed by an invalid shaft class or deviation.
    m = _CALLOUT_FIT_RE.fullmatch(callout.strip())
    if not m:
        return CalloutAuditResult(
            raw_callout=callout,
            passed=False,
            nominal_mm=None,
            hole_or_single_class=None,
            shaft_class=None,
            expected_upper_mm=None,
            expected_lower_mm=None,
            printed_upper_mm=None,
            printed_lower_mm=None,
            message=f"Could not parse ISO 286 fit callout from {callout!r}.",
        )

    nom = float(m.group(1))
    cls1 = m.group(2)
    cls2 = m.group(3)
    p_up = float(m.group(4)) if m.group(4) is not None else None
    p_lo = float(m.group(5)) if m.group(5) is not None else None

    try:
        spec = iso286_limit(nom, cls1)
        if cls2 is not None:
            iso286_fit(nom, cls1, cls2)
    except ValueError as exc:
        return CalloutAuditResult(
            raw_callout=callout,
            passed=False,
            nominal_mm=nom,
            hole_or_single_class=cls1,
            shaft_class=cls2,
            expected_upper_mm=None,
            expected_lower_mm=None,
            printed_upper_mm=p_up,
            printed_lower_mm=p_lo,
            message=str(exc),
        )

    if p_up is not None and p_lo is not None:
        ok = abs(p_up - spec.upper_mm) <= tol_mm and abs(p_lo - spec.lower_mm) <= tol_mm
        msg = (
            "Printed deviations match ISO 286-1 table."
            if ok
            else (
                f"Stale/mismatched deviations for {nom:g} {cls1}: printed ({p_up:+.4f}/{p_lo:+.4f}), "
                f"expected ({spec.upper_mm:+.4f}/{spec.lower_mm:+.4f})."
            )
        )
        return CalloutAuditResult(
            raw_callout=callout,
            passed=ok,
            nominal_mm=nom,
            hole_or_single_class=cls1,
            shaft_class=cls2,
            expected_upper_mm=spec.upper_mm,
            expected_lower_mm=spec.lower_mm,
            printed_upper_mm=p_up,
            printed_lower_mm=p_lo,
            message=msg,
        )

    return CalloutAuditResult(
        raw_callout=callout,
        passed=True,
        nominal_mm=nom,
        hole_or_single_class=cls1,
        shaft_class=cls2,
        expected_upper_mm=spec.upper_mm,
        expected_lower_mm=spec.lower_mm,
        printed_upper_mm=None,
        printed_lower_mm=None,
        message=f"Valid ISO 286-1 callout ({nom:g} {cls1}: {spec.upper_mm:+.4f}/{spec.lower_mm:+.4f} mm).",
    )


# ---------------------------------------------------------------------------
# ISO 2768-1 / GB/T 1804 General Tolerances (f, m, c, v)
# ---------------------------------------------------------------------------

# Linear bands (mm): [0.5,3], (3,6], (6,30], (30,120], (120,400], (400,1000], (1000,2000], (2000,4000]
_ISO2768_LINEAR_BANDS: tuple[float, ...] = (3.0, 6.0, 30.0, 120.0, 400.0, 1000.0, 2000.0, 4000.0)
_ISO2768_LINEAR_MM: dict[GeneralClass, tuple[float | None, ...]] = {
    "f": (0.05, 0.05, 0.1,  0.15, 0.2,  0.3,  0.5,  None),
    "m": (0.1,  0.1,  0.2,  0.3,  0.5,  0.8,  1.2,  2.0),
    "c": (0.2,  0.3,  0.5,  0.8,  1.2,  2.0,  3.0,  4.0),
    "v": (None, 0.5,  1.0,  1.5,  2.5,  4.0,  6.0,  8.0),
}

# Broken edges (external radii & chamfer heights): [0.5,3], (3,6], (>6)
_ISO2768_CHAMFER_MM: dict[GeneralClass, tuple[float, float, float]] = {
    "f": (0.2, 0.5, 1.0),
    "m": (0.2, 0.5, 1.0),
    "c": (0.4, 1.0, 2.0),
    "v": (0.4, 1.0, 2.0),
}

# Angular tolerances (degrees) by length of shorter side (mm): <=10, (10,50], (50,120], (120,400], >400
_ISO2768_ANGULAR_BANDS: tuple[float, ...] = (10.0, 50.0, 120.0, 400.0)
_ISO2768_ANGULAR_DEG: dict[GeneralClass, tuple[float, ...]] = {
    "f": (1.0, 0.5, 20.0 / 60.0, 10.0 / 60.0, 5.0 / 60.0),
    "m": (1.0, 0.5, 20.0 / 60.0, 10.0 / 60.0, 5.0 / 60.0),
    "c": (1.5, 1.0, 0.5,         15.0 / 60.0, 10.0 / 60.0),
    "v": (3.0, 2.0, 1.0,         0.5,         20.0 / 60.0),
}


@dataclass(frozen=True)
class GeneralToleranceResult:
    kind: GeneralKind
    tolerance_class: GeneralClass
    nominal_mm: float
    tolerance_value: float | None
    unit: Literal["mm", "deg"]
    requires_explicit_tolerance: bool
    note: str


def iso2768_general_tolerance(
    nominal_mm: float,
    tolerance_class: GeneralClass = "m",
    *,
    kind: GeneralKind = "linear",
) -> GeneralToleranceResult:
    """Return ISO 2768-1 / GB/T 1804 general tolerance with safe `<0.5 mm` guard."""
    if tolerance_class not in ("f", "m", "c", "v"):
        raise ValueError(f"ISO 2768-1 class must be f/m/c/v, got {tolerance_class!r}.")
    if not math.isfinite(nominal_mm) or nominal_mm <= 0.0:
        raise ValueError(f"Nominal dimension must be positive finite, got {nominal_mm}.")

    if kind == "angular":
        idx = len(_ISO2768_ANGULAR_BANDS)
        for i, upper in enumerate(_ISO2768_ANGULAR_BANDS):
            if nominal_mm <= upper:
                idx = i
                break
        val = _ISO2768_ANGULAR_DEG[tolerance_class][idx]
        return GeneralToleranceResult(
            kind="angular",
            tolerance_class=tolerance_class,
            nominal_mm=nominal_mm,
            tolerance_value=val,
            unit="deg",
            requires_explicit_tolerance=False,
            note=f"ISO 2768-{tolerance_class} angular tolerance ±{val:.4f} deg.",
        )

    if nominal_mm < 0.5:
        return GeneralToleranceResult(
            kind=kind,
            tolerance_class=tolerance_class,
            nominal_mm=nominal_mm,
            tolerance_value=None,
            unit="mm",
            requires_explicit_tolerance=True,
            note="Dimensions < 0.5 mm are outside ISO 2768-1 and must be explicitly toleranced.",
        )

    if kind == "chamfer":
        idx = 0 if nominal_mm <= 3.0 else (1 if nominal_mm <= 6.0 else 2)
        val = _ISO2768_CHAMFER_MM[tolerance_class][idx]
        return GeneralToleranceResult(
            kind="chamfer",
            tolerance_class=tolerance_class,
            nominal_mm=nominal_mm,
            tolerance_value=val,
            unit="mm",
            requires_explicit_tolerance=False,
            note=f"ISO 2768-{tolerance_class} broken-edge tolerance ±{val} mm.",
        )

    if nominal_mm > 4000.0:
        return GeneralToleranceResult(
            kind="linear",
            tolerance_class=tolerance_class,
            nominal_mm=nominal_mm,
            tolerance_value=None,
            unit="mm",
            requires_explicit_tolerance=True,
            note="Dimensions > 4000 mm exceed ISO 2768-1 table range.",
        )

    idx = next(i for i, u in enumerate(_ISO2768_LINEAR_BANDS) if nominal_mm <= u)
    val = _ISO2768_LINEAR_MM[tolerance_class][idx]
    if val is None:
        return GeneralToleranceResult(
            kind="linear",
            tolerance_class=tolerance_class,
            nominal_mm=nominal_mm,
            tolerance_value=None,
            unit="mm",
            requires_explicit_tolerance=True,
            note=f"ISO 2768-{tolerance_class} has no general tolerance for {nominal_mm} mm; specify explicitly.",
        )
    return GeneralToleranceResult(
        kind="linear",
        tolerance_class=tolerance_class,
        nominal_mm=nominal_mm,
        tolerance_value=val,
        unit="mm",
        requires_explicit_tolerance=False,
        note=f"ISO 2768-{tolerance_class} linear tolerance ±{val} mm.",
    )


# ---------------------------------------------------------------------------
# Stable Ballooning, ISO 5457 Sheet Zoning & Bidirectional BOM Reconciler
# ---------------------------------------------------------------------------

_ISO5457_ROW_LETTERS = "ABCDEFGHJKLMNPQRSTUV"  # skips I and O per ISO 5457 / GB/T 14689


@dataclass(frozen=True)
class BalloonAssignment:
    item_no: int
    source_id: str
    is_new: bool


@dataclass(frozen=True)
class StableBalloonResult:
    assignments: list[BalloonAssignment]
    updated_order: list[str]
    retired_source_ids: list[str]


def assign_stable_balloons(
    previous_order: Sequence[str],
    current_source_ids: Sequence[str],
) -> StableBalloonResult:
    """Assign 1-based balloon numbers stably across drawing revisions.

    Surviving `source_id`s keep their original relative order and balloon numbers;
    deleted items are recorded in `retired_source_ids` without shifting surviving
    item numbers (slots remain reserved in `updated_order` via None-free mapping,
    or compactly tracked by original 1-based index). New items append after the
    highest prior number.
    """
    current_set = set(current_source_ids)
    seen_prev: set[str] = set()
    assignments: list[BalloonAssignment] = []
    retired: list[str] = []
    updated_order: list[str] = []

    for idx, sid in enumerate(previous_order, start=1):
        if sid in seen_prev:
            continue
        seen_prev.add(sid)
        updated_order.append(sid)
        if sid in current_set:
            assignments.append(BalloonAssignment(item_no=idx, source_id=sid, is_new=False))
        else:
            retired.append(sid)

    next_no = len(updated_order) + 1
    seen_cur: set[str] = set(seen_prev)
    for sid in current_source_ids:
        if sid in seen_cur:
            continue
        seen_cur.add(sid)
        updated_order.append(sid)
        assignments.append(BalloonAssignment(item_no=next_no, source_id=sid, is_new=True))
        next_no += 1

    return StableBalloonResult(
        assignments=assignments,
        updated_order=updated_order,
        retired_source_ids=retired,
    )


def compute_sheet_zone(
    x_mm: float,
    y_mm: float,
    sheet_width_mm: float,
    sheet_height_mm: float,
    *,
    cell_mm: float = 50.0,
) -> str:
    """Map `(x_mm, y_mm)` (origin at bottom-left) to an ISO 5457 / GB/T 14689 grid zone (e.g. 'B3')."""
    if sheet_width_mm <= 0 or sheet_height_mm <= 0 or cell_mm <= 0:
        raise ValueError("Sheet dimensions and cell_mm must be positive.")
    n_cols = max(1, int(round(sheet_width_mm / cell_mm)))
    n_rows = max(1, min(len(_ISO5457_ROW_LETTERS), int(round(sheet_height_mm / cell_mm))))

    cx = max(0.0, min(sheet_width_mm - 1e-9, x_mm))
    cy = max(0.0, min(sheet_height_mm - 1e-9, y_mm))

    col_idx = min(n_cols - 1, int(cx / (sheet_width_mm / n_cols)))
    # Row 'A' starts at top edge per ISO 5457
    row_from_top = min(n_rows - 1, int((sheet_height_mm - cy) / (sheet_height_mm / n_rows)))
    return f"{_ISO5457_ROW_LETTERS[row_from_top]}{col_idx + 1}"


@dataclass(frozen=True)
class BomItem:
    item_no: int
    part_name: str
    qty: int = 1


@dataclass(frozen=True)
class BalloonMarker:
    item_no: int
    x_mm: float
    y_mm: float
    zone: str | None = None


@dataclass(frozen=True)
class ReconciliationFinding:
    rule: str
    severity: Severity
    message: str


@dataclass(frozen=True)
class ConfidenceBudget:
    checked: list[str] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)


@dataclass
class BomBalloonReport:
    gate_method_version: str
    passed: bool
    exit_code: int
    bom_count: int
    balloon_count: int
    matched_item_nos: list[int]
    missing_balloons: list[int]
    orphan_balloons: list[int]
    zones_by_item: dict[int, list[str]]
    findings: list[ReconciliationFinding] = field(default_factory=list)
    confidence_budget: ConfidenceBudget = field(default_factory=ConfidenceBudget)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def reconcile_bom_balloons(
    bom_items: Sequence[BomItem],
    balloons: Sequence[BalloonMarker],
    *,
    sheet_width_mm: float = 1189.0,
    sheet_height_mm: float = 841.0,
) -> BomBalloonReport:
    """Bidirectionally reconcile BOM rows against drawing callout balloons & compute ISO 5457 zones."""
    findings: list[ReconciliationFinding] = []
    bom_map: dict[int, BomItem] = {}
    for item in bom_items:
        if item.qty <= 0:
            findings.append(
                ReconciliationFinding(
                    rule="non-positive-bom-qty",
                    severity="error",
                    message=f"BOM item #{item.item_no} ({item.part_name}) has invalid qty={item.qty}.",
                )
            )
        if item.item_no in bom_map:
            findings.append(
                ReconciliationFinding(
                    rule="duplicate-bom-item-no",
                    severity="error",
                    message=f"Duplicate BOM item number #{item.item_no}.",
                )
            )
        else:
            bom_map[item.item_no] = item

    balloon_nos: set[int] = set()
    zones_by_item: dict[int, list[str]] = {}
    for b in balloons:
        balloon_nos.add(b.item_no)
        z = b.zone or compute_sheet_zone(b.x_mm, b.y_mm, sheet_width_mm, sheet_height_mm)
        zones_by_item.setdefault(b.item_no, []).append(z)

    missing = sorted(set(bom_map) - balloon_nos)
    orphans = sorted(balloon_nos - set(bom_map))
    matched = sorted(set(bom_map) & balloon_nos)

    for m_no in missing:
        findings.append(
            ReconciliationFinding(
                rule="bom-item-missing-balloon",
                severity="error",
                message=f"BOM item #{m_no} ({bom_map[m_no].part_name}) has no callout balloon on the sheet.",
            )
        )
    for o_no in orphans:
        findings.append(
            ReconciliationFinding(
                rule="orphan-balloon",
                severity="error",
                message=f"Balloon #{o_no} at zone {zones_by_item.get(o_no, [])} does not exist in BOM.",
            )
        )

    budget = ConfidenceBudget(
        checked=[
            "bom_item_no_uniqueness",
            "bom_positive_quantity",
            "bidirectional_bom_balloon_coverage",
            "iso5457_sheet_zone_mapping",
        ],
        not_checked=[
            "3d_step_solid_count_matching",
            "leader_arrow_geometric_attachment_to_part_boundary",
        ],
        assumptions=[
            "BOM item numbers are 1-based integers uniquely identifying each part row.",
        ],
    )

    err_count = sum(1 for f in findings if f.severity == "error")
    warn_count = sum(1 for f in findings if f.severity == "warning")
    passed = err_count == 0 and len(budget.checked) >= 1
    exit_code = 1 if not passed else (2 if warn_count > 0 else 0)

    return BomBalloonReport(
        gate_method_version=GATE_METHOD_VERSION,
        passed=passed,
        exit_code=exit_code,
        bom_count=len(bom_items),
        balloon_count=len(balloons),
        matched_item_nos=matched,
        missing_balloons=missing,
        orphan_balloons=orphans,
        zones_by_item=zones_by_item,
        findings=findings,
        confidence_budget=budget,
    )


def _build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="iso_fits_and_balloons",
        description="ISO 286-1 fits, ISO 2768-1 general tolerances & BOM/balloon reconciler.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    p_fit = sub.add_parser("fit", help="Compute ISO 286-1 hole/shaft fit.")
    p_fit.add_argument("nominal_mm", type=float)
    p_fit.add_argument("hole_class")
    p_fit.add_argument("shaft_class")
    p_fit.add_argument("--json", action="store_true", dest="as_json")

    p_aud = sub.add_parser("audit-callout", help="Audit a drawing fit callout string.")
    p_aud.add_argument("callout")
    p_aud.add_argument("--json", action="store_true", dest="as_json")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_cli().parse_args(argv)
    if args.cmd == "fit":
        res = iso286_fit(args.nominal_mm, args.hole_class, args.shaft_class)
        if args.as_json:
            print(json.dumps(asdict(res), indent=2, ensure_ascii=False))
        else:
            print(
                f"Ø{res.nominal_mm:g} {res.hole.tolerance_class}/{res.shaft.tolerance_class} -> "
                f"{res.fit_kind} | clearance=[{res.min_clearance_um:+.1f}, {res.max_clearance_um:+.1f}] um"
            )
        return 0
    aud = audit_fit_callout(args.callout)
    if args.as_json:
        print(json.dumps(asdict(aud), indent=2, ensure_ascii=False))
    else:
        print(f"[{'PASS' if aud.passed else 'FAIL'}] {aud.message}")
    return 0 if aud.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
