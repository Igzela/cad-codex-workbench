from pathlib import Path

import pytest

from cadquery.scripts.enclosure import build_enclosure, expected_volume_mm3
from cadquery.scripts.generate_step import generate_step
from validators.common.spec_loader import load_spec
from validators.step.check_step import (
    DIAMETER_TOL_MM,
    LINEAR_TOL_MM,
    VOLUME_TOL_MM3,
    measure_step,
    validate_step,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
HOUSING_V1 = REPO_ROOT / "specs/examples/housing_v1.yaml"
HOUSING_V2 = REPO_ROOT / "specs/examples/housing_v2.yaml"
PORTFOLIO_V1 = REPO_ROOT / "portfolio/housing_v1.step"
PORTFOLIO_V2 = REPO_ROOT / "portfolio/housing_v2.step"


@pytest.mark.parametrize("spec_path", [HOUSING_V1, HOUSING_V2])
def test_generated_step_matches_spec(tmp_path: Path, spec_path: Path):
    step_path = tmp_path / f"{spec_path.stem}.step"
    generate_step(spec_path, step_path)

    errors = validate_step(spec_path, step_path)
    report = measure_step(spec_path, step_path)

    assert errors == []
    assert report["solid_count"] == 1
    assert report["is_valid"] is True
    assert abs(report["volume_mm3"] - expected_volume_mm3(load_spec(spec_path))) <= VOLUME_TOL_MM3
    assert abs(report["volume_mm3"] - report["expected_volume_mm3"]) <= VOLUME_TOL_MM3


def test_housing_v1_reported_dimensions():
    spec = load_spec(HOUSING_V1)
    report = measure_step(HOUSING_V1, PORTFOLIO_V1)

    assert report["errors"] == []
    size = report["bounding_box_mm"]["size"]
    assert size == pytest.approx(
        [
            spec["enclosure"]["outer_width"],
            spec["enclosure"]["outer_height"],
            spec["enclosure"]["outer_depth"],
        ],
        abs=LINEAR_TOL_MM,
    )
    walls = report["wall_thickness_mm"]
    assert walls["left_mm"] == pytest.approx(spec["enclosure"]["wall_thickness"], abs=LINEAR_TOL_MM)
    assert walls["right_mm"] == pytest.approx(spec["enclosure"]["wall_thickness"], abs=LINEAR_TOL_MM)
    assert walls["floor_mm"] == pytest.approx(spec["enclosure"]["wall_thickness"], abs=LINEAR_TOL_MM)

    holes = {hole["id"]: hole for hole in report["cable_gland_holes"]}
    assert holes["left_power"]["measured_diameter_mm"] == pytest.approx(12.0, abs=DIAMETER_TOL_MM)
    assert holes["right_signal"]["measured_diameter_mm"] == pytest.approx(10.0, abs=DIAMETER_TOL_MM)
    assert holes["left_power"]["axis_point_mm"][1] == pytest.approx(40.0, abs=LINEAR_TOL_MM)
    assert holes["left_power"]["axis_point_mm"][2] == pytest.approx(17.5, abs=LINEAR_TOL_MM)
    assert holes["right_signal"]["axis_point_mm"][1] == pytest.approx(40.0, abs=LINEAR_TOL_MM)
    assert holes["right_signal"]["axis_point_mm"][2] == pytest.approx(17.5, abs=LINEAR_TOL_MM)

    standoffs = spec["pcb"]["standoffs"]
    assert len(report["standoffs"]) == 4
    for measured, position in zip(report["standoffs"], standoffs["positions"], strict=True):
        assert measured["boss_found"] is True
        assert measured["pilot_found"] is True
        assert measured["position_mm"] == pytest.approx(position, abs=LINEAR_TOL_MM)
        assert measured["top_z_mm"] == pytest.approx(
            spec["enclosure"]["wall_thickness"] + standoffs["height"], abs=LINEAR_TOL_MM
        )
        assert measured["pilot_bottom_z_mm"] == pytest.approx(
            spec["enclosure"]["wall_thickness"] + standoffs["height"] - standoffs["hole_depth"],
            abs=LINEAR_TOL_MM,
        )


def test_portfolio_step_matches_fresh_build(tmp_path: Path):
    fresh = tmp_path / "housing_v1.step"
    generate_step(HOUSING_V1, fresh)
    committed = measure_step(HOUSING_V1, PORTFOLIO_V1)
    rebuilt = measure_step(HOUSING_V1, fresh)
    assert committed["errors"] == []
    assert rebuilt["errors"] == []
    assert committed["volume_mm3"] == pytest.approx(rebuilt["volume_mm3"], abs=VOLUME_TOL_MM3)
    assert measure_step(HOUSING_V2, PORTFOLIO_V2)["errors"] == []


def test_front_cable_hole_uses_y_axis():
    spec = load_spec(HOUSING_V1)
    spec["cable_gland_holes"] = [
        {
            "id": "front_gland",
            "center": [60.0, 0.0],
            "z": 17.5,
            "diameter": 8.0,
            "side": "front",
        }
    ]
    solid = build_enclosure(spec)
    from build123d import GeomType

    matches = []
    for face in solid.faces().filter_by(GeomType.CYLINDER):
        axis = face.axis_of_rotation
        if abs(face.radius - 4.0) > 0.01:
            continue
        if abs(axis.direction.Y) < 0.99:
            continue
        if abs(axis.position.X - 60.0) > LINEAR_TOL_MM:
            continue
        if abs(axis.position.Z - 17.5) > LINEAR_TOL_MM:
            continue
        matches.append(face)
    assert matches


def test_readme_quotes_measured_volume():
    import json

    measurements = json.loads((REPO_ROOT / "portfolio/measurements.json").read_text(encoding="utf-8"))
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    volume = measurements["parts"]["housing_v1"]["volume_mm3_display"]
    bbox = measurements["parts"]["housing_v1"]["bounding_box_size_display"]
    summary = json.loads((REPO_ROOT / "portfolio/mcp_summary.json").read_text(encoding="utf-8"))
    assert volume in readme
    assert bbox in readme
    assert measurements["build123d"] in readme
    assert measurements["vtk"] in readme
    assert str(summary["measure_volume_mm3"]) in readme
    assert str(summary["center_of_mass_mm"]["x"]) in readme


def test_portfolio_pngs_are_real_images():
    names = [
        "housing_v1_iso.png",
        "housing_v1_front.png",
        "housing_v1_top.png",
        "housing_v1_section.png",
        "housing_v2_iso.png",
        "comparison_v1_v2.png",
    ]
    for name in names:
        path = REPO_ROOT / "portfolio" / name
        data = path.read_bytes()
        assert data.startswith(b"\x89PNG\r\n\x1a\n")
        assert len(data) > 10_000
