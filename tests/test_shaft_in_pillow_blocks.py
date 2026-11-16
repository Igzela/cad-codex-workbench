"""The pillow-block shaft is checked against the published assembly, not the YAML."""

from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from autocad.scripts.generate_dxf import generate_dxf
from autocad.validators.check_dxf import validate_dxf
from cadquery.scripts.generate_step import generate_step
from validators.step.check_step import validate_step


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = REPO_ROOT / "specs" / "assemblies" / "shaft_in_pillow_blocks.yaml"
CHECKER = REPO_ROOT / "validators" / "shaft_in_pillow_blocks.py"
ORACLE_KEYS = {
    "envelope",
    "part_count",
    "shaft_axis",
    "support_spacing",
    "hole_alignment",
    "bounding_box",
    "bbox",
    "volume",
    "area",
}


def _walk_keys(value, found: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            found.add(str(key))
            _walk_keys(item, found)
    elif isinstance(value, list):
        for item in value:
            _walk_keys(item, found)


def test_spec_has_rebuild_dimensions_only():
    text = SPEC.read_text(encoding="utf-8")
    loaded = yaml.safe_load(text)
    keys: set[str] = set()
    _walk_keys(loaded, keys)
    assert ORACLE_KEYS.isdisjoint(keys)
    for token in ("140", "55.0", "91039", "56487"):
        assert token not in text
    assert loaded["part"]["unit"] == "mm"
    assert loaded["part"]["family"] == "shaft_in_pillow_blocks"


def test_checker_does_not_read_the_spec_numbers():
    text = CHECKER.read_text(encoding="utf-8")
    assert "spec[" not in text
    assert "parse_shaft_in_pillow_blocks" not in text


def test_step_matches_the_published_assembly(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    step_path = tmp_path / "shaft_in_pillow_blocks.step"
    generate_step(SPEC, step_path)

    errors = validate_step(SPEC, step_path)

    assert errors == []
    report = capsys.readouterr().out
    assert f"spec: {SPEC}" in report
    assert "tolerance:" in report
    assert "linear ±0.05 mm" in report
    assert "checks run:" in report
    assert "part count" in report
    assert "sorted envelope" in report
    assert "shaft axis" in report
    assert "support spacing" in report
    assert "hole alignment" in report
    assert "end chamfer" in report
    assert "bore clearance" in report
    assert "fastener stack" in report
    assert "grip" in report
    assert "base holds both blocks" in report
    assert "bench mounting" in report
    assert "pulley on the long end" in report
    assert "pulley coaxial distance" in report
    assert "versus shaft" in report
    assert "overlap with the blocks" in report
    assert "ISO 273 M8 medium" in report
    assert "ISO 273: not applied" in report
    assert "not a production release" in report
    assert "threads" in report
    assert "result: pass" in report


def test_line_fit_short_shank_and_helix_are_rejected():
    from cadquery.scripts.shaft_in_pillow_blocks import parse_shaft_in_pillow_blocks

    loaded = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    block = loaded["shaft_in_pillow_blocks"]
    assert block["shaft"]["end_chamfer"] == 1.0
    assert block["support"]["bore_diameter"] > block["shaft"]["segments"][0]["diameter"]
    assert block["support"]["hole_clearance"]["nominal"] == "M8"
    assert block["support"]["hole_clearance"]["series"] == "medium"
    assert "bore_clearance" not in block["support"]
    machine_base = block["machine_base"]
    centers = [item["center_from_long_end"] for item in block["placements"]]
    span = (max(centers) + block["support"]["base_width"] / 2.0) - (
        min(centers) - block["support"]["base_width"] / 2.0
    )
    assert machine_base["length"] == span
    assert machine_base["width"] == block["support"]["base_length"]
    assert block["fasteners"]["nut_bore"] > block["fasteners"]["shank_diameter"]
    assert block["fasteners"]["length"] >= (
        machine_base["thickness"] + block["support"]["base_thickness"] + block["fasteners"]["nut_thickness"]
    )
    assert block["fasteners"]["shank_diameter"] < block["support"]["hole_diameter"]
    pulley = block["pulley"]
    assert pulley["bore"] >= block["shaft"]["segments"][0]["diameter"]
    assert pulley["hub_diameter"] > pulley["bore"]
    assert pulley["clear_of_block"] >= 0.0
    assert "helix" not in pulley
    assert "bearing" not in pulley
    bench = block["bench"]
    assert bench["hole_clearance"]["nominal"] == "M8"
    assert bench["hole_clearance"]["series"] == "medium"
    assert bench["length"] > machine_base["thickness"] + bench["nut_thickness"]
    assert bench["shank_diameter"] < bench["hole_diameter"]

    line_fit = deepcopy(loaded)
    line_fit["shaft_in_pillow_blocks"]["support"]["bore_diameter"] = 20.0
    with pytest.raises(ValueError, match="line fit"):
        parse_shaft_in_pillow_blocks(line_fit)

    short = deepcopy(loaded)
    short["shaft_in_pillow_blocks"]["fasteners"]["length"] = 20.0
    with pytest.raises(ValueError, match="grip"):
        parse_shaft_in_pillow_blocks(short)

    short_plate = deepcopy(loaded)
    short_plate["shaft_in_pillow_blocks"]["machine_base"]["length"] = 80.0
    with pytest.raises(ValueError, match="span"):
        parse_shaft_in_pillow_blocks(short_plate)

    helix = deepcopy(loaded)
    helix["shaft_in_pillow_blocks"]["fasteners"]["helix"] = True
    with pytest.raises(ValueError, match="helix"):
        parse_shaft_in_pillow_blocks(helix)

    marked = deepcopy(loaded)
    marked["shaft_in_pillow_blocks"]["support"]["hole_diameter"] = 8.4
    with pytest.raises(ValueError, match="ISO 273"):
        parse_shaft_in_pillow_blocks(marked)

    unmarked = deepcopy(marked)
    unmarked["shaft_in_pillow_blocks"]["support"]["hole_diameter"] = 8.6
    del unmarked["shaft_in_pillow_blocks"]["support"]["hole_clearance"]
    unmarked["shaft_in_pillow_blocks"]["machine_base"]["hole_diameter"] = 8.6
    del unmarked["shaft_in_pillow_blocks"]["machine_base"]["hole_clearance"]
    parsed = parse_shaft_in_pillow_blocks(unmarked)
    assert parsed["support"]["hole_diameter"] == 8.6
    assert parsed["support"]["hole_clearance"] is None
    assert parsed["machine_base"]["hole_clearance"] is None
    assert parsed["bench"]["hole_clearance"]["nominal"] == "M8"
    assert len(parsed["bench"]["positions"]) == 4

    short_bench = deepcopy(loaded)
    short_bench["shaft_in_pillow_blocks"]["bench"]["length"] = 18.0
    with pytest.raises(ValueError, match="longer than"):
        parse_shaft_in_pillow_blocks(short_bench)

    inside = deepcopy(loaded)
    inside["shaft_in_pillow_blocks"]["bench"]["along_from_gap_center"] = 30.0
    with pytest.raises(ValueError, match="footprint"):
        parse_shaft_in_pillow_blocks(inside)

    bare = deepcopy(loaded)
    del bare["shaft_in_pillow_blocks"]["bench"]["hole_clearance"]
    with pytest.raises(ValueError, match="marked as clearance"):
        parse_shaft_in_pillow_blocks(bare)

    wrong = deepcopy(loaded)
    wrong["shaft_in_pillow_blocks"]["bench"]["hole_diameter"] = 10.0
    with pytest.raises(ValueError, match="ISO 273"):
        parse_shaft_in_pillow_blocks(wrong)

    bench_helix = deepcopy(loaded)
    bench_helix["shaft_in_pillow_blocks"]["bench"]["bearing"] = True
    with pytest.raises(ValueError, match="bearing"):
        parse_shaft_in_pillow_blocks(bench_helix)

    tight = deepcopy(loaded)
    tight["shaft_in_pillow_blocks"]["pulley"]["bore"] = 19.0
    with pytest.raises(ValueError, match="does not fit"):
        parse_shaft_in_pillow_blocks(tight)

    pulley_bearing = deepcopy(loaded)
    pulley_bearing["shaft_in_pillow_blocks"]["pulley"]["bearing"] = True
    with pytest.raises(ValueError, match="bearing"):
        parse_shaft_in_pillow_blocks(pulley_bearing)

    pulley_helix = deepcopy(loaded)
    pulley_helix["shaft_in_pillow_blocks"]["pulley"]["helix"] = True
    with pytest.raises(ValueError, match="helix"):
        parse_shaft_in_pillow_blocks(pulley_helix)

    into_block = deepcopy(loaded)
    into_block["shaft_in_pillow_blocks"]["pulley"]["clear_of_block"] = -1.0
    with pytest.raises(ValueError, match="pillow block"):
        parse_shaft_in_pillow_blocks(into_block)


def test_dxf_matches_the_published_assembly(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    dxf_path = tmp_path / "shaft_in_pillow_blocks.dxf"
    generate_dxf(SPEC, dxf_path)

    errors = validate_dxf(SPEC, dxf_path)

    assert errors == []
    report = capsys.readouterr().out
    assert f"spec: {SPEC}" in report
    assert "tolerance:" in report
    assert "checks run:" in report
    assert "result: pass" in report
