"""The DN 50 closure is built from the YAML and scored against the published oracle."""

from __future__ import annotations

from pathlib import Path

import yaml

from cadquery.scripts.assembly import generate_assembly
from validators.flange_joint import SPEC_PATH, validate_flange_joint


ORACLE_MARKERS = ("62.5", "39", "part_count", "stack_height", "envelope", "volume", "bounding_box")


def test_closure_yaml_has_construction_fields_only():
    text = SPEC_PATH.read_text(encoding="utf-8")
    loaded = yaml.safe_load(text)
    assert loaded["part"]["unit"] == "mm"
    assert loaded["part"]["family"] == "assembly"
    assert len(loaded["assembly"]["parts"]) == 3
    for marker in ORACLE_MARKERS:
        assert marker not in text


def test_closure_matches_published_oracle(tmp_path: Path, capsys):
    step_path = tmp_path / "dn50_pn16_flange_closure.step"
    generate_assembly(SPEC_PATH, step_path)

    errors = validate_flange_joint(SPEC_PATH, step_path)

    assert errors == []
    report = capsys.readouterr().out
    assert f"spec: {SPEC_PATH}" in report
    assert "tolerance:" in report
    assert "checks run:" in report
    assert "result: pass" in report
    assert "not a production release" in report
