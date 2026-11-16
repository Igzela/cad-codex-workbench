"""Assembly poses, clashes, and fastener arithmetic. The generator runs first."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from cadquery.scripts.assembly import generate_assembly, parse_assembly
from validators.assembly_checks import SPEC_PATH, validate_assembly
from validators.common.iso273 import clearance_diameter_mm
from validators.step.check_step import validate_step


def _write(tmp_path: Path, spec: dict) -> Path:
    path = tmp_path / "assembly.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    return path


def _plate(name: str, translate, thickness: float, diameter: float = 30.0, **extra) -> dict:
    block = {"outside_diameter": diameter, "thickness": thickness}
    block.update(extra)
    return {
        "name": name,
        "family": "circular_plate",
        "pose": {"translate": list(translate)},
        "circular_plate": block,
    }


def _assembly(parts: list[dict], **extra) -> dict:
    body = {"grounded": parts[0]["name"], "parts": parts}
    body.update(extra)
    return {
        "part": {"name": "trial", "unit": "mm", "family": "assembly"},
        "assembly": body,
    }


def test_iso273_published_rows():
    assert clearance_diameter_mm("M10", "fine") == 10.5
    assert clearance_diameter_mm("M10", "medium") == 11.0
    assert clearance_diameter_mm("M10", "coarse") == 12.0
    assert clearance_diameter_mm("M3", "medium") == 3.4
    assert clearance_diameter_mm("m16", "medium") == 17.5
    with pytest.raises(ValueError, match="M9"):
        clearance_diameter_mm("M9", "medium")


def test_closure_matches_poses_without_a_fastener_stack(tmp_path: Path, capsys):
    step_path = tmp_path / "dn50_pn16_flange_closure.step"
    generate_assembly(SPEC_PATH, step_path)

    errors = validate_assembly(SPEC_PATH, step_path)

    assert errors == []
    report = capsys.readouterr().out
    assert f"spec: {SPEC_PATH}" in report
    assert "tolerance:" in report
    assert "±0.05 mm" in report
    assert "checks run:" in report
    assert "coincident axes" in report
    assert "face gap" in report
    assert "contact, overlap boolean was not run" in report
    assert "blank_flange and plate_flange: boxes do not meet" in report
    assert "not expressed" in report
    assert "ISO 273: not applied" in report
    assert "not STEP product names" not in report
    assert "result: pass" in report
    assert "not a production release" in report
    assert "constraint solver" in report


def test_check_step_runs_the_assembly_checks_and_the_oracle(tmp_path: Path):
    step_path = tmp_path / "dn50_pn16_flange_closure.step"
    generate_assembly(SPEC_PATH, step_path)

    assert validate_step(SPEC_PATH, step_path) == []


def test_resized_blank_fails_the_stated_face_gap(tmp_path: Path):
    spec = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    spec["assembly"]["parts"][0]["circular_plate"]["thickness"] = 20.0
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "resized.step"
    generate_assembly(spec_path, step_path)

    errors = validate_assembly(spec_path, step_path)

    assert any(error.startswith("face gap blank_flange.positive_face") for error in errors)
    assert not any(error.startswith("overlap ") for error in errors)


def test_shifted_gasket_fails_coincident_axes(tmp_path: Path):
    spec = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    spec["assembly"]["parts"][1]["pose"]["translate"] = [1.0, 0.0, 19.0]
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "shifted.step"
    generate_assembly(spec_path, step_path)

    errors = validate_assembly(spec_path, step_path)

    assert any("coincident axes" in error and "distance" in error for error in errors)


def test_unmarked_overlap_names_both_instances(tmp_path: Path):
    spec = _assembly([
        _plate("left", (0, 0, 0), 10),
        _plate("right", (0, 0, 0), 10),
    ])
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "clash.step"
    generate_assembly(spec_path, step_path)

    errors = validate_assembly(spec_path, step_path)

    overlap = [error for error in errors if error.startswith("overlap ")]
    assert len(overlap) == 1
    assert "left" in overlap[0] and "right" in overlap[0]
    assert "mm^3" in overlap[0]


def test_named_contact_is_not_a_clash(tmp_path: Path):
    spec = _assembly(
        [_plate("left", (0, 0, 0), 10), _plate("right", (0, 0, 0), 10)],
        contacts=[["left", "right"]],
    )
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "contact.step"
    generate_assembly(spec_path, step_path)

    assert validate_assembly(spec_path, step_path) == []


def test_required_gap_fails_only_when_the_boxes_are_close(tmp_path: Path, capsys):
    close = _assembly(
        [_plate("left", (0, 0, 1), 2), _plate("right", (0, 0, 3.2), 2)],
        clearances=[{"a": "left", "b": "right", "gap": 1.0}],
    )
    close_path = _write(tmp_path, close)
    close_step = tmp_path / "close.step"
    generate_assembly(close_path, close_step)
    errors = validate_assembly(close_path, close_step)
    assert any(error.startswith("gap left and right") for error in errors)

    far = _assembly(
        [_plate("left", (0, 0, 1), 2), _plate("right", (0, 0, 20), 2)],
        clearances=[{"a": "left", "b": "right", "gap": 1.0}],
    )
    far_path = tmp_path / "far.yaml"
    far_path.write_text(yaml.safe_dump(far), encoding="utf-8")
    far_step = tmp_path / "far.step"
    generate_assembly(far_path, far_step)
    assert validate_assembly(far_path, far_step) == []
    assert "distance was not measured" in capsys.readouterr().out


def test_missing_solid_fails_the_instance_count(tmp_path: Path):
    step_path = tmp_path / "full.step"
    generate_assembly(SPEC_PATH, step_path)
    from build123d import Compound, Unit, export_step, import_step
    from cadquery.scripts.generate_step import STEP_TIMESTAMP

    shape = import_step(step_path)
    short_path = tmp_path / "short.step"
    export_step(Compound(children=list(shape.solids())[:-1]), short_path, unit=Unit.MM, timestamp=STEP_TIMESTAMP)

    errors = validate_assembly(SPEC_PATH, short_path)

    assert any("expected 3 instances, found 2 solids" in error for error in errors)
    assert any("not STEP product names" in error for error in errors)


def test_origin_is_a_translation_pose(tmp_path: Path):
    spec = _assembly([_plate("only", (0, 0, 0), 4)])
    spec["assembly"]["parts"][0].pop("pose")
    spec["assembly"]["parts"][0]["origin"] = [5.0, 0.0, 2.0]
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "origin.step"
    generate_assembly(spec_path, step_path)

    assert validate_assembly(spec_path, step_path) == []


def test_rotated_plate_keeps_its_axis(tmp_path: Path):
    spec = _assembly([
        {
            "name": "turned",
            "family": "circular_plate",
            "pose": {"translate": [0.0, 0.0, 5.0], "rotate_deg": [90.0, 0.0, 0.0]},
            "circular_plate": {"outside_diameter": 20.0, "thickness": 4.0},
        }
    ])
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "turned.step"
    generate_assembly(spec_path, step_path)

    assert validate_assembly(spec_path, step_path) == []


def test_rectangular_caps_meet_at_the_stated_gap(tmp_path: Path):
    def plate(name: str, z: float) -> dict:
        return {
            "name": name,
            "family": "rectangular_plate",
            "pose": {"translate": [0.0, 0.0, z]},
            "rectangular_plate": {
                "width": 20.0,
                "height": 10.0,
                "corner_radius": 1.0,
                "thickness": 4.0,
            },
        }

    spec = _assembly(
        [plate("lower", 0.0), plate("upper", 4.0)],
        contacts=[["lower", "upper"]],
        mates=[{
            "kind": "face_gap",
            "a": "lower.positive_face",
            "b": "upper.negative_face",
            "gap": 0.0,
        }],
    )
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "rect.step"
    generate_assembly(spec_path, step_path)

    assert validate_assembly(spec_path, step_path) == []


def test_plain_cylinder_stack_and_a_marked_medium_hole(tmp_path: Path):
    spec = _stack(hole_diameter=11.0, series="medium", bolt_length=20.0)
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "stack.step"
    generate_assembly(spec_path, step_path)

    assert validate_assembly(spec_path, step_path) == []


def test_short_bolt_fails_the_grip_sum(tmp_path: Path):
    spec = _stack(hole_diameter=11.0, series="medium", bolt_length=12.0)
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "short.step"
    generate_assembly(spec_path, step_path)

    errors = validate_assembly(spec_path, step_path)

    assert any("shorter than" in error for error in errors)


def test_washer_bore_marked_medium_fails_iso273(tmp_path: Path):
    spec = _stack(hole_diameter=10.5, series="medium", bolt_length=20.0)
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "fine.step"
    generate_assembly(spec_path, step_path)

    errors = validate_assembly(spec_path, step_path)

    assert any("M10 medium" in error and "10.5000" in error for error in errors)


def test_unmarked_hole_skips_iso273(tmp_path: Path, capsys):
    spec = _stack(hole_diameter=10.5, series=None, bolt_length=20.0)
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "unmarked.step"
    generate_assembly(spec_path, step_path)

    assert validate_assembly(spec_path, step_path) == []
    assert "ISO 273: not applied" in capsys.readouterr().out


def test_holed_fastener_is_rejected_before_a_step_is_written(tmp_path: Path):
    spec = _stack(hole_diameter=11.0, series="medium", bolt_length=20.0)
    spec["assembly"]["parts"][3]["circular_plate"]["bore"] = 5.0
    spec_path = _write(tmp_path, spec)
    step_path = tmp_path / "holed.step"

    with pytest.raises(ValueError, match="plain cylinder"):
        generate_assembly(spec_path, step_path)

    assert not step_path.exists()


def test_tapped_stack_and_unknown_frames_are_rejected(tmp_path: Path):
    tapped = _stack(hole_diameter=11.0, series="medium", bolt_length=20.0)
    tapped["assembly"]["fasteners"][0]["kind"] = "tapped"
    with pytest.raises(ValueError, match="through"):
        parse_assembly(tapped)

    helix = _stack(hole_diameter=11.0, series="medium", bolt_length=20.0)
    helix["assembly"]["fasteners"][0]["helix"] = True
    with pytest.raises(ValueError, match="helix"):
        parse_assembly(helix)

    missing = _assembly([_plate("only", (0, 0, 0), 4)])
    del missing["assembly"]["grounded"]
    with pytest.raises(ValueError, match="grounded"):
        parse_assembly(missing)

    enclosure = {
        "part": {"name": "trial", "unit": "mm", "family": "assembly"},
        "assembly": {
            "grounded": "base",
            "parts": [{
                "name": "base",
                "family": "enclosure",
                "pose": {"translate": [0.0, 0.0, 0.0]},
                "enclosure": {},
            }],
            "mates": [{"kind": "coincident_axes", "a": "base.axis", "b": "base.axis"}],
        },
    }
    with pytest.raises(ValueError, match="enclosure"):
        parse_assembly(enclosure)

    bracket = {
        "part": {"name": "trial", "unit": "mm", "family": "assembly"},
        "assembly": {
            "grounded": "leg",
            "parts": [{
                "name": "leg",
                "family": "inside_corner_bracket",
                "pose": {"translate": [0.0, 0.0, 0.0], "rotate_deg": [0.0, 90.0, 0.0]},
                "inside_corner_bracket": {
                    "leg_length": 50.8,
                    "thickness": 4.7752,
                    "width": 22.225,
                    "hole_diameter": 7.1374,
                    "end_distance": 12.7,
                    "pitch": 25.4,
                    "side_offset": 11.1252,
                },
            }],
        },
    }
    with pytest.raises(ValueError, match="inside_corner_bracket"):
        parse_assembly(bracket)


def _stack(hole_diameter: float, series: str | None, bolt_length: float) -> dict:
    hole = {"center": [0.0, 0.0], "diameter": hole_diameter}
    if series is not None:
        hole["clearance"] = {"nominal": "M10", "series": series}
    plate = {
        "name": "plate",
        "family": "circular_plate",
        "pose": {"translate": [0.0, 0.0, 4.0]},
        "circular_plate": {
            "outside_diameter": 30.0,
            "thickness": 8.0,
            "holes": [hole],
        },
    }
    washer = _plate("washer", (0, 0, 9), 2, diameter=22, bore=10.5)
    nut = _plate("nut", (0, 0, 14), 8, diameter=18, bore=10.5)
    bolt = _plate("bolt", (0, 0, bolt_length / 2.0), bolt_length, diameter=10)
    return _assembly(
        [plate, washer, nut, bolt],
        contacts=[["plate", "washer"], ["washer", "nut"]],
        fasteners=[{
            "name": "stud",
            "kind": "through",
            "bolt": "bolt",
            "grip": ["plate"],
            "washers": ["washer"],
            "nut": "nut",
        }],
    )
