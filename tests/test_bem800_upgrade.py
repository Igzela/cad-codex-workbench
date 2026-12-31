"""End-to-end verification tests for frozen BEM800-0.4/0.3-136-4.5/25-4I 3D & GB/T 2D suite."""

from __future__ import annotations

from collections import Counter
import math
from pathlib import Path

import pytest

from autocad.scripts.bem800_gbt_drawing import generate_bem800_gbt_suite
from cadquery.scripts.drawing_geometry import verify_step_brep_integrity
from cadquery.scripts.kerosene_cooler import (
    build_kerosene_cooler,
    overall_axial_length,
    parameters,
    tube_pass_assignments,
)
from validators.common.dxf_diff_lint import lint_dxf
from validators.common.dxf_sheet_qa import audit_dxf_sheets
from validators.common.spec_loader import load_spec
from validators.kerosene_cooler import measure_cooler

ROOT = Path(__file__).resolve().parents[1]
BEM_SPEC = ROOT / "specs/assemblies/kerosene_cooler.yaml"


def test_bem800_392_tube_four_pass_symmetry():
    spec = load_spec(BEM_SPEC)
    p = parameters(spec)
    assigns = tube_pass_assignments(p)
    assert len(assigns) == 392
    counts = Counter(pg for _, _, pg in assigns)
    assert dict(counts) == {1: 98, 2: 98, 3: 98, 4: 98}
    r_max = max(math.hypot(x, y) for x, y, _ in assigns)
    assert r_max == pytest.approx(346.133, abs=0.05)
    # Shell ID/2 = 400; radial clearance to outermost tube OD (r_max + 12.5) ~ 41.37 mm
    assert 400.0 - (r_max + 12.5) == pytest.approx(41.37, abs=0.05)
    assert overall_axial_length(p) == pytest.approx(5710.0, abs=0.1)


def test_bem800_step_brep_zero_interference_and_mass(tmp_path: Path):
    from build123d import export_step, import_step

    spec = load_spec(BEM_SPEC)
    comp = build_kerosene_cooler(spec)
    step_path = tmp_path / "bem800.step"
    export_step(comp, step_path)

    imported = import_step(step_path)
    integrity = verify_step_brep_integrity(step_path, shape=imported)
    assert integrity["passed"] is True, integrity
    assert integrity["all_valid"] is True
    assert integrity["closed_shells"] is True
    assert integrity["stray_faces"] == 0
    assert integrity["solids_count"] == 635

    report = measure_cooler(BEM_SPEC, step_path, shape=imported)
    assert report["errors"] == [], report["errors"]
    assert report["clashes"] == []
    assert report["interference_volume_mm3"] == 0.0
    assert report["tube_count"] == 392
    assert report["header_flow_regions"]["front_count"] == 3
    assert report["header_flow_regions"]["rear_count"] == 2
    assert report["header_flow_regions"]["front_ports_separated"] is True
    assert report["header_flow_regions"]["rear_ports_connected"] is True
    assert report["header_flow_regions"]["front_head_count"] == 3
    assert report["header_flow_regions"]["rear_head_count"] == 2
    assert report["header_flow_regions"]["front_head_separated"] is True
    assert report["header_flow_regions"]["rear_head_connected"] is True
    assert len(report["nozzle_baffle_clearance_mm"]) == 4
    assert all(v > 0.0 for v in report["nozzle_baffle_clearance_mm"].values())
    # Within ±5% of 4517.4 kg analytical & 4653.7 kg prototype CAD mass
    assert 4291.5 <= report["steel_mass_kg"] <= 4886.4


def test_bem800_gbt_four_sheet_suite_passes_r01_and_r07(tmp_path: Path):
    summary = generate_bem800_gbt_suite(BEM_SPEC, tmp_path / "gbt", render_3d=False)
    assert summary["total_a0_equivalent"] == 2.5
    assert len(summary["sheets"]) == 4

    for sh in summary["sheets"]:
        dxf = Path(sh["dxf"])
        pdf = Path(sh["pdf"])
        assert dxf.exists()
        assert pdf.exists() and pdf.stat().st_size > 1000

        qa = audit_dxf_sheets(dxf, profile="gbt")
        assert qa["error_count"] == 0, (sh["sheet"], qa)
        assert qa["warning_count"] == 0, (sh["sheet"], qa)

        lint = lint_dxf(dxf)
        assert lint.conforms is True, (sh["sheet"], lint.to_dict())
        assert lint.error_count == 0, (sh["sheet"], lint.to_dict())
        assert lint.warning_count == 0, (sh["sheet"], lint.to_dict())
