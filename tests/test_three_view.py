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
    monkeypatch.setattr(sys, "argv", ["three_view", str(source), "--out", str(tmp_path)])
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
    monkeypatch.setattr(sys, "argv", ["three_view", str(source), "--out", str(tmp_path)])
    assert tv.main() == 1
    folder, = tmp_path.glob("run-*")
    assert not (folder / "preview.dxf").exists()
    assert json.loads((folder / "workbench.json").read_bytes())["status"] == "failed"


@pytest.mark.parametrize("mode", ["quote", "professional"])
def test_toolkit_protocol_and_tamper(tmp_path, mode):
    # A protocol fixture, not a substitute for a live toolkit run.
    entry = tmp_path / "mcp" / "cad-three-view" / "project.py"
    entry.parent.mkdir(parents=True)
    entry.write_text('''
import json, sys, hashlib
from pathlib import Path
if "--review" in sys.argv:
    print("{}")
    raise SystemExit
job = Path("output/auto-123456789abc")
job.mkdir(parents=True)
manifest = {}
for page in ("sheet", "supplement"):
    for name in [page + ext for ext in (".dxf", ".pdf", ".png")] + [
        "dimensions.json" if page=="sheet" else "supplement_dimensions.json"
    ]:
        (job/name).write_bytes(b"fixture")
        manifest[name] = hashlib.sha256(b"fixture").hexdigest()
data = dict(mode=sys.argv[sys.argv.index("--auto")+1], status="review_required",
            source_sha256=hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest(),
            manual_review_required=True, sheet_count=2, files_sha256=manifest,
            supplement=True, gap_count=1, coverage_gaps=["depth"])
raw = json.dumps(data).encode()
(job/"review.json").write_bytes(raw)
(job/"result.json").write_text(json.dumps(dict(data, review_sha256=hashlib.sha256(raw).hexdigest())))
print(json.dumps({"job":job.as_posix()}))
''', encoding="utf-8")
    source = tmp_path / "part.step"
    source.write_bytes(b"source")
    pages, info = tv.toolkit_run(source, tmp_path, Path(sys.executable), tmp_path, mode, True)
    assert info["gap_count"] == 1
    assert [p.name for p in pages] == ["sheet.dxf", "supplement.dxf"]
    with pytest.raises(ValueError):
        tv.checked_pages(pages[0].parent, "wrong", mode)
    pages[-1].write_bytes(b"changed")
    with pytest.raises(ValueError, match="Invalid artifact"):
        tv.checked_pages(pages[0].parent, tv.digest(source), mode)
