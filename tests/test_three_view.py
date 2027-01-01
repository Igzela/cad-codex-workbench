import json
from pathlib import Path
import sys

import ezdxf
import pytest
from build123d import Solid, export_step

from scripts import three_view as tv


def test_first_angle_step_readback(tmp_path, monkeypatch):
    source = tmp_path / "offset part.stp"
    export_step(Solid.make_box(51, 32, 17).translate((100, -20, 30)), str(source))
    monkeypatch.setattr(sys, "argv", ["three_view", "--mode", "preview", str(source), "--out", str(tmp_path)])
    assert tv.main() == 0
    folder, = tmp_path.glob("run-*")
    report = json.loads((folder / "workbench.json").read_bytes())
    assert report["manual_review_required"] and report["status"] == "review_required"
    assert report["size_mm"] == pytest.approx([51, 32, 17], abs=0.001)
    model = ezdxf.readfile(folder / "preview.dxf").modelspace()
    assert len(model.query("DIMENSION")) == 3
    assert {"LEFT_VISIBLE", "TOP_VISIBLE", "FRONT_VISIBLE"} <= {e.dxf.layer for e in model}


def test_invalid_step_stops_before_engine(tmp_path, monkeypatch):
    source = tmp_path / "bad.step"
    source.write_text("not a STEP")
    monkeypatch.setattr(sys, "argv", ["three_view", "--mode", "preview", str(source), "--out", str(tmp_path)])
    assert tv.main() == 1
    folder, = tmp_path.glob("run-*")
    assert not (folder / "preview.dxf").exists()
    assert json.loads((folder / "workbench.json").read_bytes())["status"] == "failed"


def test_v4_rejects_wrong_source_and_assembly():
    class Fake:
        def call(self, tool, **arguments):
            assert tool == "pro_strict_inventory"
            return dict(source_sha256="abc", edition="manufacturing-part", occurrences=[{}, {}])

    with pytest.raises(ValueError, match="mismatch"):
        tv.bind_part(Fake(), "input/model.step", "other")
    with pytest.raises(ValueError, match="one occurrence"):
        tv.bind_part(Fake(), "input/model.step", "abc")


def test_wrong_archive_stops_before_install(tmp_path):
    from scripts.install_three_view_v4 import install

    archive = tmp_path / "bad.zip"
    archive.write_bytes(b"untrusted")
    with pytest.raises(ValueError, match="SHA-256"):
        install(tmp_path / "app", [], archive)
    assert not (tmp_path / "app").exists()
