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
def test_generated_step_matches_spec(tmp_path: Path, spec_path: Path, capsys: pytest.CaptureFixture[str]):
    step_path = tmp_path / f"{spec_path.stem}.step"
    generate_step(spec_path, step_path)

    errors = validate_step(spec_path, step_path)
    report = measure_step(spec_path, step_path)

    assert errors == []
    assert report["solid_count"] == 1
    assert report["is_valid"] is True
    assert abs(report["volume_mm3"] - expected_volume_mm3(load_spec(spec_path))) <= VOLUME_TOL_MM3
    assert abs(report["volume_mm3"] - report["expected_volume_mm3"]) <= VOLUME_TOL_MM3
    printed = capsys.readouterr().out
    assert "front and back faces" in printed
    assert "self-intersection" in printed
    assert "not a production release" in printed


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
    assert walls["front_mm"] == pytest.approx(spec["enclosure"]["wall_thickness"], abs=LINEAR_TOL_MM)
    assert walls["back_mm"] == pytest.approx(spec["enclosure"]["wall_thickness"], abs=LINEAR_TOL_MM)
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


def test_cavity_shifted_in_y_fails_when_volume_matches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import cadquery.scripts.enclosure as enclosure

    original = enclosure._placed_profile
    outer_width = load_spec(HOUSING_V1)["enclosure"]["outer_width"]

    def shift_inner(width, height, radius, center_x, center_y):
        if width < outer_width:
            center_y += 1.0
        return original(width, height, radius, center_x, center_y)

    monkeypatch.setattr(enclosure, "_placed_profile", shift_inner)
    step_path = tmp_path / "shifted.step"
    generate_step(HOUSING_V1, step_path)
    report = measure_step(HOUSING_V1, step_path)

    assert abs(report["volume_mm3"] - report["expected_volume_mm3"]) <= VOLUME_TOL_MM3
    assert report["errors"]
    assert any("front" in error or "back" in error for error in report["errors"])


def test_stl_vertex_outside_the_step_box_fails(tmp_path: Path):
    from cadquery.scripts.generate_step import STL_LINEAR_TOLERANCE_MM
    from validators.step.check_stl import check_stl_vertex_box

    step_path = tmp_path / "housing_v1.step"
    stl_path = tmp_path / "housing_v1.stl"
    generate_step(HOUSING_V1, step_path, stl_path)

    assert check_stl_vertex_box(step_path, stl_path, STL_LINEAR_TOLERANCE_MM) == []

    stl_path.write_text(
        "solid outside\n"
        "facet normal 0 0 1\n"
        " outer loop\n"
        "  vertex 1000 0 0\n"
        "  vertex 1001 0 0\n"
        "  vertex 1000 1 0\n"
        " endloop\n"
        "endfacet\n"
        "endsolid outside\n",
        encoding="utf-8",
    )
    errors = check_stl_vertex_box(step_path, stl_path, STL_LINEAR_TOLERANCE_MM)
    assert errors
    assert any("outside" in error for error in errors)
    assert not any("volume" in error for error in errors)


def test_measurements_record_stl_chord_tolerances():
    import json

    measurements = json.loads((REPO_ROOT / "portfolio/measurements.json").read_text(encoding="utf-8"))
    keys = list(measurements)
    volume_at = keys.index("volume_tolerance_mm3")
    assert keys[volume_at + 1] == "stl_linear_tolerance_mm"
    assert keys[volume_at + 2] == "stl_angular_tolerance"
    assert measurements["stl_linear_tolerance_mm"] == 0.05
    assert measurements["stl_angular_tolerance"] == 0.2
    walls = measurements["parts"]["housing_v1"]["wall_thickness_mm"]
    assert walls["front_mm"] == pytest.approx(3.0)
    assert walls["back_mm"] == pytest.approx(3.0)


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
