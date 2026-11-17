import hashlib
import json
from pathlib import Path

import pytest

from scripts.run_loop import run_loop

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "specs/benchmark/bc-03.yaml"


def test_validator_exception_preserves_previous_cad_and_locates_candidate(
    tmp_path, monkeypatch
):
    import autocad.validators.check_dxf as validator

    assert run_loop(SPEC, tmp_path) == []
    cad = tmp_path / "bc-03.dxf"
    previous = cad.read_bytes(), cad.stat().st_mtime_ns

    def crash(*_):
        raise RuntimeError("parser worker failed")

    monkeypatch.setattr(validator, "validate_dxf", crash)
    assert run_loop(SPEC, tmp_path) == ["DXF validator: parser worker failed"]
    assert (cad.read_bytes(), cad.stat().st_mtime_ns) == previous
    result = json.loads((tmp_path / "bc-03.run.json").read_text())
    assert result["status"] == "FAIL"
    assert (Path(result["failed_candidate"]) / cad.name).exists()
    assert "parser worker failed" in (tmp_path / "bc-03-repair.md").read_text()


def test_receipt_hashes_the_current_spec_and_outputs(tmp_path):
    assert run_loop(SPEC, tmp_path) == []
    record = json.loads((tmp_path / "bc-03.run.json").read_text())
    assert record["status"] == "PASS"
    assert record["spec_sha256"] == hashlib.sha256(SPEC.read_bytes()).hexdigest()
    for item in record["artifacts"]:
        assert (
            item["sha256"]
            == hashlib.sha256((tmp_path / item["path"]).read_bytes()).hexdigest()
        )


@pytest.mark.parametrize("bad", [None, True, "PASS", [True]])
def test_invalid_validator_return_is_never_pass(tmp_path, monkeypatch, bad):
    monkeypatch.setattr("autocad.validators.check_dxf.validate_dxf", lambda *_: bad)
    assert run_loop(SPEC, tmp_path)
    assert json.loads((tmp_path / "bc-03.run.json").read_text())["status"] == "FAIL"


def test_malformed_yaml_cli_returns_actionable_failure(tmp_path, capsys):
    from scripts.run_loop import main

    path = tmp_path / "invalid.yaml"
    path.write_text("part: [broken\n")
    assert main([str(path)]) == 1
    assert "Spec could not be loaded" in capsys.readouterr().err


def test_edit_during_generation_is_not_accepted(tmp_path, monkeypatch):
    import autocad.scripts.generate_dxf as generator

    path = tmp_path / "part.yaml"
    path.write_bytes(SPEC.read_bytes())
    original = generator.generate_dxf

    def change(spec, dxf):
        original(spec, dxf)
        path.write_text(path.read_text() + "\n# edited while generator was running\n")

    monkeypatch.setattr(generator, "generate_dxf", change)
    errors = run_loop(path, tmp_path / "out")
    assert any("changed during" in e for e in errors)
    assert json.loads((tmp_path / "out/part.run.json").read_text())["status"] == "FAIL"


def test_stale_long_lived_process_must_reload_generator_source(tmp_path, monkeypatch):
    import scripts.run_loop as loop

    monkeypatch.setattr(loop, "_LOADED_SOURCE_SHA", "previous import")
    with pytest.raises(ValueError, match="restart the command"):
        loop.run_loop(SPEC, tmp_path / "out")
    assert not (tmp_path / "out").exists()
