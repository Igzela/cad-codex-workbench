"""Pre-generation physical & code engineering sanity validator for YAML specs.

Complements low-level geometric non-overlap checks (such as
``cadquery.scripts.kerosene_cooler.parameters``) with fail-fast mechanical,
manufacturing, and thermal sanity checks that run in milliseconds with zero
OCCT/build123d dependency.

Severity tiers:
- ``error``: Hard physical/manufacturability failure (e.g. bottom nozzle hitting
  foundation floor, under-sized flange bolt rim, GB/T 151 pitch < 1.25*OD,
  impossible thermal temperature cross).
- ``warning``: Calibrated engineering heuristic outside typical practice
  (e.g. baffle spacing outside 0.2–1.0 Di, large exposed-vs-nominal area drift).
  Promoted to non-zero CLI exit with ``--strict``.
- ``advisory``: Non-blocking standard-table suggestions (e.g. non-standard
  shell DN or pipe OD). Never fails default runs.

CLI usage::

    python3 -m validators.common.engineering_sanity specs/assemblies/kerosene_cooler.yaml --json
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import sys
from typing import Any

from validators.common.spec_loader import load_spec, part_family


# GB/T 9019 / GB/T 151 preferred pressure-vessel nominal diameters (mm)
STANDARD_SHELL_DNS_MM = (
    150, 200, 250, 300, 350, 400, 450, 500, 600, 700, 800, 900,
    1000, 1100, 1200, 1300, 1400, 1500, 1600, 1800, 2000, 2200, 2400,
)

# GB/T 17395 / HG/T 20553 common Series A & Series B seamless steel pipe ODs (mm)
STANDARD_PIPE_ODS_MM = (
    18.0, 21.3, 25.0, 26.9, 32.0, 33.7, 38.0, 42.4, 45.0, 48.3,
    57.0, 60.3, 76.0, 76.1, 88.9, 89.0, 108.0, 114.3, 133.0, 141.3,
    159.0, 168.3, 219.0, 219.1, 273.0, 323.9, 325.0, 355.6, 377.0, 406.4, 426.0,
)


@dataclass(frozen=True)
class SanityFinding:
    severity: str  # "error" | "warning" | "advisory"
    code: str
    field: str
    message: str
    measured: float | None = None
    threshold: str | None = None


def _nearest(value: float, table: tuple[float, ...]) -> float:
    return min(table, key=lambda item: abs(item - value))


def _check_kerosene_cooler(spec: dict[str, Any]) -> tuple[list[SanityFinding], list[str], dict[str, Any]]:
    findings: list[SanityFinding] = []
    skipped: list[str] = []
    metrics: dict[str, Any] = {}

    root = spec.get("kerosene_cooler")
    if not isinstance(root, dict):
        findings.append(
            SanityFinding(
                severity="error",
                code="MISSING_COOLER_SECTION",
                field="kerosene_cooler",
                message="Spec family is 'kerosene_cooler' but missing 'kerosene_cooler' mapping.",
            )
        )
        return findings, skipped, metrics

    mech = root.get("mechanical")
    proc = root.get("process")

    if not isinstance(mech, dict):
        findings.append(
            SanityFinding(
                severity="error",
                code="MISSING_MECHANICAL_SECTION",
                field="kerosene_cooler.mechanical",
                message="Missing 'kerosene_cooler.mechanical' mapping.",
            )
        )
        return findings, skipped, metrics

    def _num(mapping: dict[str, Any], key: str) -> float | None:
        val = mapping.get(key)
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return None
        fval = float(val)
        return fval if math.isfinite(fval) else None

    shell_id = _num(mech, "shell_id")
    shell_wall = _num(mech, "shell_wall")
    tube_od = _num(mech, "tube_od")
    tube_length = _num(mech, "tube_length")
    tube_count = _num(mech, "tube_count")
    tube_pitch = _num(mech, "tube_pitch")
    ts_thick = _num(mech, "tube_sheet_thickness")
    hole_clr = _num(mech, "hole_clearance")
    baffle_count = _num(mech, "baffle_count")
    flange_od = _num(mech, "flange_od")
    nozzle_od = _num(mech, "nozzle_od")
    nozzle_len = _num(mech, "nozzle_length")
    support_h = _num(mech, "support_height")

    # 1. Bottom water nozzle ground clearance
    # Verified datum in cadquery/scripts/kerosene_cooler.py:
    #   bottom nozzle tip y = -(ro + nozzle_length), saddle baseplate y = -(ro + support_height)
    if support_h is not None and nozzle_len is not None:
        clearance = support_h - nozzle_len
        metrics["bottom_nozzle_ground_clearance_mm"] = round(clearance, 2)
        if clearance <= 0.0:
            findings.append(
                SanityFinding(
                    severity="error",
                    code="BOTTOM_NOZZLE_GROUND_CLEARANCE",
                    field="mechanical.support_height",
                    message=(
                        f"Bottom nozzle ground clearance is {clearance:.1f} mm "
                        f"(support_height={support_h:g} mm vs nozzle_length={nozzle_len:g} mm from shell OD datum); "
                        "nozzle flange/elbow collides with foundation floor."
                    ),
                    measured=round(clearance, 2),
                    threshold="> 0 mm (recommended >= 50 mm for full-size vessels)",
                )
            )
        elif shell_id is not None and shell_id >= 400.0 and clearance < 50.0:
            findings.append(
                SanityFinding(
                    severity="warning",
                    code="BOTTOM_NOZZLE_LOW_CLEARANCE",
                    field="mechanical.support_height",
                    message=(
                        f"Bottom nozzle ground clearance is only {clearance:.1f} mm; "
                        "recommended >= 50 mm for flange bolting and drain/elbow access."
                    ),
                    measured=round(clearance, 2),
                    threshold=">= 50 mm",
                )
            )
    else:
        skipped.append("bottom_nozzle_ground_clearance: missing support_height or nozzle_length")

    # 2. Flange bolt outer rim ligament & inner wrench clearance
    bolt_pcd = _num(mech, "flange_bolt_circle")
    bolt_hole = _num(mech, "flange_bolt_hole")
    if (
        bolt_pcd is not None
        and bolt_hole is not None
        and flange_od is not None
        and shell_id is not None
        and shell_wall is not None
    ):
        outer_rim = (flange_od - bolt_pcd) / 2.0 - bolt_hole / 2.0
        shell_od = shell_id + 2.0 * shell_wall
        inner_clr = (bolt_pcd - shell_od) / 2.0 - bolt_hole / 2.0
        min_rim = max(0.5 * bolt_hole, 10.0 if shell_id >= 400.0 else 4.0)
        metrics["flange_bolt_outer_rim_mm"] = round(outer_rim, 2)
        metrics["flange_bolt_inner_clearance_mm"] = round(inner_clr, 2)

        if outer_rim < min_rim:
            findings.append(
                SanityFinding(
                    severity="error",
                    code="FLANGE_BOLT_RIM_TOO_THIN",
                    field="mechanical.flange_od",
                    message=(
                        f"Flange bolt outer rim ligament is {outer_rim:.1f} mm for Ø{bolt_hole:g} mm bolt hole "
                        f"(minimum >= {min_rim:.1f} mm); risk of edge tear-out or nut overhang."
                    ),
                    measured=round(outer_rim, 2),
                    threshold=f">= {min_rim:.1f} mm",
                )
            )
        if inner_clr < 0.5 * bolt_hole:
            findings.append(
                SanityFinding(
                    severity="error",
                    code="FLANGE_BOLT_INNER_CLEARANCE",
                    field="mechanical.flange_bolt_circle",
                    message=(
                        f"Flange bolt radial clearance to shell OD is {inner_clr:.1f} mm for Ø{bolt_hole:g} mm hole "
                        f"(minimum >= {0.5 * bolt_hole:.1f} mm for nut/wrench clearance)."
                    ),
                    measured=round(inner_clr, 2),
                    threshold=f">= {0.5 * bolt_hole:.1f} mm",
                )
            )
    else:
        skipped.append("flange_bolt_ligament: optional flange_bolt_* fields not specified")

    # 3. GB/T 151 tube pitch ratio & tube-sheet ligament
    if tube_pitch is not None and tube_od is not None:
        pitch_ratio = tube_pitch / tube_od
        metrics["tube_pitch_ratio"] = round(pitch_ratio, 3)
        if pitch_ratio < 1.25 - 1e-6:
            findings.append(
                SanityFinding(
                    severity="error",
                    code="TUBE_PITCH_BELOW_GBT151_MIN",
                    field="mechanical.tube_pitch",
                    message=(
                        f"Tube pitch ratio t/d = {pitch_ratio:.3f} ({tube_pitch:g}/{tube_od:g}); "
                        "GB/T 151 requires t >= 1.25 * tube_od."
                    ),
                    measured=round(pitch_ratio, 3),
                    threshold=">= 1.25",
                )
            )
        if hole_clr is not None and tube_od >= 19.0:
            ligament = tube_pitch - (tube_od + hole_clr)
            metrics["tube_sheet_ligament_mm"] = round(ligament, 2)
            if ligament < 4.5:
                findings.append(
                    SanityFinding(
                        severity="warning",
                        code="TUBE_SHEET_LIGAMENT_THIN",
                        field="mechanical.tube_pitch",
                        message=(
                            f"Tube-sheet ligament between holes is {ligament:.2f} mm "
                            "(recommended >= 4.5 mm for tube_od >= 19 mm)."
                        ),
                        measured=round(ligament, 2),
                        threshold=">= 4.5 mm",
                    )
                )
    else:
        skipped.append("tube_pitch_ratio: missing tube_pitch or tube_od")

    # 4. Baffle spacing ratio (GB/T 151: typically 0.2*Di <= B <= 1.0*Di)
    if (
        tube_length is not None
        and ts_thick is not None
        and baffle_count is not None
        and baffle_count > 0
        and shell_id is not None
    ):
        active_len = tube_length - 2.0 * ts_thick
        baffle_spacing = active_len / (baffle_count + 1.0)
        b_ratio = baffle_spacing / shell_id
        metrics["baffle_spacing_mm"] = round(baffle_spacing, 2)
        metrics["baffle_spacing_ratio_di"] = round(b_ratio, 3)
        if b_ratio < 0.2 or b_ratio > 1.0:
            findings.append(
                SanityFinding(
                    severity="warning",
                    code="BAFFLE_SPACING_OUT_OF_RANGE",
                    field="mechanical.baffle_count",
                    message=(
                        f"Baffle spacing B = {baffle_spacing:.1f} mm ({b_ratio:.2f} * shell_id); "
                        "GB/T 151 recommends 0.20 * Di <= B <= 1.00 * Di."
                    ),
                    measured=round(b_ratio, 3),
                    threshold="0.20..1.00 * shell_id",
                )
            )
    else:
        skipped.append("baffle_spacing_ratio: missing tube_length/tube_sheet_thickness/baffle_count/shell_id")

    # 5. Standard DN / Pipe OD advisories (non-blocking)
    if shell_id is not None and shell_id >= 150.0:
        nearest_dn = _nearest(shell_id, STANDARD_SHELL_DNS_MM)
        if abs(shell_id - nearest_dn) > 1e-3:
            findings.append(
                SanityFinding(
                    severity="advisory",
                    code="NONSTANDARD_SHELL_ID",
                    field="mechanical.shell_id",
                    message=(
                        f"shell_id={shell_id:g} mm is not a GB/T 9019 standard nominal diameter "
                        f"(nearest standard DN: {nearest_dn:g} mm)."
                    ),
                    measured=shell_id,
                    threshold=f"nearest DN {nearest_dn:g} mm",
                )
            )

    if nozzle_od is not None and nozzle_od >= 18.0:
        nearest_pipe = _nearest(nozzle_od, STANDARD_PIPE_ODS_MM)
        if abs(nozzle_od - nearest_pipe) > 0.5:
            findings.append(
                SanityFinding(
                    severity="advisory",
                    code="NONSTANDARD_NOZZLE_OD",
                    field="mechanical.nozzle_od",
                    message=(
                        f"nozzle_od={nozzle_od:g} mm is not a standard GB/T 17395 / HG/T 20553 pipe OD "
                        f"(nearest standard OD: {nearest_pipe:g} mm)."
                    ),
                    measured=nozzle_od,
                    threshold=f"nearest standard OD {nearest_pipe:g} mm",
                )
            )

    # 6. Process thermal sanity (temperature cross & exposed area deviation)
    if isinstance(proc, dict):
        t_hi = _num(proc, "kerosene_in_c")
        t_ho = _num(proc, "kerosene_out_c")
        t_ci = _num(proc, "water_in_c")
        t_co = _num(proc, "water_out_c")
        if None not in (t_hi, t_ho, t_ci, t_co):
            dt1 = t_hi - t_co
            dt2 = t_ho - t_ci
            metrics["approach_hot_in_cold_out_c"] = round(dt1, 2)
            metrics["approach_hot_out_cold_in_c"] = round(dt2, 2)
            if dt1 <= 0.0 or dt2 <= 0.0 or t_hi <= t_ho or t_co <= t_ci:
                findings.append(
                    SanityFinding(
                        severity="error",
                        code="THERMAL_TEMPERATURE_CROSS",
                        field="process",
                        message=(
                            f"Invalid counterflow temperature profile: hot {t_hi:g}->{t_ho:g} C, "
                            f"cold {t_ci:g}->{t_co:g} C (approach dT1={dt1:g} C, dT2={dt2:g} C)."
                        ),
                        measured=round(min(dt1, dt2), 2),
                        threshold="dT1 > 0 and dT2 > 0",
                    )
                )
        else:
            skipped.append("thermal_temperature_cross: missing process temperatures")

        nom_area = _num(proc, "nominal_area_m2")
        if None not in (nom_area, tube_od, tube_length, ts_thick, tube_count) and nom_area > 0:
            exposed_area = math.pi * (tube_od / 1000.0) * ((tube_length - 2.0 * ts_thick) / 1000.0) * tube_count
            dev = (exposed_area - nom_area) / nom_area
            metrics["exposed_tube_area_m2"] = round(exposed_area, 3)
            metrics["exposed_area_deviation_pct"] = round(dev * 100.0, 2)
            if abs(dev) > 0.15:
                findings.append(
                    SanityFinding(
                        severity="warning",
                        code="EXPOSED_AREA_DEVIATION",
                        field="process.nominal_area_m2",
                        message=(
                            f"Modeled exposed tube area ({exposed_area:.2f} m2) deviates by {dev * 100:+.1f}% "
                            f"from process.nominal_area_m2 ({nom_area:g} m2)."
                        ),
                        measured=round(exposed_area, 3),
                        threshold="within ±15% of nominal_area_m2",
                    )
                )
        else:
            skipped.append("exposed_area_deviation: missing area or tube geometry fields")
    else:
        skipped.append("process_checks: no 'process' mapping present")

    return findings, skipped, metrics


def audit_spec_sanity(spec_path: Path | str) -> dict[str, Any]:
    """Run pre-generation engineering sanity checks on a YAML spec file."""
    path = Path(spec_path)
    spec = load_spec(path)
    family = part_family(spec)

    if family == "kerosene_cooler":
        findings, skipped, metrics = _check_kerosene_cooler(spec)
    else:
        findings = []
        skipped = [f"family '{family}' has no extended engineering sanity rules yet"]
        metrics = {}

    error_count = sum(1 for f in findings if f.severity == "error")
    warning_count = sum(1 for f in findings if f.severity == "warning")
    advisory_count = sum(1 for f in findings if f.severity == "advisory")

    return {
        "file": str(path),
        "family": family,
        "error_count": error_count,
        "warning_count": warning_count,
        "advisory_count": advisory_count,
        "passed": error_count == 0,
        "strict_passed": error_count == 0 and warning_count == 0,
        "metrics": metrics,
        "checks_skipped": skipped,
        "findings": [asdict(f) for f in findings],
    }


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run pre-generation physical and code engineering sanity checks on a YAML spec."
    )
    parser.add_argument("spec_path", type=Path, help="Path to the YAML spec file")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any warnings are present.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print machine-readable JSON report.")
    args = parser.parse_args(argv)

    report = audit_spec_sanity(args.spec_path)
    ok = report["strict_passed"] if args.strict else report["passed"]
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if ok else "FAIL"
        print(
            f"[{status}] {report['file']} (family={report['family']}, "
            f"errors={report['error_count']}, warnings={report['warning_count']}, advisories={report['advisory_count']})"
        )
        for item in report["findings"]:
            print(f"  * [{item['severity'].upper()}] {item['code']} ({item['field']}): {item['message']}")
        if report["checks_skipped"]:
            print(f"  Skipped ({len(report['checks_skipped'])}): " + "; ".join(report["checks_skipped"]))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_cli())
