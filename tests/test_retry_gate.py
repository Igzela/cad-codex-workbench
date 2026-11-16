"""Both CLI entry points obey the repair note's source-edit gate."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import scripts.run_loop as loop
import scripts.run_requirement as requirement


REPO_ROOT = Path(__file__).resolve().parents[1]
OLD = 1_700_000_000_000_000_000
NOTE_TIME = OLD + 1_000_000_000
NEW = NOTE_TIME + 1_000_000_000


def stamp(path: Path, time: int) -> None:
    os.utime(path, ns=(time, time))


@pytest.fixture(params=["loop", "requirement"])
def retry(request, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Isolate generator timestamps so no checkout or wall-clock time can
    # accidentally open the gate. Generation still uses the real modules.
    source_root = tmp_path / "source"
    generators = []
    for directory, name in (
        ("autocad/scripts", "generate_dxf.py"),
        ("cadquery/scripts", "generate_step.py"),
        ("cadquery/scripts", "rectangular_plate.py"),
    ):
        path = source_root / directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# generator source\n", encoding="utf-8")
        stamp(path, OLD)
        generators.append(path)
    monkeypatch.setattr(loop, "REPO_ROOT", source_root)
    output = tmp_path / "outputs"
    monkeypatch.setattr(loop, "OUTPUT_DIR", output)
    monkeypatch.setattr(requirement, "OUTPUT_DIR", output)
    req = tmp_path / "requirement.yaml"
    req.write_bytes((REPO_ROOT / "requirements/benchmark/bc-03.yaml").read_bytes())
    spec = requirement.compile_requirement(req, output)
    stamp(spec, OLD)
    entry = loop.main if request.param == "loop" else requirement.main
    arg = spec if request.param == "loop" else req
    return SimpleNamespace(
        run=lambda: entry([str(arg)]), spec=spec, req=req,
        generators=generators, note=output / "bc-03-repair.md",
        cad=output / "bc-03.dxf",
    )


def write_note(retry) -> None:
    retry.note.write_text(loop.repair_note(retry.spec, ["outline width failed"]), encoding="utf-8")
    stamp(retry.note, NOTE_TIME)


def test_no_note_runs_normally(retry):
    assert not retry.note.exists()
    assert retry.run() == 0
    assert retry.cad.exists()
    assert not retry.note.exists()


@pytest.mark.parametrize("source_time", [OLD, NOTE_TIME], ids=["older", "equal"])
def test_unchanged_sources_block_without_touching_outputs(
    retry, source_time: int, monkeypatch: pytest.MonkeyPatch, capsys,
):
    write_note(retry)
    for path in [retry.spec, *retry.generators]:
        stamp(path, source_time)
    retry.cad.write_bytes(b"previous CAD")
    protected = [retry.spec, retry.note, retry.cad, *retry.generators]
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in protected}

    def forbidden(*_args, **_kwargs):
        raise AssertionError("generation or validation ran before the edit")

    monkeypatch.setattr("autocad.scripts.generate_dxf.generate_dxf", forbidden)
    monkeypatch.setattr("cadquery.scripts.generate_step.generate_step", forbidden)
    monkeypatch.setattr("autocad.validators.check_dxf.validate_dxf", forbidden)
    monkeypatch.setattr("validators.step.check_step.validate_step", forbidden)

    assert retry.run() == 1
    message = capsys.readouterr().err
    assert "First run python scripts/next_edit.py" in message
    assert str(retry.note) in message
    assert "then edit the spec or the generator" in message
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in protected} == before


@pytest.mark.parametrize("changed", ["spec", "dxf-entry", "step-entry", "family-helper"])
def test_newer_source_allows_validation_then_deletes_note(retry, changed: str):
    write_note(retry)
    paths = dict(zip(
        ["spec", "dxf-entry", "step-entry", "family-helper"],
        [retry.spec, *retry.generators],
    ))
    stamp(paths[changed], NEW)

    assert retry.run() == 0
    assert retry.cad.exists()
    assert not retry.note.exists()


def test_retry_failure_refreshes_note_instead_of_deleting_it(
    retry, monkeypatch: pytest.MonkeyPatch, capsys,
):
    write_note(retry)
    stamp(retry.spec, NEW)
    monkeypatch.setattr(
        "autocad.validators.check_dxf.validate_dxf",
        lambda *_args: ["outline height failed"],
    )

    assert retry.run() == 1
    assert retry.note.read_text(encoding="utf-8") == loop.repair_note(retry.spec, ["outline height failed"])
    assert retry.note.stat().st_mtime_ns > NEW
    refreshed_time = retry.note.stat().st_mtime_ns
    assert retry.run() == 1
    assert "First run python scripts/next_edit.py" in capsys.readouterr().err
    assert retry.note.stat().st_mtime_ns == refreshed_time


def test_changed_requirement_can_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    req = tmp_path / "requirement.yaml"
    raw = yaml.safe_load((REPO_ROOT / "requirements/benchmark/bc-03.yaml").read_text(encoding="utf-8"))
    req.write_text(yaml.safe_dump(raw), encoding="utf-8")
    output = tmp_path / "outputs"
    spec = requirement.compile_requirement(req, output)
    stamp(spec, OLD)
    note = output / "bc-03-repair.md"
    note.write_text(loop.repair_note(spec, ["old failure"]), encoding="utf-8")
    stamp(note, NOTE_TIME)
    # No real generator mtime can make this pass on its own.
    monkeypatch.setattr(loop, "REPO_ROOT", tmp_path / "source")
    raw["construction"]["width"] = 86.0
    req.write_text(yaml.safe_dump(raw), encoding="utf-8")

    assert requirement.run_requirement(req, output) == []
    assert yaml.safe_load(spec.read_text())["rectangular_plate"]["width"] == 86.0
    assert not note.exists()
