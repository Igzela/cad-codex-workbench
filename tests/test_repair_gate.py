"""Both CLI entry points require an edit after a repair note, without sleeps."""

import os
from pathlib import Path

import pytest
import yaml

from scripts import run_loop, run_requirement
from scripts.next_edit import main as next_edit


REPO_ROOT = Path(__file__).resolve().parents[1]
BOARD = REPO_ROOT / "specs/benchmark/bc-03.yaml"
REQUIREMENT = REPO_ROOT / "requirements/benchmark/bc-03.yaml"
OLD = 1_600_000_000_000_000_000
NOTE_TIME = OLD + 1_000_000_000
NEW = NOTE_TIME + 1_000_000_000


def stamp(path: Path, when: int) -> None:
    os.utime(path, ns=(when, when))


@pytest.fixture(params=["loop", "requirement"])
def gate(request, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Use real generation/validation, with isolated source timestamps."""
    destination = tmp_path / "out"
    destination.mkdir()
    if request.param == "loop":
        spec = destination / BOARD.name
        spec.write_bytes(BOARD.read_bytes())
        monkeypatch.setattr(run_loop, "OUTPUT_DIR", destination)
        invoke = lambda: run_loop.main([str(spec)])
    else:
        spec = run_requirement.compile_requirement(REQUIREMENT, destination)
        monkeypatch.setattr(run_requirement, "OUTPUT_DIR", destination)
        invoke = lambda: run_requirement.main([str(REQUIREMENT)])
    generator_dir = tmp_path / "generators"
    generator_dir.mkdir()
    generator = generator_dir / "generate_dxf.py"
    generator.write_text("# generator source\n", encoding="utf-8")
    monkeypatch.setattr(run_loop, "_GENERATOR_DIRS", (generator_dir,))
    stamp(spec, OLD)
    stamp(generator, OLD)
    note = destination / "bc-03-repair.md"
    cad = destination / "bc-03.dxf"
    return invoke, spec, generator, note, cad


def write_note(note: Path, spec: Path) -> None:
    note.write_text(run_loop.repair_note(spec, ["outline width failed"]), encoding="utf-8")
    stamp(note, NOTE_TIME)


def test_no_note_allows_generation(gate):
    invoke, spec, _generator, note, cad = gate

    assert invoke() == 0
    assert cad.exists()
    assert not note.exists()
    assert spec.stat().st_mtime_ns == OLD


@pytest.mark.parametrize("source_time", [OLD, NOTE_TIME])
def test_note_blocks_unchanged_or_equal_sources(gate, source_time, monkeypatch, capsys):
    invoke, spec, generator, note, cad = gate
    write_note(note, spec)
    stamp(spec, source_time)
    stamp(generator, source_time)
    cad.write_bytes(b"previous CAD")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (spec, note, cad)}

    def forbidden(*_args, **_kwargs):
        raise AssertionError("blocked rerun reached generation or validation")

    monkeypatch.setattr(run_loop, "load_spec", forbidden)
    monkeypatch.setattr("autocad.scripts.generate_dxf.generate_dxf", forbidden)
    monkeypatch.setattr("cadquery.scripts.generate_step.generate_step", forbidden)
    monkeypatch.setattr("autocad.validators.check_dxf.validate_dxf", forbidden)
    monkeypatch.setattr("validators.step.check_step.validate_step", forbidden)

    assert next_edit([str(note)]) == 0
    assert invoke() != 0

    captured = capsys.readouterr()
    assert "rerun refused" in captured.err
    assert f"python scripts/next_edit.py {note}" in captured.err
    assert "edit the spec or the generator" in captured.err
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before} == before


@pytest.mark.parametrize("edited", ["spec", "generator"])
def test_newer_source_allows_retry_and_success_removes_note(gate, edited):
    invoke, spec, generator, note, cad = gate
    write_note(note, spec)
    stamp(spec if edited == "spec" else generator, NEW)

    assert invoke() == 0
    assert cad.exists()
    assert not note.exists()


def test_failed_retry_keeps_a_repair_note(gate, monkeypatch):
    invoke, spec, generator, note, cad = gate
    write_note(note, spec)
    stamp(generator, NEW)
    error = "outline width still failed"
    monkeypatch.setattr("autocad.validators.check_dxf.validate_dxf", lambda *_: [error])

    assert invoke() != 0
    assert cad.exists()
    assert note.read_text(encoding="utf-8") == run_loop.repair_note(spec, [error])


def test_changed_requirement_recompiles_and_clears_the_failure(tmp_path, monkeypatch):
    destination = tmp_path / "out"
    spec = run_requirement.compile_requirement(REQUIREMENT, destination)
    note = destination / "bc-03-repair.md"
    write_note(note, spec)
    stamp(spec, OLD)
    monkeypatch.setattr(run_requirement, "OUTPUT_DIR", destination)
    monkeypatch.setattr(run_loop, "_GENERATOR_DIRS", ())
    raw = yaml.safe_load(REQUIREMENT.read_text(encoding="utf-8"))
    raw["construction"]["width"] += 1
    changed = tmp_path / "changed.yaml"
    changed.write_text(yaml.safe_dump(raw), encoding="utf-8")

    assert run_requirement.main([str(changed)]) == 0
    assert spec.stat().st_mtime_ns > NOTE_TIME
    assert yaml.safe_load(spec.read_text())["rectangular_plate"]["width"] == raw["construction"]["width"]
    assert not note.exists()
