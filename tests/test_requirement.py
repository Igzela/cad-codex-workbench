"""Requirement file, deterministic spec compile, then the existing loop."""

from pathlib import Path

import pytest
import yaml

from scripts.run_loop import OUTPUT_DIR, repair_note
from scripts.run_requirement import FAMILY_FIELDS, compile_requirement, main, run_requirement
from validators.common.spec_loader import SUPPORTED_FAMILIES, load_spec


REPO_ROOT = Path(__file__).resolve().parents[1]
HOUSING = REPO_ROOT / "specs/examples/housing_v1.yaml"
REQUIREMENT = REPO_ROOT / "requirements/examples/housing_v1.yaml"


def test_compiler_knows_the_existing_families():
    assert set(FAMILY_FIELDS) == set(SUPPORTED_FAMILIES)


def test_housing_requirement_compiles_to_the_example_spec(tmp_path: Path):
    compiled = compile_requirement(REQUIREMENT, tmp_path)

    assert compiled == tmp_path / "housing_v1.yaml"
    assert load_spec(compiled) == load_spec(HOUSING)


def test_committed_requirements_compile_to_existing_specs(tmp_path: Path):
    spec_paths = sorted((REPO_ROOT / "specs").rglob("*.yaml"))
    requirement_paths = sorted((REPO_ROOT / "requirements").rglob("*.yaml"))
    compiled = {}
    for requirement_path in requirement_paths:
        spec = load_spec(compile_requirement(requirement_path, tmp_path / requirement_path.stem))
        name = spec["part"]["name"]
        assert name not in compiled
        compiled[name] = spec

    expected = {}
    for spec_path in spec_paths:
        raw = load_spec(spec_path)
        expected[raw["part"]["name"]] = raw

    assert set(compiled) == set(expected)
    for name, raw in expected.items():
        assert compiled[name] == raw


def test_ci_runs_every_committed_requirement():
    workflow = (REPO_ROOT / ".github/workflows/cad.yml").read_text(encoding="utf-8")
    requirement_paths = sorted((REPO_ROOT / "requirements").rglob("*.yaml"))
    assert requirement_paths
    for requirement_path in requirement_paths:
        relative = requirement_path.relative_to(REPO_ROOT).as_posix()
        command = f"python scripts/run_requirement.py {relative}"
        assert command in workflow
    assert "python -m pytest -q" in workflow


def test_every_existing_spec_round_trips(tmp_path: Path):
    for spec_path in sorted((REPO_ROOT / "specs").rglob("*.yaml")):
        raw = load_spec(spec_path)
        part = raw["part"]
        family = part["family"]
        if family == "enclosure":
            construction = dict(raw["enclosure"])
            construction["cable_gland_holes"] = raw["cable_gland_holes"]
            construction["pcb"] = raw["pcb"]
        else:
            construction = raw[family]
        requirement = {
            "family": family,
            "name": part["name"],
            "unit": part["unit"],
            "description": part["description"],
            "construction": construction,
        }
        path = tmp_path / f"{part['name']}-requirement.yaml"
        path.write_text(yaml.safe_dump(requirement, sort_keys=False), encoding="utf-8")

        compiled = compile_requirement(path, tmp_path / part["name"])

        assert load_spec(compiled) == raw


def test_compile_is_deterministic(tmp_path: Path):
    raw = yaml.safe_load(REQUIREMENT.read_text(encoding="utf-8"))
    raw["construction"] = {key: raw["construction"][key] for key in reversed(raw["construction"])}
    shuffled = tmp_path / "shuffled.yaml"
    shuffled.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    first = compile_requirement(REQUIREMENT, tmp_path / "a")
    second = compile_requirement(REQUIREMENT, tmp_path / "b")
    third = compile_requirement(shuffled, tmp_path / "c")

    assert first.read_bytes() == second.read_bytes() == third.read_bytes()


def test_unknown_family_stops_before_the_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("loop ran")

    monkeypatch.setattr("scripts.run_requirement.run_loop", boom)
    path = tmp_path / "washer.yaml"
    path.write_text(
        "family: washer\nname: washer-trial\nunit: mm\nconstruction: {}\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "out"

    with pytest.raises(ValueError, match="unknown family 'washer'"):
        run_requirement(path, output_dir)

    assert not output_dir.exists()


def test_missing_field_stops_before_the_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("loop ran")

    monkeypatch.setattr("scripts.run_requirement.run_loop", boom)
    raw = yaml.safe_load(REQUIREMENT.read_text(encoding="utf-8"))
    del raw["construction"]["outer_width"]
    path = tmp_path / "req.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    output_dir = tmp_path / "out"

    with pytest.raises(ValueError, match="missing field 'outer_width' for family 'enclosure'"):
        run_requirement(path, output_dir)

    assert not output_dir.exists()


def test_missing_nested_field_stops_before_the_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("loop ran")

    monkeypatch.setattr("scripts.run_requirement.run_loop", boom)
    raw = yaml.safe_load(REQUIREMENT.read_text(encoding="utf-8"))
    del raw["construction"]["pcb"]["standoffs"]["hole_depth"]
    path = tmp_path / "req.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    with pytest.raises(ValueError, match="missing field 'pcb.standoffs.hole_depth'"):
        run_requirement(path, tmp_path / "out")

    assert not (tmp_path / "out").exists()


def test_unaccepted_field_stops_before_the_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("loop ran")

    monkeypatch.setattr("scripts.run_requirement.run_loop", boom)
    raw = yaml.safe_load(REQUIREMENT.read_text(encoding="utf-8"))
    raw["construction"]["groove"] = 1
    path = tmp_path / "req.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    with pytest.raises(ValueError, match="does not accept field 'groove'"):
        run_requirement(path, tmp_path / "out")

    assert not (tmp_path / "out").exists()


def test_housing_requirement_runs_the_loop(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    errors = run_requirement(REQUIREMENT, tmp_path)

    assert errors == []
    assert load_spec(tmp_path / "housing_v1.yaml") == load_spec(HOUSING)
    assert (tmp_path / "housing_v1.dxf").exists()
    assert (tmp_path / "housing_v1.step").exists()
    assert not (tmp_path / "housing_v1-repair.md").exists()
    report = capsys.readouterr().out
    assert "compiled spec:" in report
    assert "tolerance:" in report
    assert "checks run:" in report
    assert "This is a geometry check, not a shop release." in report


def test_loop_failure_is_the_repair_note(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    import autocad.scripts.generate_dxf as dxf_generator
    import autocad.validators.check_dxf as dxf_validator
    import cadquery.scripts.generate_step as step_generator
    import validators.step.check_step as step_validator

    def generate_dxf(_spec_path, output_path):
        output_path.write_bytes(b"dxf")
        return output_path

    def generate_step(_spec_path, output_path, _stl_path=None):
        output_path.write_bytes(b"step")
        return output_path

    def validate_dxf(_spec_path, _dxf_path):
        return ["outline width: expected 120.0000 mm, measured 1.0000 mm, tolerance 0.0500 mm"]

    def validate_step(_spec_path, _step_path):
        return []

    monkeypatch.setattr(dxf_generator, "generate_dxf", generate_dxf)
    monkeypatch.setattr(step_generator, "generate_step", generate_step)
    monkeypatch.setattr(dxf_validator, "validate_dxf", validate_dxf)
    monkeypatch.setattr(step_validator, "validate_step", validate_step)

    errors = run_requirement(REQUIREMENT, tmp_path)

    compiled = tmp_path / "housing_v1.yaml"
    assert errors == ["outline width: expected 120.0000 mm, measured 1.0000 mm, tolerance 0.0500 mm"]
    assert load_spec(compiled) == load_spec(HOUSING)
    assert (tmp_path / "housing_v1.dxf").read_bytes() == b"dxf"
    note = (tmp_path / "housing_v1-repair.md").read_text(encoding="utf-8")
    assert note == repair_note(compiled, errors)
    assert "failed check: outline width:" in note
    assert "next edit: the spec or the generator" in note
    assert "shop release" not in capsys.readouterr().out


def test_main_rejects_an_unknown_family(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    path = tmp_path / "washer.yaml"
    path.write_text(
        "family: washer\nname: washer-trial\nunit: mm\nconstruction: {}\n",
        encoding="utf-8",
    )

    assert main([str(path)]) == 1
    captured = capsys.readouterr()
    assert "unknown family 'washer'" in captured.err
    assert "washer-trial" not in captured.out
    assert not (OUTPUT_DIR / "washer-trial.yaml").exists()
    assert not (OUTPUT_DIR / "washer-trial-repair.md").exists()
    assert not (OUTPUT_DIR / "washer-trial.dxf").exists()
    assert not (OUTPUT_DIR / "washer-trial.step").exists()


def test_main_rejects_a_missing_field(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    path = tmp_path / "plate.yaml"
    path.write_text(
        "family: rectangular_plate\nname: missing-width\nunit: mm\n"
        "construction:\n  height: 10\n  corner_radius: 1\n",
        encoding="utf-8",
    )

    assert main([str(path)]) == 1
    captured = capsys.readouterr()
    assert "missing field 'width' for family 'rectangular_plate'" in captured.err
    assert not (OUTPUT_DIR / "missing-width.yaml").exists()
    assert not (OUTPUT_DIR / "missing-width-repair.md").exists()
    assert not (OUTPUT_DIR / "missing-width.dxf").exists()
