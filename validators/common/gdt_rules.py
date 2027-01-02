"""GD&T symbolic rule engine, FCF parser/validator, DRF DOF matrix,
MMC/LMC virtual-condition calculator, and three-state PMI gap auditor.

Pure-Python (+ ``ezdxf``), strictly zero-OCCT.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import re
from typing import Any, Literal

import ezdxf

STANDARD_ISO_GBT = "GB_T_1182_ISO_1101"
STANDARD_ASME = "ASME_Y14_5_2018"
SUPPORTED_STANDARDS = frozenset({STANDARD_ISO_GBT, STANDARD_ASME})

CHARACTERISTICS: dict[str, tuple[str, ...]] = {
    "form": ("straightness", "flatness", "circularity", "cylindricity"),
    "profile": ("profile_line", "profile_surface"),
    "orientation": ("perpendicularity", "angularity", "parallelism"),
    "location": ("position", "concentricity", "symmetry"),
    "runout": ("circular_runout", "total_runout"),
}

CHARACTERISTIC_TO_CATEGORY: dict[str, str] = {
    char: category
    for category, chars in CHARACTERISTICS.items()
    for char in chars
}
ALL_CHARACTERISTICS = frozenset(CHARACTERISTIC_TO_CATEGORY)

UNICODE_TO_CHAR: dict[str, str] = {
    "⎯": "straightness",
    "⏥": "flatness",
    "○": "circularity",
    "⌭": "cylindricity",
    "⌒": "profile_line",
    "⌓": "profile_surface",
    "⊥": "perpendicularity",
    "∠": "angularity",
    "∥": "parallelism",
    "⌖": "position",
    "◎": "concentricity",
    "⌯": "symmetry",
    "↗": "circular_runout",
    "⌰": "total_runout",
}

AUTOCAD_GDT_TO_CHAR: dict[str, str] = {
    "u": "straightness",
    "c": "flatness",
    "e": "circularity",
    "g": "cylindricity",
    "k": "profile_line",
    "d": "profile_surface",
    "b": "perpendicularity",
    "a": "angularity",
    "f": "parallelism",
    "j": "position",
    "r": "concentricity",
    "i": "symmetry",
    "h": "circular_runout",
    "t": "total_runout",
    "n": "Ø",
    "m": "M",
    "l": "L",
    "s": "S",
}

FORBIDDEN_DATUM_LETTERS = frozenset({"I", "O", "Q"})
VALID_MODIFIERS = frozenset({None, "M", "L", "S"})
VALID_DATUM_FEATURE_TYPES = frozenset(
    {"plane", "cylinder_axis", "center_plane", "point_sphere"}
)
ALL_DOFS: tuple[str, ...] = ("Tx", "Ty", "Tz", "Rx", "Ry", "Rz")

_NO_DIAMETER_ZONE = frozenset(
    {
        "flatness",
        "circularity",
        "cylindricity",
        "profile_line",
        "profile_surface",
        "circular_runout",
        "total_runout",
    }
)
_NO_MATERIAL_MODIFIER = frozenset(
    {
        "flatness",
        "circularity",
        "cylindricity",
        "profile_line",
        "profile_surface",
        "circular_runout",
        "total_runout",
    }
)
_DATUM_REQUIRED_CATEGORIES = frozenset({"orientation", "location", "runout"})
_ASME_DEPRECATED_CHARS = frozenset({"concentricity", "symmetry"})

_CHAR_ALIASES: dict[str, str] = {
    **{c: c for c in ALL_CHARACTERISTICS},
    "straight": "straightness",
    "flat": "flatness",
    "roundness": "circularity",
    "profile_of_line": "profile_line",
    "profile_of_a_line": "profile_line",
    "profile_of_surface": "profile_surface",
    "profile_of_a_surface": "profile_surface",
    "perp": "perpendicularity",
    "ang": "angularity",
    "para": "parallelism",
    "pos": "position",
    "true_position": "position",
    "conc": "concentricity",
    "sym": "symmetry",
    "runout": "circular_runout",
    "total_run": "total_runout",
}

_GDT_FONT_RE = re.compile(r"\{\\F[^;}]*gdt[^;}]*;([^}]*)\}", re.IGNORECASE)
_MTEXT_FONT_RE = re.compile(r"\{\\[fF][^;]*;([^}]*)\}")
_MTEXT_CODE_RE = re.compile(r"\\[A-Za-z][^;]*;")
_NUMBER_RE = re.compile(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
_MODIFIER_TOKEN_RE = re.compile(r"\(([MLSE])\)|([ⓂⓁⓈ])")
_DATUM_LABEL_RE = re.compile(r"^[A-Z]+(?:-[A-Z]+)*$")


@dataclass(frozen=True)
class DatumRef:
    """Reference to a datum feature inside a Feature Control Frame."""

    label: str
    modifier: str | None = None
    feature_type: str = "plane"
    is_fos: bool = False


@dataclass(frozen=True)
class FeatureControlFrame:
    """Structured representation of a GD&T Feature Control Frame."""

    characteristic: str
    tolerance: float
    diameter_zone: bool = False
    modifier: str | None = None
    datums: tuple[DatumRef, ...] = ()
    feature_is_fos: bool = True
    feature_envelope_modifier: str | None = None
    raw_text: str = ""


@dataclass(frozen=True)
class GdtIssue:
    """Validation or audit finding."""

    code: str
    severity: Literal["ERROR", "WARNING"]
    message: str


@dataclass(frozen=True)
class PmiRequirement:
    """Expected GD&T requirement for three-state PMI completeness auditing."""

    req_id: str
    feature_name: str
    characteristic: str
    required_datums: tuple[str, ...] = ()


def _replace_autocad_gdt_inline(match: re.Match[str]) -> str:
    payload = match.group(1)
    out: list[str] = []
    for ch in payload:
        mapped = AUTOCAD_GDT_TO_CHAR.get(ch.lower())
        if mapped == "Ø":
            out.append("Ø")
        elif mapped in {"M", "L", "S"}:
            out.append(f"({mapped})")
        elif mapped is not None:
            out.append(mapped)
        else:
            out.append(ch)
    return "".join(out)


def _normalize_fcf_raw(raw: str) -> str:
    text = raw.strip()
    text = _GDT_FONT_RE.sub(_replace_autocad_gdt_inline, text)
    text = text.replace("%%c", "Ø").replace("%%C", "Ø")
    text = text.replace("⌀", "Ø")
    text = text.replace("Ⓜ", "(M)").replace("Ⓛ", "(L)").replace("Ⓢ", "(S)")
    text = _MTEXT_FONT_RE.sub(r"\1", text)
    text = _MTEXT_CODE_RE.sub("", text)
    text = text.replace("{", "").replace("}", "")
    return text.strip()


def _parse_characteristic(token: str) -> str:
    cleaned = token.strip()
    if not cleaned:
        raise ValueError("Empty GD&T characteristic")
    if cleaned in UNICODE_TO_CHAR:
        return UNICODE_TO_CHAR[cleaned]
    for sym, char in UNICODE_TO_CHAR.items():
        if sym in cleaned:
            return char
    norm = re.sub(r"[\s\-]+", "_", cleaned.lower())
    if norm in _CHAR_ALIASES:
        return _CHAR_ALIASES[norm]
    if len(cleaned) == 1 and cleaned.lower() in AUTOCAD_GDT_TO_CHAR:
        mapped = AUTOCAD_GDT_TO_CHAR[cleaned.lower()]
        if mapped in ALL_CHARACTERISTICS:
            return mapped
    raise ValueError(f"Unparseable GD&T characteristic: {token!r}")


def _extract_modifier(text: str) -> tuple[str | None, str]:
    mod: str | None = None
    m = _MODIFIER_TOKEN_RE.search(text)
    if m:
        if m.group(1):
            token = m.group(1)
            if token in {"M", "L", "S"}:
                mod = token
        elif m.group(2):
            mod = {"Ⓜ": "M", "Ⓛ": "L", "Ⓢ": "S"}[m.group(2)]
        text = text[: m.start()] + text[m.end() :]
    return mod, text.strip()


def _parse_tolerance_cell(token: str) -> tuple[float, bool, str | None]:
    cell = token.strip()
    if not cell:
        raise ValueError("Missing tolerance compartment")
    diameter_zone = False
    if "Ø" in cell:
        diameter_zone = True
        cell = cell.replace("Ø", "")

    # Check for any unknown parenthesized modifier (only M, L, S allowed)
    for paren in re.findall(r"\([^)]*\)", cell):
        if paren not in {"(M)", "(L)", "(S)"}:
            raise ValueError(f"Unknown or illegal material modifier {paren!r} in {token!r}")

    modifier, cell = _extract_modifier(cell)
    cell = cell.strip()
    # Reject any remaining modifier-like parentheses (e.g., multiple modifiers)
    if "(" in cell or ")" in cell:
        raise ValueError(f"Unexpected modifier or parentheses in tolerance {token!r}")

    num_match = _NUMBER_RE.fullmatch(cell)
    if not num_match:
        raise ValueError(f"Missing, non-numeric, or trailing garbage in tolerance value {token!r}")
    value = float(num_match.group(0))
    if not math.isfinite(value):
        raise ValueError(f"Non-finite tolerance value in {token!r}")
    return value, diameter_zone, modifier


def _parse_datum_cell(token: str) -> DatumRef | None:
    cell = token.strip()
    if not cell:
        return None
    modifier, label = _extract_modifier(cell)
    label = re.sub(r"\s+", "", label).upper()
    if not label:
        return None
    is_fos = modifier in {"M", "L"}
    return DatumRef(label=label, modifier=modifier, feature_type="plane", is_fos=is_fos)


def parse_fcf_string(raw: str, *, feature_is_fos: bool = True) -> FeatureControlFrame:
    """Parse a pipe-delimited, AutoCAD ``TOLERANCE`` ``%%v``, or Unicode FCF string."""
    if not raw or not raw.strip():
        raise ValueError("FCF string is empty")

    normalized = _normalize_fcf_raw(raw)
    if "%%v" in normalized or "%%V" in normalized:
        parts = [p.strip() for p in re.split(r"%%[vV]", normalized)]
    elif "|" in normalized:
        parts = [p.strip() for p in normalized.split("|")]
    else:
        # Attempt single-line Unicode form like "⌖ Ø0.2(M) A B" or "⌖ 0.2 (M) A B"
        tokens = normalized.split()
        if len(tokens) < 2:
            raise ValueError(f"Cannot parse FCF string: {raw!r}")
        if len(tokens) >= 3 and re.fullmatch(r"\([^)]+\)|[ⓂⓁⓈ]", tokens[2]):
            parts = [tokens[0], f"{tokens[1]}{tokens[2]}", *tokens[3:]]
        else:
            parts = [tokens[0], tokens[1], *tokens[2:]]

    parts = [p for p in parts if p != ""]
    if len(parts) < 2:
        raise ValueError(f"FCF requires characteristic and tolerance compartments: {raw!r}")

    characteristic = _parse_characteristic(parts[0])
    tolerance, diameter_zone, modifier = _parse_tolerance_cell(parts[1])

    datums: list[DatumRef] = []
    for datum_tok in parts[2:]:
        dref = _parse_datum_cell(datum_tok)
        if dref is not None:
            datums.append(dref)

    return FeatureControlFrame(
        characteristic=characteristic,
        tolerance=tolerance,
        diameter_zone=diameter_zone,
        modifier=modifier,
        datums=tuple(datums),
        feature_is_fos=feature_is_fos,
        raw_text=raw,
    )


def analyze_drf_dof(datums: Sequence[DatumRef]) -> dict[str, Any]:
    """Compute constrained/unconstrained DOFs for a datum reference frame (DRF)."""
    constrained: list[str] = []
    constrained_set: set[str] = set()
    redundant: list[str] = []

    for idx, datum in enumerate(datums):
        remaining = [d for d in ALL_DOFS if d not in constrained_set]
        if idx >= 3 or not remaining:
            redundant.append(datum.label)
            continue

        ftype = datum.feature_type
        if ftype not in VALID_DATUM_FEATURE_TYPES:
            ftype = "plane"

        candidates: tuple[str, ...]
        if idx == 0:
            if ftype == "cylinder_axis":
                candidates = ("Tx", "Ty", "Rx", "Ry")
            elif ftype == "point_sphere":
                candidates = ("Tx", "Ty", "Tz")
            else:
                # plane or center_plane
                candidates = ("Tz", "Rx", "Ry")
            added = [d for d in candidates if d not in constrained_set]
        elif idx == 1:
            if ftype == "cylinder_axis":
                candidates = ("Tx", "Ty", "Rz", "Tz")
                added = [d for d in candidates if d not in constrained_set][:2]
            elif ftype == "point_sphere":
                candidates = ("Tx", "Ty", "Tz", "Rx", "Ry")
                added = [d for d in candidates if d not in constrained_set][:2]
            else:
                # plane or center_plane
                if {"Tx", "Ty", "Rx", "Ry"}.issubset(constrained_set):
                    # Primary was cylinder_axis: perpendicular plane locks Tz (+1)
                    added = [d for d in ("Tz",) if d not in constrained_set]
                else:
                    # Orthogonal secondary plane locks Ty, Rz (+2)
                    candidates = ("Ty", "Rz", "Tx", "Tz", "Rx", "Ry")
                    added = [d for d in candidates if d not in constrained_set][:2]
        else:
            # idx == 2 (tertiary datum)
            if ftype == "point_sphere":
                candidates = ("Tx", "Ty", "Tz")
                added = [d for d in candidates if d not in constrained_set][:1]
            elif ftype == "cylinder_axis":
                candidates = ("Tx", "Ty", "Rz", "Tz")
                added = [d for d in candidates if d not in constrained_set][:1]
            else:
                candidates = ("Tx", "Rz", "Ty", "Tz", "Rx", "Ry")
                added = [d for d in candidates if d not in constrained_set][:1]

        if not added:
            redundant.append(datum.label)
        else:
            for dof in added:
                constrained.append(dof)
                constrained_set.add(dof)

    unconstrained = [d for d in ALL_DOFS if d not in constrained_set]
    return {
        "constrained_dofs": constrained,
        "unconstrained_dofs": unconstrained,
        "dof_count": len(constrained),
        "redundant_datums": redundant,
        "fully_constrained": len(constrained) == 6,
    }


def _default_size_principle(standard: str, envelope_modifier: str | None) -> str:
    if standard == STANDARD_ASME:
        if envelope_modifier == "I":
            return "INDEPENDENCY_ISO_8015"
        return "ENVELOPE_RULE_1"
    if envelope_modifier == "E":
        return "ENVELOPE_RULE_1"
    return "INDEPENDENCY_ISO_8015"


def validate_fcf(
    fcf: FeatureControlFrame,
    *,
    standard: str = STANDARD_ISO_GBT,
) -> dict[str, Any]:
    """Validate a Feature Control Frame against ISO/GB/T or ASME Y14.5-2018 rules."""
    if standard not in SUPPORTED_STANDARDS:
        raise ValueError(f"Unsupported standard: {standard!r}")

    issues: list[GdtIssue] = []
    char = fcf.characteristic
    category = CHARACTERISTIC_TO_CATEGORY.get(char)

    if category is None:
        issues.append(
            GdtIssue(
                code="UNKNOWN_CHARACTERISTIC",
                severity="ERROR",
                message=f"Unknown geometric characteristic: {char!r}",
            )
        )

    if isinstance(fcf.tolerance, bool) or not math.isfinite(fcf.tolerance) or fcf.tolerance < 0.0:
        issues.append(
            GdtIssue(
                code="INVALID_TOLERANCE",
                severity="ERROR",
                message=f"Tolerance must be finite and >= 0.0, got {fcf.tolerance!r}",
            )
        )
    elif fcf.tolerance == 0.0 and fcf.modifier not in {"M", "L"}:
        issues.append(
            GdtIssue(
                code="ZERO_TOL_REQUIRES_MM_LM",
                severity="ERROR",
                message="Zero geometric tolerance is only legal with MMC (M) or LMC (L) modifier",
            )
        )

    if fcf.modifier not in VALID_MODIFIERS:
        issues.append(
            GdtIssue(
                code="INVALID_MODIFIER",
                severity="ERROR",
                message=f"Invalid material modifier: {fcf.modifier!r}",
            )
        )

    if category == "form" and fcf.datums:
        issues.append(
            GdtIssue(
                code="FORM_WITH_DATUM",
                severity="ERROR",
                message=f"Form tolerance '{char}' must not reference datum features",
            )
        )

    if category in _DATUM_REQUIRED_CATEGORIES and not fcf.datums:
        issues.append(
            GdtIssue(
                code="MISSING_REQUIRED_DATUM",
                severity="ERROR",
                message=f"{category.capitalize()} tolerance '{char}' requires at least one datum",
            )
        )

    if standard == STANDARD_ASME and char in _ASME_DEPRECATED_CHARS:
        issues.append(
            GdtIssue(
                code="ASME_DEPRECATED_CHARACTERISTIC",
                severity="ERROR",
                message=f"Characteristic '{char}' is deprecated in {STANDARD_ASME}",
            )
        )

    if fcf.diameter_zone and char in _NO_DIAMETER_ZONE:
        issues.append(
            GdtIssue(
                code="ILLEGAL_DIAMETER_ZONE",
                severity="ERROR",
                message=f"Diameter zone (Ø) is illegal for '{char}'",
            )
        )
    elif char == "straightness" and fcf.diameter_zone and not fcf.feature_is_fos:
        issues.append(
            GdtIssue(
                code="ILLEGAL_DIAMETER_ZONE",
                severity="ERROR",
                message="Diameter zone (Ø) on 'straightness' is only legal on a feature of size (FOS)",
            )
        )

    if fcf.modifier in {"M", "L"}:
        if char in _NO_MATERIAL_MODIFIER:
            issues.append(
                GdtIssue(
                    code="ILLEGAL_MATERIAL_MODIFIER",
                    severity="ERROR",
                    message=f"Material modifier '{fcf.modifier}' is illegal for '{char}'",
                )
            )
        if not fcf.feature_is_fos:
            issues.append(
                GdtIssue(
                    code="MODIFIER_ON_NON_FOS",
                    severity="ERROR",
                    message=f"Material modifier '{fcf.modifier}' requires a feature of size (FOS)",
                )
            )

    seen_labels: set[str] = set()
    seen_sub_labels: set[str] = set()
    for d in fcf.datums:
        norm_label = d.label.strip().upper()
        if not _DATUM_LABEL_RE.fullmatch(norm_label):
            issues.append(
                GdtIssue(
                    code="INVALID_DATUM_LABEL",
                    severity="ERROR",
                    message=f"Invalid datum label {d.label!r}",
                )
            )
            continue

        if norm_label in seen_labels:
            issues.append(
                GdtIssue(
                    code="DUPLICATE_DATUM",
                    severity="ERROR",
                    message=f"Duplicate datum label '{norm_label}' in FCF",
                )
            )
        else:
            seen_labels.add(norm_label)

        sub_labels = norm_label.split("-")
        local_seen: set[str] = set()
        for sub_label in sub_labels:
            if sub_label in local_seen:
                issues.append(
                    GdtIssue(
                        code="DUPLICATE_DATUM",
                        severity="ERROR",
                        message=f"Duplicate datum letter '{sub_label}' inside compound datum '{norm_label}'",
                    )
                )
            elif sub_label in seen_sub_labels and len(sub_labels) > 1 or sub_label in seen_sub_labels and norm_label != sub_label:
                issues.append(
                    GdtIssue(
                        code="DUPLICATE_DATUM",
                        severity="ERROR",
                        message=f"Overlapping datum letter '{sub_label}' in datum '{norm_label}'",
                    )
                )
            elif sub_label in seen_sub_labels:
                # Already reported as duplicate exact label if norm_label was repeated;
                # if norm_label is a single letter overlapping a prior compound datum, report it.
                if sum(1 for lbl in seen_labels if lbl == norm_label) == 1:
                    issues.append(
                        GdtIssue(
                            code="DUPLICATE_DATUM",
                            severity="ERROR",
                            message=f"Overlapping datum letter '{sub_label}' in datum '{norm_label}'",
                        )
                    )
            local_seen.add(sub_label)
            seen_sub_labels.add(sub_label)

            if sub_label in FORBIDDEN_DATUM_LETTERS:
                issues.append(
                    GdtIssue(
                        code="FORBIDDEN_DATUM_LETTER",
                        severity="ERROR",
                        message=f"Datum letter '{sub_label}' is forbidden by ISO 5459 / ASME Y14.5",
                    )
                )

        if d.modifier not in VALID_MODIFIERS:
            issues.append(
                GdtIssue(
                    code="INVALID_DATUM_MODIFIER",
                    severity="ERROR",
                    message=f"Invalid modifier {d.modifier!r} on datum '{norm_label}'",
                )
            )
        elif d.modifier in {"M", "L"} and not d.is_fos:
            issues.append(
                GdtIssue(
                    code="DATUM_MODIFIER_ON_NON_FOS",
                    severity="ERROR",
                    message=f"Datum '{norm_label}' modifier '{d.modifier}' requires a datum feature of size",
                )
            )

    drf_dof = analyze_drf_dof(fcf.datums)
    has_errors = any(issue.severity == "ERROR" for issue in issues)
    return {
        "valid": not has_errors,
        "standard": standard,
        "default_size_principle": _default_size_principle(
            standard, fcf.feature_envelope_modifier
        ),
        "issues": issues,
        "drf_dof": drf_dof,
    }


def compute_virtual_condition(
    *,
    feature_kind: str,
    nominal_size: float,
    upper_dev: float,
    lower_dev: float,
    geo_tol: float,
    material_modifier: str = "MMC",
    actual_size: float | None = None,
) -> dict[str, Any]:
    """Compute MMC/LMC sizes, virtual condition, bonus tolerance, and total geo tol."""
    if feature_kind not in {"internal", "external"}:
        raise ValueError(f"feature_kind must be 'internal' or 'external', got {feature_kind!r}")
    if material_modifier not in {"RFS", "MMC", "LMC"}:
        raise ValueError(
            f"material_modifier must be 'RFS', 'MMC', or 'LMC', got {material_modifier!r}"
        )

    for name, val in (
        ("nominal_size", nominal_size),
        ("upper_dev", upper_dev),
        ("lower_dev", lower_dev),
        ("geo_tol", geo_tol),
    ):
        if isinstance(val, bool) or not math.isfinite(val):
            raise ValueError(f"{name} must be a finite number, got {val!r}")
    if actual_size is not None and (isinstance(actual_size, bool) or not math.isfinite(actual_size)):
        raise ValueError(f"actual_size must be a finite number, got {actual_size!r}")

    if nominal_size <= 0.0:
        raise ValueError(f"nominal_size must be > 0, got {nominal_size!r}")
    if lower_dev > upper_dev:
        raise ValueError(f"lower_dev ({lower_dev}) must be <= upper_dev ({upper_dev})")
    if nominal_size + lower_dev <= 0.0:
        raise ValueError(
            f"min_size (nominal_size + lower_dev = {nominal_size + lower_dev}) must be > 0"
        )
    if geo_tol < 0.0:
        raise ValueError(f"geo_tol must be >= 0, got {geo_tol!r}")
    if geo_tol == 0.0 and material_modifier not in {"MMC", "LMC"}:
        raise ValueError("geo_tol == 0 requires material_modifier in ('MMC', 'LMC')")

    min_size = nominal_size + lower_dev
    max_size = nominal_size + upper_dev

    if feature_kind == "internal":
        mmc_size = min_size
        lmc_size = max_size
        if material_modifier == "MMC":
            vc = mmc_size - geo_tol
        elif material_modifier == "LMC":
            vc = lmc_size + geo_tol
        else:
            vc = None
    else:
        mmc_size = max_size
        lmc_size = min_size
        if material_modifier == "MMC":
            vc = mmc_size + geo_tol
        elif material_modifier == "LMC":
            vc = lmc_size - geo_tol
        else:
            vc = None

    in_size_spec: bool | None = None
    bonus_tolerance = 0.0
    if actual_size is not None:
        in_size_spec = (min_size - 1e-12) <= actual_size <= (max_size + 1e-12)
        if in_size_spec and material_modifier == "MMC":
            raw_bonus = (actual_size - mmc_size) if feature_kind == "internal" else (mmc_size - actual_size)
            bonus_tolerance = max(0.0, raw_bonus)
        elif in_size_spec and material_modifier == "LMC":
            raw_bonus = (lmc_size - actual_size) if feature_kind == "internal" else (actual_size - lmc_size)
            bonus_tolerance = max(0.0, raw_bonus)

    total_geo_tolerance = geo_tol + bonus_tolerance
    return {
        "feature_kind": feature_kind,
        "material_modifier": material_modifier,
        "nominal_size": nominal_size,
        "min_size": min_size,
        "max_size": max_size,
        "mmc_size": mmc_size,
        "lmc_size": lmc_size,
        "virtual_condition": vc,
        "actual_size": actual_size,
        "in_size_spec": in_size_spec,
        "bonus_tolerance": bonus_tolerance,
        "total_geo_tolerance": total_geo_tolerance,
    }


def audit_pmi_completeness(
    requirements: Sequence[PmiRequirement],
    stated_fcfs: Mapping[str, FeatureControlFrame],
    decided_none: Mapping[str, str],
    *,
    standard: str = STANDARD_ISO_GBT,
) -> dict[str, Any]:
    """Audit PMI requirements using the three-state model (stated / gap / decided-none)."""
    issues: list[GdtIssue] = []
    gaps: list[str] = []
    invalid_stated: list[str] = []
    stated_count = 0
    decided_none_count = 0

    for req in requirements:
        rid = req.req_id
        if rid in stated_fcfs:
            stated_count += 1
            fcf = stated_fcfs[rid]
            val = validate_fcf(fcf, standard=standard)
            req_valid = val["valid"]
            issues.extend(val["issues"])

            if fcf.characteristic != req.characteristic:
                req_valid = False
                issues.append(
                    GdtIssue(
                        code="CHARACTERISTIC_MISMATCH",
                        severity="ERROR",
                        message=(
                            f"Requirement '{rid}' expects '{req.characteristic}', "
                            f"got '{fcf.characteristic}'"
                        ),
                    )
                )

            present_datums = {d.label.strip().upper() for d in fcf.datums}
            for req_d in req.required_datums:
                norm_d = req_d.strip().upper()
                if norm_d not in present_datums:
                    req_valid = False
                    issues.append(
                        GdtIssue(
                            code="MISSING_REQUIRED_DATUM_REF",
                            severity="ERROR",
                            message=(
                                f"Requirement '{rid}' missing required datum '{norm_d}'"
                            ),
                        )
                    )

            if not req_valid:
                invalid_stated.append(rid)
        elif rid in decided_none:
            rationale = str(decided_none[rid]).strip()
            if not rationale:
                issues.append(
                    GdtIssue(
                        code="DECIDED_NONE_MISSING_RATIONALE",
                        severity="ERROR",
                        message=f"decided_none entry for '{rid}' requires non-empty rationale",
                    )
                )
            else:
                decided_none_count += 1
        else:
            gaps.append(rid)
            issues.append(
                GdtIssue(
                    code="PMI_GAP",
                    severity="ERROR",
                    message=f"PMI requirement '{rid}' ({req.feature_name}) has no FCF or decided-none rationale",
                )
            )

    has_errors = any(i.severity == "ERROR" for i in issues)
    return {
        "passed": not has_errors,
        "stated_count": stated_count,
        "gap_count": len(gaps),
        "decided_none_count": decided_none_count,
        "gaps": gaps,
        "invalid_stated": invalid_stated,
        "issues": issues,
    }


def _looks_like_fcf_text(text: str) -> bool:
    if not text:
        return False
    if "%%v" in text or "%%V" in text:
        return True
    if "|" in text and text.count("|") >= 2:
        return True
    if _GDT_FONT_RE.search(text):
        return True
    return any(sym in text for sym in UNICODE_TO_CHAR)


def _issue_to_dict(issue: GdtIssue) -> dict[str, str]:
    return {"code": issue.code, "severity": issue.severity, "message": issue.message}


def _fcf_to_dict(fcf: FeatureControlFrame) -> dict[str, Any]:
    return {
        "characteristic": fcf.characteristic,
        "tolerance": fcf.tolerance,
        "diameter_zone": fcf.diameter_zone,
        "modifier": fcf.modifier,
        "datums": [asdict(d) for d in fcf.datums],
        "feature_is_fos": fcf.feature_is_fos,
        "feature_envelope_modifier": fcf.feature_envelope_modifier,
        "raw_text": fcf.raw_text,
    }


def audit_dxf_gdt(
    dxf_path: str | Path,
    *,
    standard: str = STANDARD_ISO_GBT,
    requirements: Sequence[PmiRequirement] = (),
    decided_none: Mapping[str, str] = (),  # type: ignore[assignment]
) -> dict[str, Any]:
    """Scan a DXF for GD&T FCFs, validate them, and optionally audit PMI completeness."""
    doc = ezdxf.readfile(str(dxf_path))
    modelspace = doc.modelspace()

    candidates: list[tuple[str, str, str]] = []
    for entity in modelspace:
        dxftype = entity.dxftype()
        layer = getattr(entity.dxf, "layer", "")
        if dxftype == "TOLERANCE":
            raw = getattr(entity.dxf, "content", "")
            if raw:
                for line in re.split(r"\^J|\r?\n", str(raw)):
                    stripped = line.strip()
                    if stripped:
                        candidates.append((dxftype, layer, stripped))
        elif dxftype == "MTEXT":
            raw = entity.text
            if _looks_like_fcf_text(raw):
                candidates.append((dxftype, layer, raw))
        elif dxftype == "TEXT":
            raw = getattr(entity.dxf, "text", "")
            if _looks_like_fcf_text(raw):
                candidates.append((dxftype, layer, str(raw)))

    fcfs_out: list[dict[str, Any]] = []
    parsed_fcfs: list[tuple[FeatureControlFrame, bool]] = []
    issues_out: list[dict[str, str]] = []
    valid_count = 0
    invalid_count = 0

    for dxftype, layer, raw in candidates:
        try:
            fcf = parse_fcf_string(raw)
        except ValueError as exc:
            invalid_count += 1
            issues_out.append(
                {
                    "code": "FCF_PARSE_ERROR",
                    "severity": "ERROR",
                    "message": f"{dxftype} on layer '{layer}': {exc}",
                }
            )
            continue

        result = validate_fcf(fcf, standard=standard)
        serialized_issues = [_issue_to_dict(i) for i in result["issues"]]
        issues_out.extend(serialized_issues)
        if result["valid"]:
            valid_count += 1
        else:
            invalid_count += 1
        parsed_fcfs.append((fcf, bool(result["valid"])))

        fcfs_out.append(
            {
                "entity_type": dxftype,
                "layer": layer,
                "valid": result["valid"],
                "default_size_principle": result["default_size_principle"],
                "drf_dof": result["drf_dof"],
                "fcf": _fcf_to_dict(fcf),
                "issues": serialized_issues,
            }
        )

    pmi_audit: dict[str, Any] | None = None
    if requirements:
        stated_fcfs: dict[str, FeatureControlFrame] = {}
        used_indices: set[int] = set()
        for req in requirements:
            req_datums = {d.strip().upper() for d in req.required_datums}
            best_idx: int | None = None
            for idx, (fcf, is_valid) in enumerate(parsed_fcfs):
                if idx in used_indices:
                    continue
                if fcf.characteristic != req.characteristic:
                    continue
                present_datums = {d.label.strip().upper() for d in fcf.datums}
                if req_datums.issubset(present_datums):
                    if is_valid:
                        best_idx = idx
                        break
                    if best_idx is None:
                        best_idx = idx
            if best_idx is not None:
                stated_fcfs[req.req_id] = parsed_fcfs[best_idx][0]
                used_indices.add(best_idx)

        none_map: Mapping[str, str] = (
            decided_none if isinstance(decided_none, Mapping) else {}
        )
        raw_pmi = audit_pmi_completeness(
            requirements,
            stated_fcfs,
            none_map,
            standard=standard,
        )
        pmi_issues = [_issue_to_dict(i) for i in raw_pmi["issues"]]
        issues_out.extend(pmi_issues)
        pmi_audit = {
            **raw_pmi,
            "issues": pmi_issues,
        }

    has_errors = any(i["severity"] == "ERROR" for i in issues_out)
    return {
        "passed": not has_errors,
        "dxf_path": str(dxf_path),
        "standard": standard,
        "fcf_count": len(fcfs_out),
        "valid_fcf_count": valid_count,
        "invalid_fcf_count": invalid_count,
        "fcfs": fcfs_out,
        "pmi_audit": pmi_audit,
        "issues": issues_out,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for DXF GD&T auditing."""
    parser = argparse.ArgumentParser(description="Audit GD&T FCFs in a DXF file.")
    parser.add_argument("--dxf", required=True, help="Path to DXF file")
    parser.add_argument(
        "--standard",
        default=STANDARD_ISO_GBT,
        choices=sorted(SUPPORTED_STANDARDS),
        help="GD&T standard to validate against",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit JSON report",
    )
    args = parser.parse_args(argv)

    report = audit_dxf_gdt(args.dxf, standard=args.standard)
    if args.as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        status = "PASS" if report["passed"] else "FAIL"
        print(
            f"[{status}] {report['dxf_path']} ({report['standard']}): "
            f"{report['fcf_count']} FCF(s), "
            f"{report['valid_fcf_count']} valid, "
            f"{report['invalid_fcf_count']} invalid"
        )
        for issue in report["issues"]:
            print(f"  {issue['severity']} {issue['code']}: {issue['message']}")

    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
