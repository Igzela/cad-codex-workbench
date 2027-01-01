import json
from pathlib import Path
import sys

import pytest
import yaml

from scripts import three_view as tv
from scripts.cx_drawing import build_source


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/cx_flange.yaml"


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["three_view", *map(str, args)])
    return tv.main()


def test_rebuild_and_drawing_identity(tmp_path, monkeypatch):
    spec = tmp_path / "part.yaml"
    monkeypatch.setenv("CAD_V4_HOME", "unused-in-preview")
    for i, thickness in enumerate([12, 15]):
        spec.write_text(EXAMPLE.read_text().replace("thickness: 12", f"thickness: {thickness}"))
        if i:
            assert run(monkeypatch, spec, "--check", report) == 1
        dest = tmp_path / str(i)
        assert run(monkeypatch, spec, "--mode", "preview", "--out", dest) == 0
        report, = dest.glob("run-*/workbench.json")
        data = json.loads(report.read_bytes())
        brief = json.loads((report.parent / "drawing_brief.json").read_bytes())
        assert data["size_mm"] == pytest.approx([80, 80, thickness], abs=0.001)
        assert brief["source_sha256"] == data["source_sha256"]
        assert brief["parameters"]["bolt_count"] == 4
        assert brief["drawing"]["requirements"].startswith("Show")
        assert run(monkeypatch, spec, "--check", report) == 0
    (report.parent / data["drawings"][0]["dxf"]).write_bytes(b"changed")
    assert run(monkeypatch, spec, "--check", report) == 1


@pytest.mark.parametrize("kind,params", [
    ("tube", dict(outer_r=10, wall_t=2, length=50)),
    ("shaft", dict(segments=[[10, 20], [6, 15]])),
    ("tubesheet", dict(sheet_r=32, thickness=12, hole_r=4, centers=[[-10, 0], [10, 0]])),
    ("pillow_block", dict(base_l=140, base_w=44, base_h=18, bore_r=17.5, housing_r=34,
                          center_h=48, mount_hole_r=7, mount_pitch=106)),
])
def test_cx_readback(tmp_path, kind, params):
    spec = tmp_path / "job.yaml"
    spec.write_text(yaml.safe_dump(dict(kind=kind, parameters=params, part_id="test", units="mm")))
    brief = build_source(spec, tmp_path / "part.step")
    assert brief["step_readback"]["solid_count"] == 1


@pytest.mark.parametrize("change", ["units: inch", "units: mm\nunits: mm", "units: mm\nunknown: 5"])
def test_bad_design(tmp_path, change):
    spec = tmp_path / "bad.yaml"
    spec.write_text(EXAMPLE.read_text().replace("units: mm", change))
    with pytest.raises(ValueError):
        build_source(spec, tmp_path / "bad.step")
