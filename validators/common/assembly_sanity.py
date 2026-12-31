"""Pre-generation cross-family assembly engineering sanity checker.

Pure-Python (no OCCT / build123d kernel import) structural, geometric,
kinematic, and fastener sanity checks for assembly YAML specifications
before expensive 3D B-Rep generation:

- ``assembly`` (e.g. ``specs/assemblies/dn50_pn16_flange_closure.yaml``):
  instance uniqueness, grounded datum & mate/contact graph connectivity,
  pre-kernel ``coincident_axes`` and ``face_gap`` stack-up verification,
  contact axial gap/collision verification, cross-part ``bolt_circle``
  PCD/count/hole-diameter matching, circular-plate radial ligament and
  bolt-pitch checks, gasket-vs-flange bore protrusion check, and ISO 273
  clearance-hole checks.
- ``shaft_in_pillow_blocks`` (e.g. ``specs/assemblies/shaft_in_pillow_blocks.yaml``):
  multi-finding engineering audit covering shaft segment geometry, journal
  clearance & shoulder axial endplay, pillow-block bearing engagement &
  overhang, pulley bore/clearance/hub engagement, machine-base footprint
  containment, block & bench fastener stack-up, nut/web/edge clearances,
  and ISO 273 clearance-hole consistency.

Guardrails:
- Never silently pass missing or renamed keys via default fallbacks:
  omitted sections or non-applicable checks are recorded explicitly in
  ``checks_skipped`` (or flagged as ``error`` when required).
- Numeric checks reject booleans, NaN, and Inf explicitly.
- Engineering tolerances are parameterized via ``AssemblySanityConfig``.

CLI usage::

    python3 -m validators.common.assembly_sanity <spec.yaml> [--strict] [--json]
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import sys
from typing import Any

from validators.common.iso273 import clearance_diameter_mm
from validators.common.spec_loader import load_spec, part_family

SUPPORTED_FAMILIES: tuple[str, ...] = ("assembly", "shaft_in_pillow_blocks")

_VALID_SEVERITIES = frozenset({"error", "warning", "advisory"})


@dataclass(frozen=True)
class AssemblySanityConfig:
    """Parameterized engineering tolerances and thresholds (all in mm unless noted)."""

    # Geometric comparison tolerances
    linear_tol_mm: float = 1e-3
    angle_tol_deg: float = 1e-3

    # Circular-plate bolt-circle & ligament rules
    min_bolt_edge_ligament_ratio: float = 0.5  # min radial ligament / hole_diameter
    min_bolt_pitch_ratio: float = 1.5  # min chord pitch / hole_diameter
    max_gasket_bore_oversize_mm: float = 3.0  # advisory if gasket bore > flange bore + threshold

    # Shaft-in-pillow-blocks engineering thresholds
    max_plain_journal_clearance_mm: float = 1.0  # warn if (bore - journal) > threshold
    max_shoulder_endplay_mm: float = 2.0  # warn if axial gap between blocks and central land > threshold
    min_bearing_engagement_ratio: float = 0.5  # warn if engaged length / block width < threshold
    min_pulley_engagement_ratio: float = 0.5  # warn if engaged hub length / hub_length < threshold


@dataclass(frozen=True)
class SanityFinding:
    """Single engineering sanity finding."""

    code: str
    severity: str  # "error" | "warning" | "advisory"
    subject: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.severity not in _VALID_SEVERITIES:
            raise ValueError(f"invalid severity {self.severity!r}")


@dataclass(frozen=True)
class SkippedCheck:
    """Explicit record of a check that could not run due to missing/unmodeled fields."""

    code: str
    subject: str
    reason: str


@dataclass
class AssemblySanityReport:
    """Structured outcome of an assembly engineering sanity audit."""

    family: str
    spec_path: str | None
    findings: list[SanityFinding] = field(default_factory=list)
    checks_run: list[str] = field(default_factory=list)
    checks_skipped: list[SkippedCheck] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    @property
    def errors(self) -> list[SanityFinding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[SanityFinding]:
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def advisories(self) -> list[SanityFinding]:
        return [f for f in self.findings if f.severity == "advisory"]

    @property
    def passed(self) -> bool:
        return len(self.errors) == 0

    def passed_strict(self) -> bool:
        return len(self.errors) == 0 and len(self.warnings) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "spec_path": self.spec_path,
            "passed": self.passed,
            "passed_strict": self.passed_strict(),
            "counts": {
                "error": len(self.errors),
                "warning": len(self.warnings),
                "advisory": len(self.advisories),
                "checks_run": len(self.checks_run),
                "checks_skipped": len(self.checks_skipped),
            },
            "summary": self.summary,
            "checks_run": list(self.checks_run),
            "checks_skipped": [asdict(item) for item in self.checks_skipped],
            "findings": [asdict(item) for item in self.findings],
        }


# ---------------------------------------------------------------------------
# Strict numeric & schema helpers (never silently coerce bool / NaN / Inf)
# ---------------------------------------------------------------------------


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _read_number(
    mapping: dict[str, Any],
    key: str,
    subject: str,
    findings: list[SanityFinding],
    *,
    positive: bool = False,
    non_negative: bool = False,
    required: bool = True,
) -> float | None:
    if key not in mapping:
        if required:
            findings.append(
                SanityFinding(
                    code="SCHEMA_MISSING_FIELD",
                    severity="error",
                    subject=f"{subject}.{key}",
                    message=f"Required numeric field '{subject}.{key}' is missing.",
                )
            )
        return None
    raw = mapping[key]
    if not _is_finite_number(raw):
        findings.append(
            SanityFinding(
                code="SCHEMA_INVALID_NUMBER",
                severity="error",
                subject=f"{subject}.{key}",
                message=f"Field '{subject}.{key}' must be a finite number (not bool/NaN/Inf), got {raw!r}.",
            )
        )
        return None
    val = float(raw)
    if positive and val <= 0.0:
        findings.append(
            SanityFinding(
                code="DIMENSION_NON_POSITIVE",
                severity="error",
                subject=f"{subject}.{key}",
                message=f"Field '{subject}.{key}' must be strictly positive, got {val}.",
                details={"value": val},
            )
        )
        return None
    if non_negative and val < 0.0:
        findings.append(
            SanityFinding(
                code="DIMENSION_NEGATIVE",
                severity="error",
                subject=f"{subject}.{key}",
                message=f"Field '{subject}.{key}' must be non-negative, got {val}.",
                details={"value": val},
            )
        )
        return None
    return val


def _read_positive_int(
    mapping: dict[str, Any],
    key: str,
    subject: str,
    findings: list[SanityFinding],
) -> int | None:
    if key not in mapping:
        findings.append(
            SanityFinding(
                code="SCHEMA_MISSING_FIELD",
                severity="error",
                subject=f"{subject}.{key}",
                message=f"Required integer field '{subject}.{key}' is missing.",
            )
        )
        return None
    raw = mapping[key]
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        findings.append(
            SanityFinding(
                code="SCHEMA_INVALID_INT",
                severity="error",
                subject=f"{subject}.{key}",
                message=f"Field '{subject}.{key}' must be a positive integer, got {raw!r}.",
            )
        )
        return None
    return raw


def _read_vec3(
    raw: Any,
    subject: str,
    findings: list[SanityFinding],
) -> tuple[float, float, float] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        findings.append(
            SanityFinding(
                code="SCHEMA_INVALID_VECTOR",
                severity="error",
                subject=subject,
                message=f"Field '{subject}' must be a 3-element [x, y, z] list, got {raw!r}.",
            )
        )
        return None
    coords: list[float] = []
    for axis, val in zip(("x", "y", "z"), raw):
        if not _is_finite_number(val):
            findings.append(
                SanityFinding(
                    code="SCHEMA_INVALID_NUMBER",
                    severity="error",
                    subject=f"{subject}.{axis}",
                    message=f"Vector component '{subject}.{axis}' must be a finite number, got {val!r}.",
                )
            )
            return None
        coords.append(float(val))
    return (coords[0], coords[1], coords[2])


def _check_iso273_clearance(
    raw_clearance: Any,
    hole_diameter: float | None,
    subject: str,
    findings: list[SanityFinding],
    skipped: list[SkippedCheck],
    tol: float,
) -> None:
    if raw_clearance is None:
        skipped.append(
            SkippedCheck(
                code="ISO273_CLEARANCE",
                subject=subject,
                reason="No 'hole_clearance' metadata declared on hole.",
            )
        )
        return
    if not isinstance(raw_clearance, dict):
        findings.append(
            SanityFinding(
                code="ISO273_INVALID_SCHEMA",
                severity="error",
                subject=f"{subject}.hole_clearance",
                message=f"'{subject}.hole_clearance' must be a mapping with 'nominal' and 'series'.",
            )
        )
        return
    nominal = raw_clearance.get("nominal")
    series = raw_clearance.get("series")
    try:
        expected = clearance_diameter_mm(nominal, series)
    except ValueError as exc:
        findings.append(
            SanityFinding(
                code="ISO273_UNKNOWN_SPEC",
                severity="error",
                subject=f"{subject}.hole_clearance",
                message=str(exc),
            )
        )
        return
    if hole_diameter is None:
        skipped.append(
            SkippedCheck(
                code="ISO273_CLEARANCE",
                subject=subject,
                reason="Hole diameter missing or invalid; cannot compare to ISO 273 table.",
            )
        )
        return
    if abs(hole_diameter - expected) > tol:
        findings.append(
            SanityFinding(
                code="ISO273_DIAMETER_MISMATCH",
                severity="error",
                subject=subject,
                message=(
                    f"Hole diameter {hole_diameter:.3f} mm does not match ISO 273 "
                    f"{nominal} ({series}) clearance {expected:.3f} mm."
                ),
                details={
                    "actual_mm": hole_diameter,
                    "expected_mm": expected,
                    "nominal": nominal,
                    "series": series,
                },
            )
        )


def _disk_inside(
    x_pos: float, y_pos: float, radius: float, rect: tuple[float, float, float, float], tol: float
) -> bool:
    xmin, ymin, xmax, ymax = rect
    return (
        xmin + radius - tol <= x_pos <= xmax - radius + tol
        and ymin + radius - tol <= y_pos <= ymax - radius + tol
    )


def _disk_outside(
    x_pos: float, y_pos: float, radius: float, rect: tuple[float, float, float, float], tol: float
) -> bool:
    xmin, ymin, xmax, ymax = rect
    nearest_x = min(max(x_pos, xmin), xmax)
    nearest_y = min(max(y_pos, ymin), ymax)
    return math.hypot(x_pos - nearest_x, y_pos - nearest_y) >= radius - tol


# ---------------------------------------------------------------------------
# Family 1: `assembly` (e.g. dn50_pn16_flange_closure.yaml)
# ---------------------------------------------------------------------------


def _audit_assembly_family(
    spec: dict[str, Any],
    report: AssemblySanityReport,
    config: AssemblySanityConfig,
) -> None:
    findings = report.findings
    skipped = report.checks_skipped

    block = spec.get("assembly")
    if not isinstance(block, dict):
        findings.append(
            SanityFinding(
                code="SCHEMA_MISSING_BLOCK",
                severity="error",
                subject="assembly",
                message="Top-level 'assembly' mapping is missing or not a mapping.",
            )
        )
        return

    report.checks_run.append("assembly.parts_schema")
    raw_parts = block.get("parts")
    if not isinstance(raw_parts, list) or not raw_parts:
        findings.append(
            SanityFinding(
                code="ASSEMBLY_EMPTY_PARTS",
                severity="error",
                subject="assembly.parts",
                message="'assembly.parts' must be a non-empty list of part instances.",
            )
        )
        return

    # Parse parts & detect duplicate names
    parts_by_name: dict[str, dict[str, Any]] = {}
    parsed_plates: dict[str, dict[str, Any]] = {}
    for idx, raw_part in enumerate(raw_parts):
        label = f"assembly.parts[{idx}]"
        if not isinstance(raw_part, dict):
            findings.append(
                SanityFinding(
                    code="SCHEMA_INVALID_PART",
                    severity="error",
                    subject=label,
                    message=f"Part entry at index {idx} must be a mapping.",
                )
            )
            continue
        name = raw_part.get("name")
        if not isinstance(name, str) or not name.strip():
            findings.append(
                SanityFinding(
                    code="SCHEMA_MISSING_FIELD",
                    severity="error",
                    subject=f"{label}.name",
                    message=f"Part entry at index {idx} must define a non-empty string 'name'.",
                )
            )
            continue
        if name in parts_by_name:
            findings.append(
                SanityFinding(
                    code="ASSEMBLY_DUPLICATE_PART",
                    severity="error",
                    subject=f"assembly.parts.{name}",
                    message=f"Duplicate part instance name '{name}'.",
                )
            )
            continue

        family = raw_part.get("family")
        pose_raw = raw_part.get("pose")
        origin_raw = raw_part.get("origin")
        translate: tuple[float, float, float] | None = None
        rotate_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)
        if pose_raw is not None and origin_raw is not None:
            findings.append(
                SanityFinding(
                    code="ASSEMBLY_AMBIGUOUS_POSE",
                    severity="error",
                    subject=f"assembly.parts.{name}",
                    message=f"Part '{name}' defines both 'pose' and 'origin'; use 'pose' only.",
                )
            )
        elif isinstance(pose_raw, dict):
            if "translate" not in pose_raw:
                findings.append(
                    SanityFinding(
                        code="SCHEMA_MISSING_FIELD",
                        severity="error",
                        subject=f"assembly.parts.{name}.pose.translate",
                        message=f"Part '{name}' pose is missing explicit 'translate'.",
                    )
                )
            else:
                translate = _read_vec3(
                    pose_raw["translate"], f"assembly.parts.{name}.pose.translate", findings
                )
            if "rotate_deg" in pose_raw:
                rot = _read_vec3(
                    pose_raw["rotate_deg"], f"assembly.parts.{name}.pose.rotate_deg", findings
                )
                if rot is not None:
                    rotate_deg = rot
        elif origin_raw is not None:
            translate = _read_vec3(origin_raw, f"assembly.parts.{name}.origin", findings)
        else:
            findings.append(
                SanityFinding(
                    code="SCHEMA_MISSING_FIELD",
                    severity="error",
                    subject=f"assembly.parts.{name}.pose",
                    message=f"Part '{name}' is missing 'pose'.",
                )
            )

        entry = {
            "name": name,
            "family": family,
            "translate": translate,
            "rotate_deg": rotate_deg,
            "raw": raw_part,
        }
        parts_by_name[name] = entry

        if family == "circular_plate":
            cp = raw_part.get("circular_plate")
            if not isinstance(cp, dict):
                findings.append(
                    SanityFinding(
                        code="SCHEMA_MISSING_BLOCK",
                        severity="error",
                        subject=f"assembly.parts.{name}.circular_plate",
                        message=f"Part '{name}' has family 'circular_plate' but missing 'circular_plate' mapping.",
                    )
                )
            else:
                plate = _parse_circular_plate_sanity(name, cp, findings, skipped, config)
                if plate is not None:
                    plate["translate"] = translate
                    plate["rotate_deg"] = rotate_deg
                    parsed_plates[name] = plate

    # Grounded check
    report.checks_run.append("assembly.grounded_datum")
    grounded = block.get("grounded")
    if not isinstance(grounded, str) or not grounded.strip():
        findings.append(
            SanityFinding(
                code="ASSEMBLY_MISSING_GROUNDED",
                severity="error",
                subject="assembly.grounded",
                message="'assembly.grounded' must name one datum part instance.",
            )
        )
    elif grounded not in parts_by_name:
        findings.append(
            SanityFinding(
                code="ASSEMBLY_INVALID_GROUNDED",
                severity="error",
                subject="assembly.grounded",
                message=f"Grounded part '{grounded}' is not declared in 'assembly.parts'.",
            )
        )

    # Mates validation & kinematic pre-check
    graph: dict[str, set[str]] = {name: set() for name in parts_by_name}
    raw_mates = block.get("mates")
    if raw_mates is None:
        skipped.append(
            SkippedCheck(
                code="ASSEMBLY_MATES",
                subject="assembly.mates",
                reason="No 'mates' section declared in assembly spec.",
            )
        )
    elif not isinstance(raw_mates, list):
        findings.append(
            SanityFinding(
                code="SCHEMA_INVALID_MATES",
                severity="error",
                subject="assembly.mates",
                message="'assembly.mates' must be a list when present.",
            )
        )
    else:
        report.checks_run.append("assembly.mates_kinematics")
        for idx, mate in enumerate(raw_mates):
            _check_mate(idx, mate, parts_by_name, parsed_plates, graph, findings, skipped, config)

    # Contacts validation & axial gap/collision check
    raw_contacts = block.get("contacts")
    contact_pairs: list[tuple[str, str]] = []
    if raw_contacts is None:
        skipped.append(
            SkippedCheck(
                code="ASSEMBLY_CONTACTS",
                subject="assembly.contacts",
                reason="No 'contacts' section declared in assembly spec.",
            )
        )
    elif not isinstance(raw_contacts, list):
        findings.append(
            SanityFinding(
                code="SCHEMA_INVALID_CONTACTS",
                severity="error",
                subject="assembly.contacts",
                message="'assembly.contacts' must be a list of [part_a, part_b] pairs.",
            )
        )
    else:
        report.checks_run.append("assembly.contacts_stackup")
        for idx, pair in enumerate(raw_contacts):
            if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(p, str) for p in pair):
                findings.append(
                    SanityFinding(
                        code="CONTACT_INVALID_PAIR",
                        severity="error",
                        subject=f"assembly.contacts[{idx}]",
                        message=f"Contact entry {idx} must be a 2-element list of part names, got {pair!r}.",
                    )
                )
                continue
            a_name, b_name = pair[0], pair[1]
            if a_name == b_name:
                findings.append(
                    SanityFinding(
                        code="CONTACT_SELF_REFERENCE",
                        severity="error",
                        subject=f"assembly.contacts[{idx}]",
                        message=f"Part '{a_name}' cannot be in contact with itself.",
                    )
                )
                continue
            missing = [n for n in (a_name, b_name) if n not in parts_by_name]
            if missing:
                findings.append(
                    SanityFinding(
                        code="CONTACT_UNKNOWN_PART",
                        severity="error",
                        subject=f"assembly.contacts[{idx}]",
                        message=f"Contact references unknown part(s): {missing}.",
                    )
                )
                continue
            graph[a_name].add(b_name)
            graph[b_name].add(a_name)
            contact_pairs.append((a_name, b_name))
            _check_contact_circular_plates(a_name, b_name, parsed_plates, findings, skipped, config)

    # Connectivity check from grounded datum
    if isinstance(grounded, str) and grounded in parts_by_name and len(parts_by_name) > 1:
        report.checks_run.append("assembly.connectivity")
        visited: set[str] = set()
        queue: deque[str] = deque([grounded])
        while queue:
            curr = queue.popleft()
            if curr in visited:
                continue
            visited.add(curr)
            for nxt in graph.get(curr, ()):
                if nxt not in visited:
                    queue.append(nxt)
        unconnected = sorted(set(parts_by_name) - visited)
        if unconnected:
            findings.append(
                SanityFinding(
                    code="ASSEMBLY_UNCONSTRAINED_PARTS",
                    severity="warning",
                    subject="assembly.parts",
                    message=(
                        f"Part(s) {unconnected} have no mate or contact path to grounded datum '{grounded}'."
                    ),
                    details={"grounded": grounded, "unconnected": unconnected},
                )
            )

    # Cross-part circular-plate bolt-circle & gasket bore consistency
    if contact_pairs and parsed_plates:
        report.checks_run.append("assembly.bolt_circle_match")
        report.checks_run.append("assembly.gasket_bore_compatibility")
        for a_name, b_name in contact_pairs:
            if a_name in parsed_plates and b_name in parsed_plates:
                _check_mating_bolt_circles(
                    a_name, b_name, parsed_plates[a_name], parsed_plates[b_name], findings, skipped, config
                )
                _check_gasket_bore_compatibility(
                    a_name, b_name, parsed_plates[a_name], parsed_plates[b_name], findings, config
                )

    report.summary = {
        "part_count": len(parts_by_name),
        "grounded": grounded if isinstance(grounded, str) else None,
        "circular_plate_count": len(parsed_plates),
        "contact_pair_count": len(contact_pairs),
    }


def _parse_circular_plate_sanity(
    name: str,
    cp: dict[str, Any],
    findings: list[SanityFinding],
    skipped: list[SkippedCheck],
    config: AssemblySanityConfig,
) -> dict[str, Any] | None:
    subject = f"assembly.parts.{name}.circular_plate"
    od = _read_number(cp, "outside_diameter", subject, findings, positive=True)
    thickness = _read_number(cp, "thickness", subject, findings, positive=True)
    bore = _read_number(cp, "bore", subject, findings, positive=True, required=False)

    if od is not None and bore is not None and bore >= od:
        findings.append(
            SanityFinding(
                code="PLATE_BORE_EXCEEDS_OD",
                severity="error",
                subject=subject,
                message=f"Plate '{name}' bore ({bore:.3f} mm) must be smaller than outside_diameter ({od:.3f} mm).",
                details={"bore_mm": bore, "outside_diameter_mm": od},
            )
        )

    bc_parsed: dict[str, Any] | None = None
    if "bolt_circle" in cp:
        bc = cp["bolt_circle"]
        if not isinstance(bc, dict):
            findings.append(
                SanityFinding(
                    code="SCHEMA_INVALID_BOLT_CIRCLE",
                    severity="error",
                    subject=f"{subject}.bolt_circle",
                    message=f"'{subject}.bolt_circle' must be a mapping.",
                )
            )
        else:
            bc_sub = f"{subject}.bolt_circle"
            pcd = _read_number(bc, "diameter", bc_sub, findings, positive=True)
            hole_d = _read_number(bc, "hole_diameter", bc_sub, findings, positive=True)
            count = _read_positive_int(bc, "count", bc_sub, findings)
            if "hole_clearance" in bc:
                _check_iso273_clearance(
                    bc["hole_clearance"], hole_d, bc_sub, findings, skipped, config.linear_tol_mm
                )
            if pcd is not None and hole_d is not None and count is not None:
                bc_parsed = {"diameter": pcd, "hole_diameter": hole_d, "count": count}
                # Outer rim ligament
                if od is not None:
                    outer_ligament = (od - pcd) / 2.0 - hole_d / 2.0
                    min_lig = config.min_bolt_edge_ligament_ratio * hole_d
                    if outer_ligament <= 0.0:
                        findings.append(
                            SanityFinding(
                                code="BOLT_HOLE_BREAKS_OUTER_RIM",
                                severity="error",
                                subject=bc_sub,
                                message=(
                                    f"Bolt holes on '{name}' break through the outer rim "
                                    f"(ligament = {outer_ligament:.3f} mm)."
                                ),
                                details={"outer_ligament_mm": outer_ligament},
                            )
                        )
                    elif outer_ligament < min_lig:
                        findings.append(
                            SanityFinding(
                                code="BOLT_HOLE_THIN_OUTER_RIM",
                                severity="warning",
                                subject=bc_sub,
                                message=(
                                    f"Bolt hole outer ligament on '{name}' is {outer_ligament:.3f} mm "
                                    f"(< {min_lig:.3f} mm = {config.min_bolt_edge_ligament_ratio} * hole_d)."
                                ),
                                details={"outer_ligament_mm": outer_ligament, "min_recommended_mm": min_lig},
                            )
                        )
                # Inner bore-to-bolt-hole ligament
                if bore is not None:
                    inner_ligament = (pcd - bore) / 2.0 - hole_d / 2.0
                    min_lig = config.min_bolt_edge_ligament_ratio * hole_d
                    if inner_ligament <= 0.0:
                        findings.append(
                            SanityFinding(
                                code="BOLT_HOLE_BREAKS_BORE",
                                severity="error",
                                subject=bc_sub,
                                message=(
                                    f"Bolt holes on '{name}' intersect the central bore "
                                    f"(ligament = {inner_ligament:.3f} mm)."
                                ),
                                details={"inner_ligament_mm": inner_ligament},
                            )
                        )
                    elif inner_ligament < min_lig:
                        findings.append(
                            SanityFinding(
                                code="BOLT_HOLE_THIN_BORE_LIGAMENT",
                                severity="warning",
                                subject=bc_sub,
                                message=(
                                    f"Bolt hole inner ligament on '{name}' is {inner_ligament:.3f} mm "
                                    f"(< {min_lig:.3f} mm)."
                                ),
                                details={"inner_ligament_mm": inner_ligament, "min_recommended_mm": min_lig},
                            )
                        )
                # Adjacent bolt-hole chord pitch
                if count >= 2:
                    chord_pitch = pcd * math.sin(math.pi / count)
                    if chord_pitch <= hole_d + config.linear_tol_mm:
                        findings.append(
                            SanityFinding(
                                code="BOLT_HOLES_OVERLAP",
                                severity="error",
                                subject=bc_sub,
                                message=(
                                    f"Adjacent bolt holes on '{name}' overlap "
                                    f"(chord pitch {chord_pitch:.3f} mm <= hole diameter {hole_d:.3f} mm)."
                                ),
                                details={"chord_pitch_mm": chord_pitch, "hole_diameter_mm": hole_d},
                            )
                        )
                    elif chord_pitch < config.min_bolt_pitch_ratio * hole_d:
                        findings.append(
                            SanityFinding(
                                code="BOLT_HOLE_TIGHT_PITCH",
                                severity="warning",
                                subject=bc_sub,
                                message=(
                                    f"Tight bolt spacing on '{name}': chord pitch {chord_pitch:.3f} mm "
                                    f"< {config.min_bolt_pitch_ratio} * hole diameter."
                                ),
                                details={"chord_pitch_mm": chord_pitch, "hole_diameter_mm": hole_d},
                            )
                        )

    if od is None or thickness is None:
        return None
    return {
        "name": name,
        "outside_diameter": od,
        "thickness": thickness,
        "bore": bore,
        "bolt_circle": bc_parsed,
    }


def _split_mate_ref(ref: Any) -> tuple[str, str] | None:
    if not isinstance(ref, str) or "." not in ref:
        return None
    part_name, frame = ref.split(".", 1)
    if not part_name or not frame:
        return None
    return part_name, frame


def _is_unrotated(rot: tuple[float, float, float], tol: float) -> bool:
    return all(abs(a) <= tol for a in rot)


def _check_mate(
    idx: int,
    mate: Any,
    parts_by_name: dict[str, dict[str, Any]],
    parsed_plates: dict[str, dict[str, Any]],
    graph: dict[str, set[str]],
    findings: list[SanityFinding],
    skipped: list[SkippedCheck],
    config: AssemblySanityConfig,
) -> None:
    subject = f"assembly.mates[{idx}]"
    if not isinstance(mate, dict):
        findings.append(
            SanityFinding(
                code="MATE_INVALID_SCHEMA",
                severity="error",
                subject=subject,
                message=f"Mate entry {idx} must be a mapping.",
            )
        )
        return

    kind = mate.get("kind")
    ref_a = _split_mate_ref(mate.get("a"))
    ref_b = _split_mate_ref(mate.get("b"))
    if ref_a is None or ref_b is None:
        findings.append(
            SanityFinding(
                code="MATE_INVALID_REF",
                severity="error",
                subject=subject,
                message=f"Mate {idx} must define 'a' and 'b' as '<part>.<frame>', got a={mate.get('a')!r}, b={mate.get('b')!r}.",
            )
        )
        return

    part_a, frame_a = ref_a
    part_b, frame_b = ref_b
    if part_a == part_b:
        findings.append(
            SanityFinding(
                code="MATE_SELF_REFERENCE",
                severity="error",
                subject=subject,
                message=f"Mate {idx} references the same part '{part_a}' on both sides.",
            )
        )
        return

    missing = [p for p in (part_a, part_b) if p not in parts_by_name]
    if missing:
        findings.append(
            SanityFinding(
                code="MATE_UNKNOWN_PART",
                severity="error",
                subject=subject,
                message=f"Mate {idx} references unknown part(s): {missing}.",
            )
        )
        return

    graph[part_a].add(part_b)
    graph[part_b].add(part_a)

    entry_a = parts_by_name[part_a]
    entry_b = parts_by_name[part_b]
    tr_a, tr_b = entry_a["translate"], entry_b["translate"]
    rot_a, rot_b = entry_a["rotate_deg"], entry_b["rotate_deg"]

    if kind == "coincident_axes":
        if tr_a is None or tr_b is None:
            skipped.append(
                SkippedCheck(
                    code="MATE_COINCIDENT_AXES",
                    subject=subject,
                    reason="Missing valid pose translation on one or both mated parts.",
                )
            )
            return
        if not (_is_unrotated(rot_a, config.angle_tol_deg) and _is_unrotated(rot_b, config.angle_tol_deg)):
            skipped.append(
                SkippedCheck(
                    code="MATE_COINCIDENT_AXES",
                    subject=subject,
                    reason="Non-zero 3D rotation present; pre-kernel axis alignment check supports unrotated Z-axis parts only.",
                )
            )
            return
        radial_offset = math.hypot(tr_a[0] - tr_b[0], tr_a[1] - tr_b[1])
        if radial_offset > config.linear_tol_mm:
            findings.append(
                SanityFinding(
                    code="MATE_AXES_MISALIGNED",
                    severity="error",
                    subject=subject,
                    message=(
                        f"Coincident axes mate between '{part_a}' and '{part_b}' is misaligned "
                        f"in XY by {radial_offset:.4f} mm."
                    ),
                    details={"radial_offset_mm": radial_offset, "a_xy": tr_a[:2], "b_xy": tr_b[:2]},
                )
            )
    elif kind == "face_gap":
        expected_gap = _read_number(mate, "gap", subject, findings, non_negative=True)
        if expected_gap is None:
            return
        if part_a not in parsed_plates or part_b not in parsed_plates:
            skipped.append(
                SkippedCheck(
                    code="MATE_FACE_GAP",
                    subject=subject,
                    reason="Pre-kernel face_gap stack-up currently evaluates circular_plate pairs only.",
                )
            )
            return
        plate_a = parsed_plates[part_a]
        plate_b = parsed_plates[part_b]
        if plate_a["translate"] is None or plate_b["translate"] is None:
            skipped.append(
                SkippedCheck(
                    code="MATE_FACE_GAP",
                    subject=subject,
                    reason="Missing pose translation on circular_plate pair.",
                )
            )
            return
        if not (_is_unrotated(rot_a, config.angle_tol_deg) and _is_unrotated(rot_b, config.angle_tol_deg)):
            skipped.append(
                SkippedCheck(
                    code="MATE_FACE_GAP",
                    subject=subject,
                    reason="Non-zero rotation on circular_plate pair; skipping axial Z face_gap check.",
                )
            )
            return
        z_a = _plate_face_z(plate_a, frame_a)
        z_b = _plate_face_z(plate_b, frame_b)
        if z_a is None or z_b is None:
            findings.append(
                SanityFinding(
                    code="MATE_INVALID_FACE_FRAME",
                    severity="error",
                    subject=subject,
                    message=f"face_gap mate expects 'positive_face' or 'negative_face', got {frame_a!r} and {frame_b!r}.",
                )
            )
            return
        # Signed gap along +Z when a.positive_face mates b.negative_face (or symmetric)
        if frame_a == "positive_face" and frame_b == "negative_face":
            actual_gap = z_b - z_a
        elif frame_a == "negative_face" and frame_b == "positive_face":
            actual_gap = z_a - z_b
        else:
            actual_gap = abs(z_b - z_a)
        if actual_gap < -config.linear_tol_mm:
            findings.append(
                SanityFinding(
                    code="MATE_FACE_INTERFERENCE",
                    severity="error",
                    subject=subject,
                    message=(
                        f"Axial interference of {-actual_gap:.4f} mm between "
                        f"'{part_a}.{frame_a}' (Z={z_a:.3f}) and '{part_b}.{frame_b}' (Z={z_b:.3f})."
                    ),
                    details={"actual_gap_mm": actual_gap, "expected_gap_mm": expected_gap},
                )
            )
        elif abs(actual_gap - expected_gap) > config.linear_tol_mm:
            findings.append(
                SanityFinding(
                    code="MATE_FACE_GAP_MISMATCH",
                    severity="error",
                    subject=subject,
                    message=(
                        f"Face gap between '{part_a}.{frame_a}' and '{part_b}.{frame_b}' is "
                        f"{actual_gap:.4f} mm, expected {expected_gap:.4f} mm."
                    ),
                    details={"actual_gap_mm": actual_gap, "expected_gap_mm": expected_gap},
                )
            )
    else:
        skipped.append(
            SkippedCheck(
                code="MATE_UNSUPPORTED_KIND",
                subject=subject,
                reason=f"Mate kind {kind!r} has no pre-kernel analytic evaluator.",
            )
        )


def _plate_face_z(plate: dict[str, Any], frame: str) -> float | None:
    tz = plate["translate"][2]
    half_t = plate["thickness"] / 2.0
    if frame == "positive_face":
        return tz + half_t
    if frame == "negative_face":
        return tz - half_t
    return None


def _check_contact_circular_plates(
    a_name: str,
    b_name: str,
    parsed_plates: dict[str, dict[str, Any]],
    findings: list[SanityFinding],
    skipped: list[SkippedCheck],
    config: AssemblySanityConfig,
) -> None:
    if a_name not in parsed_plates or b_name not in parsed_plates:
        return
    pa = parsed_plates[a_name]
    pb = parsed_plates[b_name]
    if pa["translate"] is None or pb["translate"] is None:
        return
    if not (_is_unrotated(pa["rotate_deg"], config.angle_tol_deg) and _is_unrotated(pb["rotate_deg"], config.angle_tol_deg)):
        skipped.append(
            SkippedCheck(
                code="CONTACT_AXIAL_STACKUP",
                subject=f"assembly.contacts.{a_name}__{b_name}",
                reason="Non-zero rotation on contact pair; skipping axial contact check.",
            )
        )
        return
    a_min = pa["translate"][2] - pa["thickness"] / 2.0
    a_max = pa["translate"][2] + pa["thickness"] / 2.0
    b_min = pb["translate"][2] - pb["thickness"] / 2.0
    b_max = pb["translate"][2] + pb["thickness"] / 2.0
    # Signed separation between intervals [a_min, a_max] and [b_min, b_max]
    sep = max(b_min - a_max, a_min - b_max)
    if sep < -config.linear_tol_mm:
        findings.append(
            SanityFinding(
                code="CONTACT_AXIAL_COLLISION",
                severity="error",
                subject=f"assembly.contacts.{a_name}__{b_name}",
                message=(
                    f"Contact pair ('{a_name}', '{b_name}') overlaps axially by {-sep:.4f} mm "
                    f"([{a_min:.3f}, {a_max:.3f}] vs [{b_min:.3f}, {b_max:.3f}])."
                ),
                details={"overlap_mm": -sep},
            )
        )
    elif sep > config.linear_tol_mm:
        findings.append(
            SanityFinding(
                code="CONTACT_AXIAL_GAP",
                severity="error",
                subject=f"assembly.contacts.{a_name}__{b_name}",
                message=(
                    f"Contact pair ('{a_name}', '{b_name}') is separated by an axial gap of {sep:.4f} mm "
                    f"and does not touch."
                ),
                details={"gap_mm": sep},
            )
        )


def _check_mating_bolt_circles(
    a_name: str,
    b_name: str,
    pa: dict[str, Any],
    pb: dict[str, Any],
    findings: list[SanityFinding],
    skipped: list[SkippedCheck],
    config: AssemblySanityConfig,
) -> None:
    bc_a = pa.get("bolt_circle")
    bc_b = pb.get("bolt_circle")
    subject = f"assembly.bolt_circle.{a_name}__{b_name}"
    if bc_a is None or bc_b is None:
        skipped.append(
            SkippedCheck(
                code="BOLT_CIRCLE_MATCH",
                subject=subject,
                reason="One or both contacting circular plates omit 'bolt_circle'.",
            )
        )
        return
    if abs(bc_a["diameter"] - bc_b["diameter"]) > config.linear_tol_mm:
        findings.append(
            SanityFinding(
                code="BOLT_CIRCLE_PCD_MISMATCH",
                severity="error",
                subject=subject,
                message=(
                    f"Mating plates '{a_name}' (PCD {bc_a['diameter']:.3f} mm) and "
                    f"'{b_name}' (PCD {bc_b['diameter']:.3f} mm) have mismatched bolt-circle diameters."
                ),
                details={"a_pcd_mm": bc_a["diameter"], "b_pcd_mm": bc_b["diameter"]},
            )
        )
    if bc_a["count"] != bc_b["count"]:
        findings.append(
            SanityFinding(
                code="BOLT_CIRCLE_COUNT_MISMATCH",
                severity="error",
                subject=subject,
                message=(
                    f"Mating plates '{a_name}' ({bc_a['count']} bolts) and "
                    f"'{b_name}' ({bc_b['count']} bolts) have different bolt counts."
                ),
                details={"a_count": bc_a["count"], "b_count": bc_b["count"]},
            )
        )
    if abs(bc_a["hole_diameter"] - bc_b["hole_diameter"]) > config.linear_tol_mm:
        findings.append(
            SanityFinding(
                code="BOLT_CIRCLE_HOLE_DIAMETER_DIFF",
                severity="warning",
                subject=subject,
                message=(
                    f"Mating plates '{a_name}' (hole {bc_a['hole_diameter']:.3f} mm) and "
                    f"'{b_name}' (hole {bc_b['hole_diameter']:.3f} mm) have differing bolt-hole diameters."
                ),
                details={"a_hole_mm": bc_a["hole_diameter"], "b_hole_mm": bc_b["hole_diameter"]},
            )
        )


def _check_gasket_bore_compatibility(
    a_name: str,
    b_name: str,
    pa: dict[str, Any],
    pb: dict[str, Any],
    findings: list[SanityFinding],
    config: AssemblySanityConfig,
) -> None:
    a_is_gasket = "gasket" in a_name.lower()
    b_is_gasket = "gasket" in b_name.lower()
    if a_is_gasket == b_is_gasket:
        return
    gasket, flange = (pa, pb) if a_is_gasket else (pb, pa)
    g_bore = gasket.get("bore")
    f_bore = flange.get("bore")
    if g_bore is None or f_bore is None:
        return
    diff = g_bore - f_bore
    if diff < -config.linear_tol_mm:
        findings.append(
            SanityFinding(
                code="GASKET_BORE_PROTRUSION",
                severity="advisory",
                subject=f"assembly.gasket.{gasket['name']}__{flange['name']}",
                message=(
                    f"Gasket '{gasket['name']}' bore ({g_bore:.3f} mm) is {-diff:.3f} mm smaller than "
                    f"mating flange '{flange['name']}' bore ({f_bore:.3f} mm); check whether gasket "
                    f"protrudes into flow passage."
                ),
                details={"gasket_bore_mm": g_bore, "flange_bore_mm": f_bore, "protrusion_mm": -diff},
            )
        )
    elif diff > config.max_gasket_bore_oversize_mm:
        findings.append(
            SanityFinding(
                code="GASKET_BORE_OVERSIZE",
                severity="advisory",
                subject=f"assembly.gasket.{gasket['name']}__{flange['name']}",
                message=(
                    f"Gasket '{gasket['name']}' bore ({g_bore:.3f} mm) exceeds mating flange "
                    f"'{flange['name']}' bore ({f_bore:.3f} mm) by {diff:.3f} mm."
                ),
                details={"gasket_bore_mm": g_bore, "flange_bore_mm": f_bore, "oversize_mm": diff},
            )
        )


# ---------------------------------------------------------------------------
# Family 2: `shaft_in_pillow_blocks`
# ---------------------------------------------------------------------------


def _audit_shaft_in_pillow_blocks_family(
    spec: dict[str, Any],
    report: AssemblySanityReport,
    config: AssemblySanityConfig,
) -> None:
    findings = report.findings
    skipped = report.checks_skipped
    tol = config.linear_tol_mm

    block = spec.get("shaft_in_pillow_blocks")
    if not isinstance(block, dict):
        findings.append(
            SanityFinding(
                code="SCHEMA_MISSING_BLOCK",
                severity="error",
                subject="shaft_in_pillow_blocks",
                message="Top-level 'shaft_in_pillow_blocks' mapping is missing or not a mapping.",
            )
        )
        return

    # 1. Shaft
    report.checks_run.append("shaft_in_pillow_blocks.shaft")
    shaft_raw = block.get("shaft")
    segments: list[dict[str, float]] | None = None
    chamfer: float | None = None
    if not isinstance(shaft_raw, dict):
        findings.append(
            SanityFinding(
                code="SCHEMA_MISSING_BLOCK",
                severity="error",
                subject="shaft_in_pillow_blocks.shaft",
                message="'shaft' mapping is required.",
            )
        )
    else:
        chamfer = _read_number(shaft_raw, "end_chamfer", "shaft", findings, positive=True)
        raw_segs = shaft_raw.get("segments")
        if not isinstance(raw_segs, list) or len(raw_segs) != 3:
            findings.append(
                SanityFinding(
                    code="SHAFT_SEGMENT_COUNT",
                    severity="error",
                    subject="shaft.segments",
                    message="Shaft must define exactly 3 segments (long journal, central land, short journal).",
                )
            )
        else:
            parsed_segs: list[dict[str, float]] = []
            valid_segs = True
            for i, seg in enumerate(raw_segs):
                if not isinstance(seg, dict):
                    findings.append(
                        SanityFinding(
                            code="SCHEMA_INVALID_SEGMENT",
                            severity="error",
                            subject=f"shaft.segments[{i}]",
                            message=f"Shaft segment {i} must be a mapping.",
                        )
                    )
                    valid_segs = False
                    continue
                d = _read_number(seg, "diameter", f"shaft.segments[{i}]", findings, positive=True)
                l = _read_number(seg, "length", f"shaft.segments[{i}]", findings, positive=True)
                if d is None or l is None:
                    valid_segs = False
                else:
                    parsed_segs.append({"diameter": d, "length": l})
            if valid_segs and len(parsed_segs) == 3:
                segments = parsed_segs
                if chamfer is not None:
                    for idx in (0, 2):
                        if chamfer >= segments[idx]["diameter"] / 2.0 or chamfer >= segments[idx]["length"]:
                            findings.append(
                                SanityFinding(
                                    code="SHAFT_CHAMFER_TOO_LARGE",
                                    severity="error",
                                    subject=f"shaft.segments[{idx}]",
                                    message=(
                                        f"End chamfer ({chamfer:.3f} mm) does not fit end segment {idx} "
                                        f"(D={segments[idx]['diameter']:.3f}, L={segments[idx]['length']:.3f} mm)."
                                    ),
                                )
                            )

    # 2. Support (pillow block)
    report.checks_run.append("shaft_in_pillow_blocks.support")
    support_raw = block.get("support")
    support: dict[str, float] | None = None
    if not isinstance(support_raw, dict):
        findings.append(
            SanityFinding(
                code="SCHEMA_MISSING_BLOCK",
                severity="error",
                subject="shaft_in_pillow_blocks.support",
                message="'support' mapping is required.",
            )
        )
    else:
        keys = (
            "base_length",
            "base_width",
            "base_thickness",
            "web_width",
            "bore_axis_height",
            "boss_radius",
            "bore_diameter",
            "hole_diameter",
            "hole_offset",
        )
        vals = {k: _read_number(support_raw, k, "support", findings, positive=True) for k in keys}
        _check_iso273_clearance(
            support_raw.get("hole_clearance"), vals["hole_diameter"], "support", findings, skipped, tol
        )
        if all(v is not None for v in vals.values()):
            support = {k: float(v) for k, v in vals.items() if v is not None}
            if abs(support["boss_radius"] * 2.0 - support["web_width"]) > tol:
                findings.append(
                    SanityFinding(
                        code="SUPPORT_BOSS_WEB_MISMATCH",
                        severity="error",
                        subject="support",
                        message=(
                            f"Boss diameter ({2.0 * support['boss_radius']:.3f} mm) must equal "
                            f"web_width ({support['web_width']:.3f} mm)."
                        ),
                    )
                )
            if support["bore_diameter"] >= support["boss_radius"] * 2.0:
                findings.append(
                    SanityFinding(
                        code="SUPPORT_BORE_EXCEEDS_BOSS",
                        severity="error",
                        subject="support.bore_diameter",
                        message="Pillow-block bore must be smaller than the boss diameter.",
                    )
                )
            if support["bore_axis_height"] <= support["base_thickness"]:
                findings.append(
                    SanityFinding(
                        code="SUPPORT_AXIS_BELOW_BASE",
                        severity="error",
                        subject="support.bore_axis_height",
                        message="Pillow-block bore axis height must sit above base_thickness.",
                    )
                )
            if support["hole_offset"] + support["hole_diameter"] / 2.0 >= support["base_length"] / 2.0:
                findings.append(
                    SanityFinding(
                        code="SUPPORT_HOLE_OUTSIDE_BASE",
                        severity="error",
                        subject="support.hole_offset",
                        message="Mounting hole breaks outside the pillow-block base_length.",
                    )
                )
            if support["web_width"] / 2.0 + support["hole_diameter"] / 2.0 > support["hole_offset"] + tol:
                findings.append(
                    SanityFinding(
                        code="SUPPORT_HOLE_HITS_WEB",
                        severity="error",
                        subject="support.hole_offset",
                        message="Mounting hole intersects the pillow-block web.",
                    )
                )

    # 3. Placements
    report.checks_run.append("shaft_in_pillow_blocks.placements")
    raw_placements = block.get("placements")
    placements: list[float] | None = None
    if not isinstance(raw_placements, list) or len(raw_placements) != 2:
        findings.append(
            SanityFinding(
                code="PLACEMENTS_COUNT",
                severity="error",
                subject="shaft_in_pillow_blocks.placements",
                message="'placements' must contain exactly 2 pillow-block stations.",
            )
        )
    else:
        p_vals: list[float] = []
        valid_p = True
        for i, item in enumerate(raw_placements):
            if not isinstance(item, dict):
                findings.append(
                    SanityFinding(
                        code="SCHEMA_INVALID_PLACEMENT",
                        severity="error",
                        subject=f"placements[{i}]",
                        message=f"Placement {i} must be a mapping.",
                    )
                )
                valid_p = False
                continue
            c = _read_number(item, "center_from_long_end", f"placements[{i}]", findings)
            if c is None:
                valid_p = False
            else:
                p_vals.append(c)
        if valid_p and len(p_vals) == 2:
            placements = p_vals
            if placements[0] >= placements[1]:
                findings.append(
                    SanityFinding(
                        code="PLACEMENTS_UNORDERED",
                        severity="error",
                        subject="placements",
                        message=(
                            f"Support placements must be strictly ordered along +X "
                            f"(got {placements[0]:.3f} >= {placements[1]:.3f} mm)."
                        ),
                    )
                )

    # 4. Shaft <-> Support kinematic checks (clearances, shoulders, bearing engagement)
    if segments is not None and support is not None:
        report.checks_run.append("shaft_in_pillow_blocks.journal_clearance")
        for idx, label in ((0, "long_journal"), (2, "short_journal")):
            j_d = segments[idx]["diameter"]
            clearance = support["bore_diameter"] - j_d
            if clearance <= 0.0:
                findings.append(
                    SanityFinding(
                        code="SHAFT_BORE_INTERFERENCE",
                        severity="error",
                        subject=f"support.bore_diameter_vs_{label}",
                        message=(
                            f"Pillow-block bore ({support['bore_diameter']:.3f} mm) does not clear "
                            f"{label} ({j_d:.3f} mm); clearance = {clearance:.3f} mm."
                        ),
                        details={"bore_mm": support["bore_diameter"], "journal_mm": j_d, "clearance_mm": clearance},
                    )
                )
            elif clearance > config.max_plain_journal_clearance_mm:
                findings.append(
                    SanityFinding(
                        code="SHAFT_BORE_EXCESSIVE_CLEARANCE",
                        severity="warning",
                        subject=f"support.bore_diameter_vs_{label}",
                        message=(
                            f"Diametral clearance ({clearance:.3f} mm) between bore and {label} "
                            f"exceeds {config.max_plain_journal_clearance_mm:.3f} mm."
                        ),
                        details={"clearance_mm": clearance, "threshold_mm": config.max_plain_journal_clearance_mm},
                    )
                )
        if support["bore_diameter"] >= segments[1]["diameter"]:
            findings.append(
                SanityFinding(
                    code="SHOULDER_CANNOT_LOCATE_SHAFT",
                    severity="error",
                    subject="shaft.segments[1].diameter",
                    message=(
                        f"Central land diameter ({segments[1]['diameter']:.3f} mm) must exceed "
                        f"bore ({support['bore_diameter']:.3f} mm) so shoulders locate the shaft."
                    ),
                )
            )

    if segments is not None and support is not None and placements is not None:
        report.checks_run.append("shaft_in_pillow_blocks.axial_kinematics")
        total_len = sum(s["length"] for s in segments)
        land_start = segments[0]["length"]
        land_end = segments[0]["length"] + segments[1]["length"]
        half_w = support["base_width"] / 2.0
        b0_min, b0_max = placements[0] - half_w, placements[0] + half_w
        b1_min, b1_max = placements[1] - half_w, placements[1] + half_w

        # Block-to-block overlap
        if b0_max > b1_min + tol:
            findings.append(
                SanityFinding(
                    code="BLOCKS_OVERLAP",
                    severity="error",
                    subject="placements",
                    message=f"Pillow blocks overlap axially ([{b0_min:.3f}, {b0_max:.3f}] vs [{b1_min:.3f}, {b1_max:.3f}]).",
                )
            )

        # Shoulder interference vs axial endplay
        if b0_max > land_start + tol:
            findings.append(
                SanityFinding(
                    code="BLOCK_INTERFERES_WITH_LAND",
                    severity="error",
                    subject="placements[0]",
                    message=(
                        f"Block 0 inner face (X={b0_max:.3f} mm) interferes with central land "
                        f"starting at X={land_start:.3f} mm."
                    ),
                )
            )
        if b1_min < land_end - tol:
            findings.append(
                SanityFinding(
                    code="BLOCK_INTERFERES_WITH_LAND",
                    severity="error",
                    subject="placements[1]",
                    message=(
                        f"Block 1 inner face (X={b1_min:.3f} mm) interferes with central land "
                        f"ending at X={land_end:.3f} mm."
                    ),
                )
            )
        endplay = (land_start - b0_max) + (b1_min - land_end)
        if endplay > config.max_shoulder_endplay_mm:
            findings.append(
                SanityFinding(
                    code="EXCESSIVE_AXIAL_ENDPLAY",
                    severity="warning",
                    subject="placements",
                    message=(
                        f"Total axial endplay between pillow blocks and central land is {endplay:.3f} mm "
                        f"(> {config.max_shoulder_endplay_mm:.3f} mm)."
                    ),
                    details={"endplay_mm": endplay},
                )
            )

        # Bearing engagement on each journal
        j0_eng = max(0.0, min(b0_max, land_start) - max(b0_min, 0.0))
        j1_eng = max(0.0, min(b1_max, total_len) - max(b1_min, land_end))
        for idx, (eng, b_min, b_max, j_start, j_end) in enumerate(
            (
                (j0_eng, b0_min, b0_max, 0.0, land_start),
                (j1_eng, b1_min, b1_max, land_end, total_len),
            )
        ):
            ratio = eng / support["base_width"]
            if eng <= tol:
                findings.append(
                    SanityFinding(
                        code="BLOCK_NO_SHAFT_ENGAGEMENT",
                        severity="error",
                        subject=f"placements[{idx}]",
                        message=f"Pillow block {idx} [{b_min:.3f}, {b_max:.3f}] does not engage shaft journal [{j_start:.3f}, {j_end:.3f}].",
                    )
                )
            elif ratio < config.min_bearing_engagement_ratio:
                findings.append(
                    SanityFinding(
                        code="BLOCK_LOW_BEARING_ENGAGEMENT",
                        severity="warning",
                        subject=f"placements[{idx}]",
                        message=(
                            f"Pillow block {idx} engages only {eng:.3f} / {support['base_width']:.3f} mm "
                            f"({ratio * 100:.1f}%) of its bore width on the journal."
                        ),
                        details={"engaged_mm": eng, "bore_width_mm": support["base_width"], "ratio": ratio},
                    )
                )
            elif b_min < -tol or b_max > total_len + tol:
                overhang = max(0.0, -b_min) + max(0.0, b_max - total_len)
                findings.append(
                    SanityFinding(
                        code="BLOCK_OVERHANGS_SHAFT_END",
                        severity="advisory",
                        subject=f"placements[{idx}]",
                        message=(
                            f"Pillow block {idx} extends {overhang:.3f} mm past shaft end "
                            f"({eng:.3f} / {support['base_width']:.3f} mm engaged, {ratio * 100:.1f}%)."
                        ),
                        details={"overhang_mm": overhang, "engaged_mm": eng, "ratio": ratio},
                    )
                )

    # 5. Machine base
    report.checks_run.append("shaft_in_pillow_blocks.machine_base")
    mb_raw = block.get("machine_base")
    machine_base: dict[str, float] | None = None
    if not isinstance(mb_raw, dict):
        skipped.append(
            SkippedCheck(
                code="MACHINE_BASE",
                subject="shaft_in_pillow_blocks.machine_base",
                reason="'machine_base' section is absent.",
            )
        )
    else:
        mb_vals = {
            k: _read_number(mb_raw, k, "machine_base", findings, positive=True)
            for k in ("length", "width", "thickness", "hole_diameter")
        }
        _check_iso273_clearance(
            mb_raw.get("hole_clearance"), mb_vals["hole_diameter"], "machine_base", findings, skipped, tol
        )
        if all(v is not None for v in mb_vals.values()):
            machine_base = {k: float(v) for k, v in mb_vals.items() if v is not None}
            if support is not None and placements is not None:
                span_needed = (max(placements) - min(placements)) + support["base_width"]
                if machine_base["length"] + tol < span_needed:
                    findings.append(
                        SanityFinding(
                            code="MACHINE_BASE_TOO_SHORT",
                            severity="error",
                            subject="machine_base.length",
                            message=(
                                f"Machine base length ({machine_base['length']:.3f} mm) is shorter than "
                                f"pillow-block outer span ({span_needed:.3f} mm)."
                            ),
                        )
                    )
                if machine_base["width"] + tol < support["base_length"]:
                    findings.append(
                        SanityFinding(
                            code="MACHINE_BASE_TOO_NARROW",
                            severity="error",
                            subject="machine_base.width",
                            message=(
                                f"Machine base width ({machine_base['width']:.3f} mm) is narrower than "
                                f"pillow-block base_length ({support['base_length']:.3f} mm)."
                            ),
                        )
                    )
                if abs(machine_base["hole_diameter"] - support["hole_diameter"]) > tol:
                    findings.append(
                        SanityFinding(
                            code="BASE_SUPPORT_HOLE_MISMATCH",
                            severity="warning",
                            subject="machine_base.hole_diameter",
                            message=(
                                f"Machine base hole ({machine_base['hole_diameter']:.3f} mm) differs from "
                                f"support mounting hole ({support['hole_diameter']:.3f} mm)."
                            ),
                        )
                    )

    # 6. Fasteners (block-to-base)
    fast_raw = block.get("fasteners")
    if fast_raw is None:
        skipped.append(
            SkippedCheck(
                code="BLOCK_FASTENERS",
                subject="shaft_in_pillow_blocks.fasteners",
                reason="'fasteners' section is absent.",
            )
        )
    elif isinstance(fast_raw, dict):
        report.checks_run.append("shaft_in_pillow_blocks.fasteners")
        f_vals = {
            k: _read_number(fast_raw, k, "fasteners", findings, positive=True)
            for k in ("shank_diameter", "length", "nut_diameter", "nut_thickness", "nut_bore")
        }
        if all(v is not None for v in f_vals.values()) and support is not None and machine_base is not None:
            f = {k: float(v) for k, v in f_vals.items() if v is not None}
            if f["shank_diameter"] >= support["hole_diameter"]:
                findings.append(
                    SanityFinding(
                        code="FASTENER_SHANK_EXCEEDS_HOLE",
                        severity="error",
                        subject="fasteners.shank_diameter",
                        message="Fastener shank must be smaller than support mounting hole_diameter.",
                    )
                )
            if f["nut_bore"] <= f["shank_diameter"] or f["nut_bore"] >= support["hole_diameter"]:
                findings.append(
                    SanityFinding(
                        code="FASTENER_NUT_BORE_INVALID",
                        severity="error",
                        subject="fasteners.nut_bore",
                        message="Fastener nut_bore must be strictly between shank_diameter and hole_diameter.",
                    )
                )
            if f["nut_diameter"] <= support["hole_diameter"]:
                findings.append(
                    SanityFinding(
                        code="FASTENER_NUT_TOO_SMALL",
                        severity="error",
                        subject="fasteners.nut_diameter",
                        message="Fastener nut_diameter must exceed mounting hole_diameter.",
                    )
                )
            edge_dist = support["base_length"] / 2.0 - support["hole_offset"]
            if f["nut_diameter"] / 2.0 > edge_dist + tol:
                findings.append(
                    SanityFinding(
                        code="FASTENER_NUT_OVERHANGS_BASE",
                        severity="error",
                        subject="fasteners.nut_diameter",
                        message="Fastener nut overhangs the pillow-block base edge.",
                    )
                )
            web_gap = support["hole_offset"] - support["web_width"] / 2.0
            if f["nut_diameter"] / 2.0 > web_gap + tol:
                findings.append(
                    SanityFinding(
                        code="FASTENER_NUT_HITS_WEB",
                        severity="error",
                        subject="fasteners.nut_diameter",
                        message="Fastener nut intersects the pillow-block web.",
                    )
                )
            req_len = machine_base["thickness"] + support["base_thickness"] + f["nut_thickness"]
            if f["length"] + tol < req_len:
                findings.append(
                    SanityFinding(
                        code="FASTENER_TOO_SHORT",
                        severity="error",
                        subject="fasteners.length",
                        message=(
                            f"Fastener length ({f['length']:.3f} mm) is shorter than grip + nut "
                            f"({req_len:.3f} mm = base {machine_base['thickness']:.3f} + "
                            f"support {support['base_thickness']:.3f} + nut {f['nut_thickness']:.3f})."
                        ),
                        details={"actual_mm": f["length"], "required_mm": req_len},
                    )
                )

    # 7. Bench fasteners
    bench_raw = block.get("bench")
    if bench_raw is None:
        skipped.append(
            SkippedCheck(
                code="BENCH_FASTENERS",
                subject="shaft_in_pillow_blocks.bench",
                reason="'bench' section is absent.",
            )
        )
    elif isinstance(bench_raw, dict):
        report.checks_run.append("shaft_in_pillow_blocks.bench")
        b_keys = (
            "hole_diameter",
            "along_from_gap_center",
            "across_from_center",
            "shank_diameter",
            "length",
            "nut_diameter",
            "nut_thickness",
            "nut_bore",
        )
        b_vals = {k: _read_number(bench_raw, k, "bench", findings, positive=True) for k in b_keys}
        _check_iso273_clearance(
            bench_raw.get("hole_clearance"), b_vals["hole_diameter"], "bench", findings, skipped, tol
        )
        if (
            all(v is not None for v in b_vals.values())
            and support is not None
            and placements is not None
            and machine_base is not None
        ):
            b = {k: float(v) for k, v in b_vals.items() if v is not None}
            if b["shank_diameter"] >= b["hole_diameter"]:
                findings.append(
                    SanityFinding(
                        code="BENCH_SHANK_EXCEEDS_HOLE",
                        severity="error",
                        subject="bench.shank_diameter",
                        message="Bench bolt shank must be smaller than bench hole_diameter.",
                    )
                )
            if b["nut_bore"] <= b["shank_diameter"] or b["nut_bore"] >= b["hole_diameter"]:
                findings.append(
                    SanityFinding(
                        code="BENCH_NUT_BORE_INVALID",
                        severity="error",
                        subject="bench.nut_bore",
                        message="Bench nut_bore must be strictly between shank_diameter and hole_diameter.",
                    )
                )
            if b["nut_diameter"] <= b["hole_diameter"]:
                findings.append(
                    SanityFinding(
                        code="BENCH_NUT_TOO_SMALL",
                        severity="error",
                        subject="bench.nut_diameter",
                        message="Bench nut_diameter must exceed bench hole_diameter.",
                    )
                )
            stack = machine_base["thickness"] + b["nut_thickness"]
            if b["length"] <= stack + tol:
                findings.append(
                    SanityFinding(
                        code="BENCH_BOLT_TOO_SHORT",
                        severity="error",
                        subject="bench.length",
                        message=(
                            f"Bench bolt length ({b['length']:.3f} mm) must exceed plate + nut stack "
                            f"({stack:.3f} mm)."
                        ),
                        details={"actual_mm": b["length"], "min_stack_mm": stack},
                    )
                )
            x_mid = (min(placements) + max(placements)) / 2.0
            plate_rect = (
                x_mid - machine_base["length"] / 2.0,
                -machine_base["width"] / 2.0,
                x_mid + machine_base["length"] / 2.0,
                machine_base["width"] / 2.0,
            )
            footprints = [
                (
                    c - support["base_width"] / 2.0,
                    -support["base_length"] / 2.0,
                    c + support["base_width"] / 2.0,
                    support["base_length"] / 2.0,
                )
                for c in placements
            ]
            positions = [
                (x_mid + xs * b["along_from_gap_center"], ys * b["across_from_center"])
                for xs in (-1.0, 1.0)
                for ys in (-1.0, 1.0)
            ]
            for x_p, y_p in positions:
                if not _disk_inside(x_p, y_p, b["nut_diameter"] / 2.0, plate_rect, tol):
                    findings.append(
                        SanityFinding(
                            code="BENCH_HOLE_OR_NUT_OUTSIDE_PLATE",
                            severity="error",
                            subject="bench.positions",
                            message=f"Bench fastener nut at ({x_p:.2f}, {y_p:.2f}) does not fit inside machine_base.",
                        )
                    )
                    break
                if any(not _disk_outside(x_p, y_p, b["nut_diameter"] / 2.0, fp, tol) for fp in footprints):
                    findings.append(
                        SanityFinding(
                            code="BENCH_FASTENER_HITS_SUPPORT",
                            severity="error",
                            subject="bench.positions",
                            message=f"Bench fastener at ({x_p:.2f}, {y_p:.2f}) intersects a pillow-block footprint.",
                        )
                    )
                    break

    # 8. Pulley
    pulley_raw = block.get("pulley")
    if pulley_raw is None:
        skipped.append(
            SkippedCheck(
                code="PULLEY_FIT",
                subject="shaft_in_pillow_blocks.pulley",
                reason="'pulley' section is absent.",
            )
        )
    elif isinstance(pulley_raw, dict):
        report.checks_run.append("shaft_in_pillow_blocks.pulley")
        p_bore = _read_number(pulley_raw, "bore", "pulley", findings, positive=True)
        p_od = _read_number(pulley_raw, "hub_diameter", "pulley", findings, positive=True)
        p_len = _read_number(pulley_raw, "hub_length", "pulley", findings, positive=True)
        p_clear = _read_number(pulley_raw, "clear_of_block", "pulley", findings, non_negative=True)
        if p_bore is not None and p_od is not None and p_od <= p_bore:
            findings.append(
                SanityFinding(
                    code="PULLEY_HUB_SMALLER_THAN_BORE",
                    severity="error",
                    subject="pulley.hub_diameter",
                    message="Pulley hub_diameter must be larger than pulley bore.",
                )
            )
        if segments is not None and p_bore is not None:
            j0 = segments[0]["diameter"]
            if p_bore + tol < j0:
                findings.append(
                    SanityFinding(
                        code="PULLEY_BORE_INTERFERENCE",
                        severity="error",
                        subject="pulley.bore",
                        message=f"Pulley bore ({p_bore:.3f} mm) is smaller than shaft long end ({j0:.3f} mm).",
                    )
                )
        if (
            segments is not None
            and support is not None
            and placements is not None
            and chamfer is not None
            and p_len is not None
            and p_clear is not None
        ):
            outer_face = min(placements) - support["base_width"] / 2.0
            inboard = outer_face - p_clear
            outboard = inboard - p_len
            if inboard <= chamfer + tol:
                findings.append(
                    SanityFinding(
                        code="PULLEY_NOT_ON_SHAFT",
                        severity="error",
                        subject="pulley",
                        message=(
                            f"Pulley inboard face (X={inboard:.3f} mm) does not reach past shaft end chamfer "
                            f"({chamfer:.3f} mm)."
                        ),
                    )
                )
            else:
                engaged = min(inboard, segments[0]["length"]) - max(outboard, 0.0)
                ratio = engaged / p_len
                if ratio < config.min_pulley_engagement_ratio:
                    findings.append(
                        SanityFinding(
                            code="PULLEY_LOW_HUB_ENGAGEMENT",
                            severity="warning",
                            subject="pulley.hub_length",
                            message=(
                                f"Pulley hub engages only {engaged:.3f} / {p_len:.3f} mm ({ratio * 100:.1f}%) on shaft."
                            ),
                            details={"engaged_mm": engaged, "hub_length_mm": p_len, "ratio": ratio},
                        )
                    )
                elif outboard < -tol:
                    findings.append(
                        SanityFinding(
                            code="PULLEY_HUB_OVERHANGS_SHAFT",
                            severity="advisory",
                            subject="pulley.hub_length",
                            message=(
                                f"Pulley hub overhangs shaft end X=0 by {-outboard:.3f} mm "
                                f"({engaged:.3f} / {p_len:.3f} mm engaged, {ratio * 100:.1f}%)."
                            ),
                            details={"overhang_mm": -outboard, "engaged_mm": engaged, "ratio": ratio},
                        )
                    )

    report.summary = {
        "total_shaft_length_mm": sum(s["length"] for s in segments) if segments else None,
        "placements_mm": placements,
    }


# ---------------------------------------------------------------------------
# Public API & CLI
# ---------------------------------------------------------------------------


def audit_assembly_spec(
    spec: dict[str, Any],
    *,
    spec_path: str | Path | None = None,
    config: AssemblySanityConfig | None = None,
) -> AssemblySanityReport:
    """Audit a loaded assembly specification dictionary."""
    cfg = config or AssemblySanityConfig()
    path_str = str(spec_path) if spec_path is not None else None
    try:
        family = part_family(spec)
    except Exception as exc:
        report = AssemblySanityReport(family="unknown", spec_path=path_str)
        report.findings.append(
            SanityFinding(
                code="SCHEMA_MISSING_FAMILY",
                severity="error",
                subject="part.family",
                message=str(exc),
            )
        )
        return report

    report = AssemblySanityReport(family=family, spec_path=path_str)
    if family == "assembly":
        _audit_assembly_family(spec, report, cfg)
    elif family == "shaft_in_pillow_blocks":
        _audit_shaft_in_pillow_blocks_family(spec, report, cfg)
    else:
        report.findings.append(
            SanityFinding(
                code="UNSUPPORTED_ASSEMBLY_FAMILY",
                severity="error",
                subject="part.family",
                message=(
                    f"Family {family!r} is not supported by assembly_sanity; "
                    f"supported families are {SUPPORTED_FAMILIES}."
                ),
            )
        )
    return report


def audit_assembly_file(
    spec_path: str | Path,
    *,
    config: AssemblySanityConfig | None = None,
) -> AssemblySanityReport:
    """Load and audit an assembly YAML file."""
    path = Path(spec_path)
    spec = load_spec(path)
    return audit_assembly_spec(spec, spec_path=path, config=config)


def _format_text_report(report: AssemblySanityReport, strict: bool) -> str:
    ok = report.passed_strict() if strict else report.passed
    status = "PASS" if ok else "FAIL"
    lines = [
        f"[{status}] assembly_sanity ({report.family}) — {report.spec_path or '<dict>'}",
        (
            f"  errors={len(report.errors)} warnings={len(report.warnings)} "
            f"advisories={len(report.advisories)} checks_run={len(report.checks_run)} "
            f"checks_skipped={len(report.checks_skipped)}"
        ),
    ]
    for finding in report.findings:
        lines.append(f"  - [{finding.severity.upper()}] {finding.code} ({finding.subject}): {finding.message}")
    for skipped in report.checks_skipped:
        lines.append(f"  - [SKIPPED] {skipped.code} ({skipped.subject}): {skipped.reason}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pre-generation cross-family assembly engineering sanity checker."
    )
    parser.add_argument("spec", type=Path, help="Path to an assembly YAML spec.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as failures (non-zero exit code).",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON report to stdout.",
    )
    args = parser.parse_args(argv)
    report = audit_assembly_file(args.spec)
    if args.as_json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(_format_text_report(report, strict=args.strict))
    ok = report.passed_strict() if args.strict else report.passed
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
