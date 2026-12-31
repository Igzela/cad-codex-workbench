"""Unit and live-spec tests for pre-generation engineering sanity checks."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from validators.common.engineering_sanity import audit_spec_sanity


REPO_ROOT = Path(__file__).resolve().parents[1]
COOLER_SPEC = REPO_ROOT / "specs/assemblies/kerosene_cooler.yaml"
COOLER_SMALL_SPEC = REPO_ROOT / "specs/assemblies/kerosene_cooler_small.yaml"


def _write_clean_cooler_spec(path: Path) -> Path:
    """Create a physically clean, standard-compliant BEM800-class cooler spec."""
    spec = {
        "part": {
            "name": "bem800_clean",
            "family": "kerosene_cooler",
            "unit": "mm",
        },
        "kerosene_cooler": {
            "mechanical": {
                "shell_id": 800,
                "shell_wall": 10,
                "tube_od": 25,
                "tube_wall": 2.5,
                "tube_length": 4500,
                "tube_count": 388,
                "tube_pitch": 32,
                "tube_passes": 4,
                "tube_sheet_thickness": 38,
                "hole_clearance": 0.4,
                "baffle_count": 13,
                "baffle_thickness": 6,
                "baffle_clearance": 2,
                "channel_length": 300,
                "cover_thickness": 24,
                "divider_thickness": 10,
                "flange_od": 960,
                "flange_thickness": 40,
                "nozzle_od": 159,
                "nozzle_wall": 6,
                "nozzle_length": 160,
                "support_height": 260,
                "support_width": 200,
                "flange_bolt_count": 28,
                "flange_bolt_circle": 900,
                "flange_bolt_hole": 23,
            },
            "process": {
                "kerosene_kg_s": 6.9444,
                "kerosene_in_c": 140,
                "kerosene_out_c": 40,
                "water_kg_s": 36.23,
                "water_in_c": 30,
                "water_out_c": 40,
                "water_cp_kj_kg_k": 4.18,
                "nominal_area_m2": 136,
                "shell_pressure_mpa": 0.4,
                "tube_pressure_mpa": 0.3,
                "annual_tonnes": 198000,
            },
        },
    }
    path.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    return path


def test_clean_standard_cooler_spec_passes_strict(tmp_path: Path):
    spec_path = _write_clean_cooler_spec(tmp_path / "clean.yaml")

    report = audit_spec_sanity(spec_path)

    assert report["passed"] is True
    assert report["strict_passed"] is True
    assert report["error_count"] == 0
    assert report["warning_count"] == 0
    assert report["advisory_count"] == 0
    assert report["checks_skipped"] == []


def test_detects_bottom_nozzle_ground_collision_and_thin_flange_rim(tmp_path: Path):
    spec_path = _write_clean_cooler_spec(tmp_path / "bad_geom.yaml")
    data = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    data["kerosene_cooler"]["mechanical"]["support_height"] = 160  # == nozzle_length -> 0 mm clearance
    data["kerosene_cooler"]["mechanical"]["flange_od"] = 935  # outer rim = (935-900)/2 - 11.5 = 6 mm
    spec_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    report = audit_spec_sanity(spec_path)
    codes = {f["code"] for f in report["findings"]}

    assert report["passed"] is False
    assert "BOTTOM_NOZZLE_GROUND_CLEARANCE" in codes
    assert "FLANGE_BOLT_RIM_TOO_THIN" in codes


def test_detects_gbt151_pitch_violation_and_thermal_temperature_cross(tmp_path: Path):
    spec_path = _write_clean_cooler_spec(tmp_path / "bad_code.yaml")
    data = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    data["kerosene_cooler"]["mechanical"]["tube_pitch"] = 29  # 29/25 = 1.16 < 1.25
    data["kerosene_cooler"]["process"]["kerosene_out_c"] = 25  # below water_in_c (30 C)
    spec_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    report = audit_spec_sanity(spec_path)
    codes = {f["code"] for f in report["findings"]}

    assert report["passed"] is False
    assert "TUBE_PITCH_BELOW_GBT151_MIN" in codes
    assert "THERMAL_TEMPERATURE_CROSS" in codes


def test_nonstandard_dimensions_stay_advisory_and_never_fail_default(tmp_path: Path):
    spec_path = _write_clean_cooler_spec(tmp_path / "custom_dn.yaml")
    data = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    data["kerosene_cooler"]["mechanical"]["shell_id"] = 850
    data["kerosene_cooler"]["mechanical"]["flange_bolt_circle"] = 940
    data["kerosene_cooler"]["mechanical"]["flange_od"] = 1000
    data["kerosene_cooler"]["mechanical"]["nozzle_od"] = 100
    spec_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    report = audit_spec_sanity(spec_path)
    advisories = {f["code"] for f in report["findings"] if f["severity"] == "advisory"}

    assert report["passed"] is True
    assert report["strict_passed"] is True
    assert {"NONSTANDARD_SHELL_ID", "NONSTANDARD_NOZZLE_OD"}.issubset(advisories)


def test_live_repo_cooler_specs_pass_strict_and_legacy_dn850_defects_caught(tmp_path: Path):
    # Upgraded BEM800 live spec passes strict with zero errors, warnings, or advisories
    full_report = audit_spec_sanity(COOLER_SPEC)
    assert full_report["passed"] is True
    assert full_report["strict_passed"] is True
    assert full_report["error_count"] == 0
    assert full_report["warning_count"] == 0
    assert full_report["advisory_count"] == 0

    # Preserve regression coverage for the retired defective DN850 demo spec
    legacy_spec = tmp_path / "legacy_dn850.yaml"
    legacy_spec.write_text(
        yaml.safe_dump(
            {
                "part": {"name": "legacy_dn850", "family": "kerosene_cooler", "unit": "mm"},
                "kerosene_cooler": {
                    "mechanical": {
                        "shell_id": 850,
                        "shell_wall": 12,
                        "tube_od": 25,
                        "tube_wall": 2,
                        "tube_length": 9000,
                        "tube_count": 220,
                        "tube_pitch": 38,
                        "tube_passes": 2,
                        "tube_sheet_thickness": 40,
                        "hole_clearance": 0.5,
                        "baffle_count": 12,
                        "baffle_thickness": 8,
                        "baffle_clearance": 2,
                        "channel_length": 200,
                        "cover_thickness": 24,
                        "divider_thickness": 10,
                        "flange_od": 970,
                        "flange_thickness": 25,
                        "nozzle_od": 100,
                        "nozzle_wall": 6,
                        "nozzle_length": 120,
                        "support_height": 120,
                        "support_width": 100,
                        "flange_bolt_count": 32,
                        "flange_bolt_circle": 930,
                        "flange_bolt_hole": 22,
                    },
                    "process": {
                        "kerosene_kg_s": 6.9444,
                        "kerosene_in_c": 140,
                        "kerosene_out_c": 40,
                        "water_kg_s": 36.23,
                        "water_in_c": 30,
                        "water_out_c": 40,
                        "water_cp_kj_kg_k": 4.18,
                        "nominal_area_m2": 155,
                        "shell_pressure_mpa": 0.2,
                        "tube_pressure_mpa": 0.3,
                        "annual_tonnes": 198000,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    legacy_report = audit_spec_sanity(legacy_spec)
    legacy_codes = {f["code"] for f in legacy_report["findings"]}
    assert legacy_report["passed"] is False
    assert "BOTTOM_NOZZLE_GROUND_CLEARANCE" in legacy_codes
    assert "FLANGE_BOLT_RIM_TOO_THIN" in legacy_codes
    assert "NONSTANDARD_SHELL_ID" in legacy_codes
    assert "NONSTANDARD_NOZZLE_OD" in legacy_codes

    # Small spec omits flange_bolt_* fields -> must explicitly report skipped check rather than silent pass
    small_report = audit_spec_sanity(COOLER_SMALL_SPEC)
    assert any("flange_bolt_ligament" in s for s in small_report["checks_skipped"])


def test_cli_json_output_and_exit_codes(tmp_path: Path):
    clean_spec = _write_clean_cooler_spec(tmp_path / "cli_clean.yaml")
    proc = subprocess.run(
        [sys.executable, "-m", "validators.common.engineering_sanity", str(clean_spec), "--strict", "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["strict_passed"] is True
    assert payload["metrics"]["bottom_nozzle_ground_clearance_mm"] == 100.0
