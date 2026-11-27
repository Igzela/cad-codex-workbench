"""Generate each benchmark spec, then check the geometry against its fields."""

from __future__ import annotations

import math
from pathlib import Path

import ezdxf
import pytest
import yaml

from autocad.scripts.generate_dxf import generate_dxf
from autocad.validators.check_dxf import validate_dxf
from cadquery.scripts.circular_plate import expected_area_mm2 as plate_area
from cadquery.scripts.circular_plate import expected_volume_mm3 as plate_volume
from cadquery.scripts.coaxial_shaft import expected_volume_mm3 as shaft_volume
from cadquery.scripts.generate_step import generate_step
from cadquery.scripts.inside_corner_bracket import expected_volume_mm3 as bracket_volume
from cadquery.scripts.rectangular_plate import expected_area_mm2 as profile_area
from cadquery.scripts.rectangular_plate import expected_volume_mm3 as profile_volume
from validators.common.spec_loader import load_spec
from validators.step.check_step import validate_step


REPO_ROOT = Path(__file__).resolve().parents[1]
SPECS = REPO_ROOT / "specs" / "benchmark"
STEP_CASES = ["bc-01", "bc-02", "bc-04", "bc-05", "bc-06", "bc-07", "bc-08"]
DXF_CASES = ["bc-01", "bc-03", "bc-04", "bc-06", "bc-07"]
ORACLE_KEYS = {"area", "volume", "bounding_box", "bbox"}


def _spec(case: str) -> Path:
    return SPECS / f"{case}.yaml"


def _walk_keys(value, found: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            found.add(str(key))
            _walk_keys(item, found)
    elif isinstance(value, list):
        for item in value:
            _walk_keys(item, found)


@pytest.mark.parametrize("case", [f"bc-0{index}" for index in range(1, 9)])
def test_benchmark_yaml_has_construction_fields_only(case: str):
    text = _spec(case).read_text(encoding="utf-8")
    loaded = yaml.safe_load(text)
    keys: set[str] = set()
    _walk_keys(loaded, keys)
    assert ORACLE_KEYS.isdisjoint(keys)
    assert "455.14" not in text
    assert "9511" not in text
    assert load_spec(_spec(case))["part"]["unit"] == "mm"


@pytest.mark.parametrize("case", STEP_CASES)
def test_step_geometry_matches_spec(tmp_path: Path, case: str, capsys: pytest.CaptureFixture[str]):
    spec_path = _spec(case)
    step_path = tmp_path / f"{case}.step"

    generate_step(spec_path, step_path)
    errors = validate_step(spec_path, step_path)

    assert step_path.exists()
    assert errors == []
    report = capsys.readouterr().out
    assert f"spec: {spec_path}" in report
    assert "tolerance:" in report
    assert "checks run:" in report
    assert "not a production release" in report
    assert "threads" in report


@pytest.mark.parametrize("case", DXF_CASES)
def test_dxf_geometry_matches_spec(tmp_path: Path, case: str, capsys: pytest.CaptureFixture[str]):
    spec_path = _spec(case)
    dxf_path = tmp_path / f"{case}.dxf"

    generate_dxf(spec_path, dxf_path)
    errors = validate_dxf(spec_path, dxf_path)

    assert errors == []
    document = ezdxf.readfile(dxf_path)
    names = {layer.dxf.name for layer in document.layers}
    assert int(document.header["$INSUNITS"]) == 4
    assert {"WALL", "PCB", "STANDOFFS"}.isdisjoint(names)
    report = capsys.readouterr().out
    assert f"spec: {spec_path}" in report
    assert "tolerance:" in report
    assert "checks run:" in report


def test_board_outline_is_dxf_only(tmp_path: Path):
    spec_path = _spec("bc-03")
    step_path = tmp_path / "bc-03.step"

    with pytest.raises(ValueError, match="DXF only"):
        generate_step(spec_path, step_path)
    assert not step_path.exists()
    errors = validate_step(spec_path, step_path)
    assert errors
    assert any("DXF only" in error for error in errors)


def test_dxf_nonfinite_hole_diameter_and_area_fail(tmp_path: Path):
    spec = _spec("bc-03")
    artifact = tmp_path / "board.dxf"
    generate_dxf(spec, artifact)
    doc = ezdxf.readfile(artifact)
    circle = next(iter(doc.modelspace().query('CIRCLE[layer=="HOLES"]')))
    circle.dxf.unprotected_set("radius", math.nan)
    doc.saveas(artifact)
    assert math.isnan(ezdxf.readfile(artifact).entitydb[circle.dxf.handle].dxf.radius)
    issues = validate_dxf(spec, artifact)
    assert any("diameter" in error and "measured nan" in error for error in issues)
    assert any("net area" in error and "measured nan" in error for error in issues)


@pytest.mark.parametrize("placement", ["mirrored", "equivalent_ocs", "tilted", "off_plane"])
def test_dxf_hole_is_measured_in_the_world_xy_plane(tmp_path: Path, placement):
    spec = _spec("bc-03")
    artifact = tmp_path / "board.dxf"
    generate_dxf(spec, artifact)
    doc = ezdxf.readfile(artifact)
    circle = next(iter(doc.modelspace().query('CIRCLE[layer=="HOLES"]')))
    center = circle.dxf.center
    if placement in ("mirrored", "equivalent_ocs"):
        circle.dxf.extrusion = (0, 0, -1)
        if placement == "equivalent_ocs":
            circle.dxf.center = (-center.x, center.y, center.z)
    elif placement == "tilted":
        circle.dxf.extrusion = (0, 1, 1)
    else:
        circle.dxf.center = (center.x, center.y, 1)
    doc.saveas(artifact)
    issues = validate_dxf(spec, artifact)
    if placement == "equivalent_ocs":
        assert issues == []
    elif placement == "mirrored":
        assert any("center x" in error for error in issues), issues
    else:
        assert any("world XY plane" in error for error in issues), issues


def test_shaft_has_no_dxf(tmp_path: Path):
    with pytest.raises(ValueError, match="no DXF"):
        generate_dxf(_spec("bc-02"), tmp_path / "bc-02.dxf")


def test_loader_error_names_washer_before_a_file_is_written(tmp_path: Path):
    spec_path = tmp_path / "washer.yaml"
    spec_path.write_text("part:\n  name: trial\n  unit: mm\n  family: washer\n", encoding="utf-8")
    step_path = tmp_path / "washer.step"

    with pytest.raises(ValueError, match="washer"):
        generate_step(spec_path, step_path)

    assert not step_path.exists()


def test_circular_plate_checker_rejects_an_enclosure_layer(tmp_path: Path):
    spec_path = _spec("bc-01")
    dxf_path = tmp_path / "bc-01.dxf"
    generate_dxf(spec_path, dxf_path)
    document = ezdxf.readfile(dxf_path)
    document.layers.add("WALL")
    document.saveas(dxf_path)

    errors = validate_dxf(spec_path, dxf_path)

    assert any("WALL" in error for error in errors)


def test_rectangular_plate_with_thickness_has_step_volume(tmp_path: Path):
    spec_path = tmp_path / "plate.yaml"
    spec_path.write_text(
        """
part:
  name: thick_plate
  unit: mm
  family: rectangular_plate
rectangular_plate:
  width: 40.0
  height: 20.0
  corner_radius: 2.0
  thickness: 3.0
  holes:
    - center: [10.0, 10.0]
      diameter: 4.0
""".strip()
        + "\n",
        encoding="utf-8",
    )
    step_path = tmp_path / "plate.step"
    dxf_path = tmp_path / "plate.dxf"

    generate_dxf(spec_path, dxf_path)
    generate_step(spec_path, step_path)

    assert validate_dxf(spec_path, dxf_path) == []
    assert validate_step(spec_path, step_path) == []
    assert profile_volume(load_spec(spec_path)) == pytest.approx(profile_area(load_spec(spec_path)) * 3.0)

    moved_spec = tmp_path / "moved.yaml"
    moved_spec.write_text(
        spec_path.read_text(encoding="utf-8").replace("[10.0, 10.0]", "[11.0, 10.0]"),
        encoding="utf-8",
    )
    moved_step = tmp_path / "moved.step"
    generate_step(moved_spec, moved_step)
    from build123d import import_step

    moved_solid = list(import_step(moved_step).solids())[0]
    assert abs(float(moved_solid.volume) - profile_volume(load_spec(spec_path))) <= 0.5
    moved_errors = validate_step(spec_path, moved_step)
    assert moved_errors
    assert any("hole" in error for error in moved_errors)


def test_published_volumes_match_the_construction_formulas():
    washer = plate_volume(load_spec(_spec("bc-01")))
    assert washer == pytest.approx(math.pi / 4.0 * (20.0**2 - 10.5**2) * 2.0)
    assert washer == pytest.approx(455.14, abs=0.5)

    blank = plate_volume(load_spec(_spec("bc-06")))
    assert blank == pytest.approx(math.pi / 4.0 * (165.0**2 - 4.0 * 18.0**2) * 18.0)
    assert blank == pytest.approx(366562.6, abs=5.0)
    assert plate_area(load_spec(_spec("bc-06"))) == pytest.approx(blank / 18.0)

    bored = plate_volume(load_spec(_spec("bc-07")))
    assert bored == pytest.approx(math.pi / 4.0 * 19.0 * (165.0**2 - 61.5**2 - 4.0 * 18.0**2))
    assert bored == pytest.approx(330486.3, abs=5.0)

    pin = shaft_volume(load_spec(_spec("bc-02")))
    assert pin == pytest.approx(math.pi / 4.0 * 6.0**2 * 30.0)
    assert pin == pytest.approx(848.23, abs=0.5)

    shoulder = shaft_volume(load_spec(_spec("bc-08")))
    assert shoulder == pytest.approx(math.pi / 4.0 * (16.0**2 * 7.0 + 10.0**2 * 20.0 + 8.0**2 * 13.25))
    assert shoulder == pytest.approx(3644.25, abs=0.5)

    clevis = shaft_volume(load_spec(_spec("bc-05")))
    assert clevis == pytest.approx(4080.09, abs=1.0)

    board = profile_area(load_spec(_spec("bc-03")))
    corner = 3.0
    formula = 85.0 * 56.0 - 4.0 * (corner**2 - math.pi * corner**2 / 4.0) - 4.0 * math.pi * 1.35**2
    assert board == pytest.approx(formula)
    assert board == pytest.approx(4729.37, abs=1.0)

    bracket = bracket_volume(load_spec(_spec("bc-04")))
    width, thickness, leg, diameter = 22.225, 4.7752, 50.8, 7.1374
    analytic = width * thickness * (2.0 * leg - thickness) - 4.0 * math.pi * (diameter / 2.0) ** 2 * thickness
    assert bracket == pytest.approx(analytic)
    assert bracket == pytest.approx(9511.7, abs=5.0)
