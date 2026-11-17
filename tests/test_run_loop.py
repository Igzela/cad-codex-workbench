"""One command: spec path, matching generator, then matching validator."""

import os
from pathlib import Path

import pytest

from scripts.run_loop import OUTPUT_DIR, cad_outputs, main, repair_note, run_loop
from validators.common.spec_loader import SUPPORTED_FAMILIES, load_spec


REPO_ROOT = Path(__file__).resolve().parents[1]
HOUSING = REPO_ROOT / "specs/examples/housing_v1.yaml"
BOARD = REPO_ROOT / "specs/benchmark/bc-03.yaml"
SHAFT = REPO_ROOT / "specs/benchmark/bc-02.yaml"
BRACKET = REPO_ROOT / "specs/benchmark/bc-04.yaml"
FLANGE = REPO_ROOT / "specs/assemblies/dn50_pn16_flange_closure.yaml"
PILLOW = REPO_ROOT / "specs/assemblies/shaft_in_pillow_blocks.yaml"

EXPECTED_OUTPUTS = {
    HOUSING: (True, True),
    REPO_ROOT / "specs/benchmark/bc-01.yaml": (True, True),
    SHAFT: (False, True),
    BOARD: (True, False),
    BRACKET: (True, True),
    FLANGE: (False, True),
    PILLOW: (True, True),
    REPO_ROOT / "specs/assemblies/kerosene_cooler_small.yaml": (True, True),
}


def test_every_supported_family_is_routed():
    families = {load_spec(path)["part"]["family"] for path in EXPECTED_OUTPUTS}
    assert families == set(SUPPORTED_FAMILIES)


@pytest.mark.parametrize("spec_path,expected", EXPECTED_OUTPUTS.items())
def test_each_family_has_a_matching_output(spec_path: Path, expected: tuple[bool, bool]):
    assert cad_outputs(load_spec(spec_path)) == expected


def test_unknown_family_stops_before_a_generator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    spec_path = tmp_path / "washer.yaml"
    spec_path.write_text("part:\n  name: trial\n  unit: mm\n  family: washer\n", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise AssertionError("generator ran")

    monkeypatch.setattr("autocad.scripts.generate_dxf.generate_dxf", boom)
    monkeypatch.setattr("cadquery.scripts.generate_step.generate_step", boom)
    output_dir = tmp_path / "out"

    with pytest.raises(ValueError, match="washer"):
        run_loop(spec_path, output_dir)

    assert not output_dir.exists()


def test_generator_runs_before_the_validator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import autocad.scripts.generate_dxf as dxf_generator
    import autocad.validators.check_dxf as dxf_validator

    order: list[str] = []
    real_generate = dxf_generator.generate_dxf
    real_validate = dxf_validator.validate_dxf

    def generate(spec_path, output_path):
        order.append("generate")
        return real_generate(spec_path, output_path)

    def validate(spec_path, dxf_path):
        order.append("validate")
        assert dxf_path.exists()
        return real_validate(spec_path, dxf_path)

    monkeypatch.setattr(dxf_generator, "generate_dxf", generate)
    monkeypatch.setattr(dxf_validator, "validate_dxf", validate)

    errors = run_loop(BOARD, tmp_path)

    assert errors == []
    assert order == ["generate", "validate"]
    assert (tmp_path / "bc-03.dxf").exists()
    assert not (tmp_path / "bc-03.step").exists()
    assert not (tmp_path / "bc-03-repair.md").exists()


def test_success_prints_the_geometry_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    errors = run_loop(BOARD, tmp_path)

    assert errors == []
    report = capsys.readouterr().out
    assert f"spec: {BOARD}" in report
    assert "tolerance:" in report
    assert "checks run:" in report
    assert "This is a geometry check, not a shop release." in report


def test_success_clears_a_stale_repair_note(tmp_path: Path):
    note = tmp_path / "bc-03-repair.md"
    note.write_text("old failure\n", encoding="utf-8")
    old_time = BOARD.stat().st_mtime_ns - 1_000_000_000
    os.utime(note, ns=(old_time, old_time))

    assert run_loop(BOARD, tmp_path) == []
    assert not note.exists()


def test_failure_writes_a_repair_note_and_leaves_the_cad(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    import autocad.validators.check_dxf as dxf_validator

    spec_bytes = BOARD.read_bytes()
    recorded: dict[str, bytes] = {}

    def validate(_spec_path, dxf_path):
        recorded["cad"] = Path(dxf_path).read_bytes()
        return ["outline width: expected 85.0000 mm, measured 1.0000 mm, tolerance 0.0500 mm"]

    monkeypatch.setattr(dxf_validator, "validate_dxf", validate)

    errors = run_loop(BOARD, tmp_path)

    assert errors == ["outline width: expected 85.0000 mm, measured 1.0000 mm, tolerance 0.0500 mm"]
    assert (tmp_path / "bc-03.dxf").read_bytes() == recorded["cad"]
    assert BOARD.read_bytes() == spec_bytes
    note = (tmp_path / "bc-03-repair.md").read_text(encoding="utf-8")
    assert note == repair_note(BOARD, errors)
    assert "specs/benchmark/bc-03.yaml" in note
    assert "failed check: outline width:" in note
    assert "next edit: the spec or the generator" in note
    printed = capsys.readouterr().out
    assert "repair note:" in printed
    assert "shop release" not in printed


def test_generator_failure_skips_the_validator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import autocad.scripts.generate_dxf as dxf_generator
    import autocad.validators.check_dxf as dxf_validator

    def generate(_spec_path, _output_path):
        raise RuntimeError("boolean failed")

    def validate(*_args, **_kwargs):
        raise AssertionError("validator ran")

    monkeypatch.setattr(dxf_generator, "generate_dxf", generate)
    monkeypatch.setattr(dxf_validator, "validate_dxf", validate)

    errors = run_loop(BOARD, tmp_path)

    assert errors == ["DXF generator: boolean failed"]
    note = (tmp_path / "bc-03-repair.md").read_text(encoding="utf-8")
    assert "specs/benchmark/bc-03.yaml" in note
    assert "failed check: DXF generator: boolean failed" in note
    assert "next edit: the spec or the generator" in note
    assert not (tmp_path / "bc-03.dxf").exists()


def test_step_only_spec_does_not_call_the_dxf_generator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import cadquery.scripts.generate_step as step_generator
    import validators.step.check_step as step_validator

    calls: list[str] = []

    def generate(_spec_path, output_path, _stl_path=None):
        calls.append("generate")
        output_path.write_bytes(b"step")
        return output_path

    def validate(_spec_path, step_path):
        calls.append("validate")
        assert step_path.exists()
        print(f"spec: {SHAFT}")
        print("tolerance: linear ±0.05 mm")
        print("checks run:")
        print("  - sorted bounding box")
        return []

    def dxf(*_args, **_kwargs):
        raise AssertionError("DXF generator ran")

    monkeypatch.setattr("autocad.scripts.generate_dxf.generate_dxf", dxf)
    monkeypatch.setattr(step_generator, "generate_step", generate)
    monkeypatch.setattr(step_validator, "validate_step", validate)

    assert run_loop(SHAFT, tmp_path) == []
    assert calls == ["generate", "validate"]
    assert not (tmp_path / "bc-02.dxf").exists()


def test_shaft_assembly_goes_through_the_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import autocad.scripts.generate_dxf as dxf_generator
    import autocad.validators.check_dxf as dxf_validator
    import cadquery.scripts.generate_step as step_generator
    import validators.step.check_step as step_validator

    order: list[str] = []

    def generate_dxf(_spec_path, output_path):
        order.append("dxf")
        output_path.write_bytes(b"dxf")
        return output_path

    def generate_step(_spec_path, output_path, _stl_path=None):
        order.append("step")
        output_path.write_bytes(b"step")
        return output_path

    def validate_dxf(_spec_path, dxf_path):
        order.append("validate-dxf")
        assert dxf_path.read_bytes() == b"dxf"
        print(f"spec: {PILLOW}")
        print("tolerance: linear ±0.05 mm")
        print("checks run:")
        print("  - plan")
        return []

    def validate_step(_spec_path, step_path):
        order.append("validate-step")
        assert step_path.read_bytes() == b"step"
        print(f"spec: {PILLOW}")
        print("tolerance: linear ±0.05 mm")
        print("checks run:")
        print("  - part count")
        return []

    monkeypatch.setattr(dxf_generator, "generate_dxf", generate_dxf)
    monkeypatch.setattr(step_generator, "generate_step", generate_step)
    monkeypatch.setattr(dxf_validator, "validate_dxf", validate_dxf)
    monkeypatch.setattr(step_validator, "validate_step", validate_step)

    assert run_loop(PILLOW, tmp_path) == []
    assert order == ["dxf", "step", "validate-dxf", "validate-step"]


def test_housing_loop_matches_the_spec(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    errors = run_loop(HOUSING, tmp_path)

    assert errors == []
    assert (tmp_path / "housing_v1.dxf").exists()
    assert (tmp_path / "housing_v1.step").exists()
    assert not (tmp_path / "housing_v1-repair.md").exists()
    report = capsys.readouterr().out
    assert f"spec: {HOUSING}" in report
    assert "tolerance:" in report
    assert "checks run:" in report
    assert "This is a geometry check, not a shop release." in report


def test_broken_spec_writes_a_repair_note(tmp_path: Path):
    spec_path = tmp_path / "plate.yaml"
    spec_path.write_text(
        "part:\n  name: plate\n  unit: mm\n  family: rectangular_plate\n"
        "rectangular_plate:\n  height: 10\n  corner_radius: 1\n",
        encoding="utf-8",
    )

    errors = run_loop(spec_path, tmp_path)

    assert errors
    assert any("width" in error for error in errors)
    note = (tmp_path / "plate-repair.md").read_text(encoding="utf-8")
    assert "plate.yaml" in note
    assert "failed check:" in note
    assert "next edit: the spec or the generator" in note
    assert not (tmp_path / "plate.dxf").exists()
    assert not (tmp_path / "plate.step").exists()


def test_main_rejects_an_unknown_family(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    spec_path = tmp_path / "washer.yaml"
    spec_path.write_text("part:\n  name: trial\n  unit: mm\n  family: washer\n", encoding="utf-8")

    assert main([str(spec_path)]) == 1
    captured = capsys.readouterr()
    assert "washer" in captured.err
    assert not (OUTPUT_DIR / "washer-repair.md").exists()
    assert not (OUTPUT_DIR / "washer.dxf").exists()
    assert not (OUTPUT_DIR / "washer.step").exists()
