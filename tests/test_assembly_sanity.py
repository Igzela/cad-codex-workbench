"""Tests for validators.common.assembly_sanity (cross-family assembly sanity checker)."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import subprocess
import sys

import pytest

from validators.common.assembly_sanity import (
    AssemblySanityConfig,
    audit_assembly_file,
    audit_assembly_spec,
)
from validators.common.spec_loader import load_spec

REPO_ROOT = Path(__file__).resolve().parents[1]
FLANGE_SPEC = REPO_ROOT / "specs/assemblies/dn50_pn16_flange_closure.yaml"
PILLOW_SPEC = REPO_ROOT / "specs/assemblies/shaft_in_pillow_blocks.yaml"


# ---------------------------------------------------------------------------
# Live baseline audits on real repository specs
# ---------------------------------------------------------------------------


def test_live_flange_closure_baseline_passes_strict() -> None:
    report = audit_assembly_file(FLANGE_SPEC)
    assert report.family == "assembly"
    assert report.passed
    assert report.passed_strict()
    assert report.errors == []
    assert report.warnings == []
    assert "assembly.bolt_circle_match" in report.checks_run
    assert "assembly.mates_kinematics" in report.checks_run
    # Gasket bore (61.0) is 0.5 mm smaller than plate_flange bore (61.5) -> advisory
    advisory_codes = {f.code for f in report.advisories}
    assert "GASKET_BORE_PROTRUSION" in advisory_codes


def test_live_shaft_in_pillow_blocks_baseline_passes_strict() -> None:
    report = audit_assembly_file(PILLOW_SPEC)
    assert report.family == "shaft_in_pillow_blocks"
    assert report.passed
    assert report.passed_strict()
    assert report.errors == []
    assert report.warnings == []
    assert report.summary["total_shaft_length_mm"] == pytest.approx(130.0)
    # Published spec intentionally overhangs block 1 (10 mm) and pulley hub (9 mm) -> advisories
    advisory_codes = {f.code for f in report.advisories}
    assert "BLOCK_OVERHANGS_SHAFT_END" in advisory_codes
    assert "PULLEY_HUB_OVERHANGS_SHAFT" in advisory_codes


# ---------------------------------------------------------------------------
# Family 1 (`assembly`) failure & edge-case tests
# ---------------------------------------------------------------------------


def test_assembly_duplicate_part_name_detected() -> None:
    spec = load_spec(FLANGE_SPEC)
    spec["assembly"]["parts"][1]["name"] = spec["assembly"]["parts"][0]["name"]
    report = audit_assembly_spec(spec)
    assert not report.passed
    assert any(f.code == "ASSEMBLY_DUPLICATE_PART" for f in report.errors)


def test_assembly_dangling_and_self_mate_detected() -> None:
    spec = load_spec(FLANGE_SPEC)
    spec["assembly"]["mates"].append(
        {"kind": "coincident_axes", "a": "blank_flange.axis", "b": "blank_flange.axis"}
    )
    spec["assembly"]["mates"].append(
        {"kind": "coincident_axes", "a": "blank_flange.axis", "b": "ghost_part.axis"}
    )
    report = audit_assembly_spec(spec)
    codes = {f.code for f in report.errors}
    assert "MATE_SELF_REFERENCE" in codes
    assert "MATE_UNKNOWN_PART" in codes


def test_assembly_face_gap_axial_interference_detected() -> None:
    spec = load_spec(FLANGE_SPEC)
    # Move full_face_gasket down by 1.5 mm so it collides with blank_flange
    spec["assembly"]["parts"][1]["pose"]["translate"] = [0.0, 0.0, 17.5]
    report = audit_assembly_spec(spec)
    codes = {f.code for f in report.errors}
    assert "MATE_FACE_INTERFERENCE" in codes
    assert "CONTACT_AXIAL_COLLISION" in codes


def test_assembly_coincident_axes_xy_misalignment_detected() -> None:
    spec = load_spec(FLANGE_SPEC)
    spec["assembly"]["parts"][2]["pose"]["translate"] = [2.5, 0.0, 29.5]
    report = audit_assembly_spec(spec)
    assert any(f.code == "MATE_AXES_MISALIGNED" for f in report.errors)


def test_assembly_bolt_circle_pcd_and_count_mismatch_detected() -> None:
    spec = load_spec(FLANGE_SPEC)
    spec["assembly"]["parts"][2]["circular_plate"]["bolt_circle"]["diameter"] = 130.0
    spec["assembly"]["parts"][2]["circular_plate"]["bolt_circle"]["count"] = 8
    report = audit_assembly_spec(spec)
    codes = {f.code for f in report.errors}
    assert "BOLT_CIRCLE_PCD_MISMATCH" in codes
    assert "BOLT_CIRCLE_COUNT_MISMATCH" in codes


def test_assembly_bolt_hole_breaks_outer_rim_detected() -> None:
    spec = load_spec(FLANGE_SPEC)
    spec["assembly"]["parts"][0]["circular_plate"]["bolt_circle"]["diameter"] = 160.0
    report = audit_assembly_spec(spec)
    assert any(f.code == "BOLT_HOLE_BREAKS_OUTER_RIM" for f in report.errors)


def test_assembly_unconstrained_floating_part_warns() -> None:
    spec = load_spec(FLANGE_SPEC)
    extra = copy.deepcopy(spec["assembly"]["parts"][0])
    extra["name"] = "orphan_washer"
    extra["pose"]["translate"] = [0.0, 0.0, 100.0]
    spec["assembly"]["parts"].append(extra)
    report = audit_assembly_spec(spec)
    assert report.passed  # warning, not error
    assert not report.passed_strict()
    assert any(f.code == "ASSEMBLY_UNCONSTRAINED_PARTS" for f in report.warnings)


def test_assembly_missing_mates_reports_checks_skipped_instead_of_silent_pass() -> None:
    spec = load_spec(FLANGE_SPEC)
    del spec["assembly"]["mates"]
    report = audit_assembly_spec(spec)
    assert report.passed
    assert any(s.code == "ASSEMBLY_MATES" for s in report.checks_skipped)


# ---------------------------------------------------------------------------
# Family 2 (`shaft_in_pillow_blocks`) failure & guardrail tests
# ---------------------------------------------------------------------------


def test_pillow_blocks_journal_interference_detected() -> None:
    spec = load_spec(PILLOW_SPEC)
    spec["shaft_in_pillow_blocks"]["support"]["bore_diameter"] = 20.0  # equals journal 20.0 -> no clearance
    report = audit_assembly_spec(spec)
    assert not report.passed
    assert any(f.code == "SHAFT_BORE_INTERFERENCE" for f in report.errors)


def test_pillow_blocks_fastener_too_short_detected() -> None:
    spec = load_spec(PILLOW_SPEC)
    spec["shaft_in_pillow_blocks"]["fasteners"]["length"] = 25.0  # stack is 10 + 12 + 8 = 30.0
    report = audit_assembly_spec(spec)
    assert not report.passed
    assert any(f.code == "FASTENER_TOO_SHORT" for f in report.errors)


def test_pillow_blocks_iso273_mismatch_detected() -> None:
    spec = load_spec(PILLOW_SPEC)
    spec["shaft_in_pillow_blocks"]["support"]["hole_diameter"] = 8.8  # M8 medium is 9.0
    report = audit_assembly_spec(spec)
    assert not report.passed
    assert any(f.code == "ISO273_DIAMETER_MISMATCH" for f in report.errors)


def test_pillow_blocks_shoulder_interference_and_pulley_bore_detected() -> None:
    spec = load_spec(PILLOW_SPEC)
    spec["shaft_in_pillow_blocks"]["placements"][0]["center_from_long_end"] = 45.0  # inner face 65 > land_start 60
    spec["shaft_in_pillow_blocks"]["pulley"]["bore"] = 19.5  # < 20.0 shaft
    report = audit_assembly_spec(spec)
    codes = {f.code for f in report.errors}
    assert "BLOCK_INTERFERES_WITH_LAND" in codes
    assert "PULLEY_BORE_INTERFERENCE" in codes


def test_pillow_blocks_rejects_bool_and_nan_values() -> None:
    spec = load_spec(PILLOW_SPEC)
    spec["shaft_in_pillow_blocks"]["shaft"]["end_chamfer"] = True
    spec["shaft_in_pillow_blocks"]["pulley"]["hub_length"] = float("nan")
    report = audit_assembly_spec(spec)
    assert not report.passed
    invalid_subjects = {f.subject for f in report.errors if f.code == "SCHEMA_INVALID_NUMBER"}
    assert "shaft.end_chamfer" in invalid_subjects
    assert "pulley.hub_length" in invalid_subjects


def test_pillow_blocks_missing_optional_sections_logged_in_checks_skipped() -> None:
    spec = load_spec(PILLOW_SPEC)
    del spec["shaft_in_pillow_blocks"]["pulley"]
    del spec["shaft_in_pillow_blocks"]["bench"]
    report = audit_assembly_spec(spec)
    skipped_codes = {s.code for s in report.checks_skipped}
    assert "PULLEY_FIT" in skipped_codes
    assert "BENCH_FASTENERS" in skipped_codes


def test_parameterized_config_changes_warning_threshold() -> None:
    spec = load_spec(PILLOW_SPEC)
    # Default clearance is 0.2 mm (20.2 - 20.0); tightening threshold to 0.1 mm triggers warning
    strict_cfg = AssemblySanityConfig(max_plain_journal_clearance_mm=0.1)
    report = audit_assembly_spec(spec, config=strict_cfg)
    assert report.passed
    assert not report.passed_strict()
    assert any(f.code == "SHAFT_BORE_EXCESSIVE_CLEARANCE" for f in report.warnings)


def test_unsupported_family_returns_error() -> None:
    spec = {"part": {"name": "cooler", "family": "kerosene_cooler"}}
    report = audit_assembly_spec(spec)
    assert not report.passed
    assert any(f.code == "UNSUPPORTED_ASSEMBLY_FAMILY" for f in report.errors)


# ---------------------------------------------------------------------------
# CLI smoke tests
# ---------------------------------------------------------------------------


def test_cli_json_output_and_exit_code() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "validators.common.assembly_sanity", str(FLANGE_SPEC), "--strict", "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["passed"] is True
    assert payload["passed_strict"] is True
    assert payload["family"] == "assembly"
    assert payload["counts"]["error"] == 0
