import json
from pathlib import Path
import subprocess
import sys

from build123d import Compound, Plane, Solid, export_step


SCRIPT = Path(__file__).resolve().parents[1] / "docs/acceptance-evidence/compare_geometry.py"


def test_directory_rejects_lost_topology_and_reports_every_baseline(tmp_path):
    baseline, current = tmp_path / "base", tmp_path / "now"
    baseline.mkdir()
    current.mkdir()
    block = Solid.make_box(10, 10, 10)
    sheet = Solid.make_box(20, 20, 20).faces()[-1]
    assert export_step(block, baseline / "mixed.step")
    assert export_step(Compound(children=[block, sheet]), current / "mixed.step")
    sheet = Solid.make_box(20, 20, 20).faces()[-1]
    assert export_step(sheet, baseline / "surface.step")
    (current / "surface.step").write_bytes((baseline / "surface.step").read_bytes())
    for name in ("missing", "corrupt", "moved", "same"):
        (baseline / f"{name}.step").write_bytes((baseline / "mixed.step").read_bytes())
    (current / "corrupt.step").write_bytes(b"INVALID STEP")
    (current / "same.step").write_bytes((baseline / "same.step").read_bytes())
    assert export_step(Solid.make_box(10, 10, 10, Plane(origin=(1, 0, 0))), current / "moved.step")

    result = subprocess.run([sys.executable, str(SCRIPT), str(baseline), str(current)],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 1
    rows = {row["file"]: row for row in json.loads(result.stdout)}
    assert rows["mixed.step"]["status"] == "UNSUPPORTED"
    assert "candidate: mixed_solid" in rows["mixed.step"]["errors"][0]
    assert rows["surface.step"]["status"] == "FAIL"
    assert rows["surface.step"]["solids"] == 0
    for name in ("missing", "corrupt"):
        assert rows[f"{name}.step"]["status"] == "EXECUTION_ERROR"
    for name in ("mixed", "surface", "missing", "corrupt"):
        assert rows[f"{name}.step"]["max_symmetric_difference_mm3"] is None
    assert rows["same.step"]["status"] == "PASS"
    assert rows["moved.step"]["status"] == "FAIL"
    assert abs(rows["moved.step"]["max_symmetric_difference_mm3"] - 200) < 1e-6


def test_equal_center_members_ignore_export_order_but_still_grade_material(tmp_path):
    baseline, current = tmp_path / "base", tmp_path / "now"
    baseline.mkdir()
    current.mkdir()

    def write_pair(folder, name, radius, reverse):
        pin = Solid.make_cylinder(radius, 10)
        sleeve = Solid.make_cylinder(10, 10) - Solid.make_cylinder(5, 12, Plane(origin=(0, 0, -1)))
        pair = Compound(children=[sleeve, pin] if reverse else [pin, sleeve])
        assert export_step(pair, folder / name)

    for name, radius in (("same.step", 4), ("changed.step", 3.5)):
        write_pair(baseline, name, 4, False)
        write_pair(current, name, radius, True)
    result = subprocess.run([sys.executable, str(SCRIPT), str(baseline), str(current)],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 1
    rows = {row["file"]: row for row in json.loads(result.stdout)}
    assert rows["same.step"]["status"] == "PASS", rows
    assert rows["same.step"]["max_symmetric_difference_mm3"] < 1e-6
    assert rows["changed.step"]["status"] == "FAIL"
    assert abs(rows["changed.step"]["max_symmetric_difference_mm3"] - 117.80972451) < 1e-6


def test_disjoint_corner_pieces_with_identical_envelopes_and_volumes(tmp_path):
    def corner(offset):
        shape = (Solid.make_box(10, 1, 1, Plane(origin=(0, offset, offset)))
                 + Solid.make_box(1, 10, 1, Plane(origin=(offset, 0, offset)))
                 + Solid.make_box(1, 1, 10, Plane(origin=(offset, offset, 0))))
        return shape.translate((14, 0, 0))

    assert abs(corner(0).distance_to(corner(9)) - 8) < 1e-6
    baseline, current = tmp_path / "base", tmp_path / "now"
    for folder, offsets in ((baseline, (0, 9)), (current, (9, 0))):
        folder.mkdir()
        pair = Compound(children=[corner(offset) for offset in offsets])
        assert export_step(pair, folder / "corners.step")
    result = subprocess.run([sys.executable, str(SCRIPT), str(baseline), str(current)],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout
    assert json.loads(result.stdout)[0]["max_symmetric_difference_mm3"] < 1e-6

    # Duplicating one member must not match the other member to the same
    # candidate, even though every solid has the same envelope and volume.
    assert export_step(Compound(children=[corner(0), corner(0)]), current / "duplicate.step")
    (baseline / "duplicate.step").write_bytes((baseline / "corners.step").read_bytes())
    result = subprocess.run([sys.executable, str(SCRIPT), str(baseline), str(current)],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 1
    rows = {row["file"]: row for row in json.loads(result.stdout)}
    assert rows["duplicate.step"]["status"] == "FAIL"
    assert abs(rows["duplicate.step"]["max_symmetric_difference_mm3"] - 56) < 1e-6


def test_strict_inventory_distinguishes_extra_exports_from_baseline_replay(tmp_path):
    baseline, current = tmp_path / "base", tmp_path / "now"
    baseline.mkdir()
    current.mkdir()
    assert export_step(Solid.make_box(2, 3, 4), baseline / "body.STP")
    data = (baseline / "body.STP").read_bytes()
    for name in ("body.STP", "unplanned.STP", "spare.step", "notes.pdf"):
        (current / name).write_bytes(data)

    def run(*flags):
        result = subprocess.run([sys.executable, str(SCRIPT), str(baseline), str(current), *flags],
                                cwd=tmp_path, text=True, capture_output=True)
        return result.returncode, json.loads(result.stdout)

    code, rows = run()
    assert code == 0 and [r["file"] for r in rows] == ["body.STP"]
    code, rows = run("--exact-inventory")
    assert code == 1 and rows[0]["status"] == "PASS"
    assert [r["file"] for r in rows[1:]] == ["spare.step", "unplanned.STP"]
    for extra in rows[1:]:
        assert extra["status"] == "FAIL"
        assert extra["solids"] is None and extra["max_symmetric_difference_mm3"] is None
    (current / "unplanned.STP").unlink()
    (current / "spare.step").unlink()
    assert run("--exact-inventory")[0] == 0
    baseline.rename(tmp_path / "gone")
    code, rows = run("--exact-inventory")
    assert code == 1 and rows[0]["status"] == "EXECUTION_ERROR"
    baseline.mkdir()
    (current / "body.STP").unlink()
    code, rows = run("--exact-inventory")
    assert code == 1 and rows[0]["status"] == "NOT_TESTED"


def test_offset_sleeve_does_not_steal_the_pin_match(tmp_path):
    baseline, current = tmp_path / "base", tmp_path / "now"
    baseline.mkdir()
    current.mkdir()

    def write(folder, name, pin_x, sleeve_x, reverse):
        pin = Solid.make_cylinder(4, 10, Plane(origin=(pin_x, 0, 0)))
        sleeve = Solid.make_cylinder(10, 10, Plane(origin=(sleeve_x, 0, 0)))
        sleeve -= Solid.make_cylinder(5, 12, Plane(origin=(sleeve_x, 0, -1)))
        pair = [pin, sleeve]
        assert export_step(Compound(children=pair[::-1] if reverse else pair), folder / name)

    for name, shift, reverse in (("direct.step", 0.0005, False),
                                 ("reverse.step", 0.0005, True),
                                 ("excess.step", 0.005, True)):
        write(baseline, name, 0, 0.0005, False)
        write(current, name, shift, 0, reverse)

    result = subprocess.run([sys.executable, str(SCRIPT), str(baseline), str(current)],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 1
    rows = {row["file"]: row for row in json.loads(result.stdout)}
    for name in ("direct.step", "reverse.step"):
        assert rows[name]["status"] == "PASS", rows
        assert abs(rows[name]["max_symmetric_difference_mm3"] - 0.3) < 1e-5
    assert rows["excess.step"]["status"] == "FAIL"


def test_directory_does_not_pass_a_large_plate_with_unresolved_motion(tmp_path):
    baseline, current = tmp_path / "base", tmp_path / "now"
    baseline.mkdir()
    current.mkdir()
    # 2 * 3000 * 3000 * 1e-7 = 1.8 mm³, despite a shift at kernel resolution.
    for folder, z in ((baseline, 0), (current, 1e-7)):
        plate = Solid.make_box(3000, 3000, 5, Plane(origin=(0, 0, z)))
        assert export_step(plate, folder / "plate.step")

    result = subprocess.run([sys.executable, str(SCRIPT), str(baseline), str(current)],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 1
    row, = json.loads(result.stdout)
    if row["status"] == "FAIL":  # A kernel that resolves the two thin regions.
        assert abs(row["max_symmetric_difference_mm3"] - 1.8) < 1e-5
    else:
        assert row["status"] == "UNKNOWN"
        assert row["max_symmetric_difference_mm3"] is None
        assert [change["axis"] for change in row["bounds_changes"]] == ["z", "z"]
        for change in row["bounds_changes"]:
            assert abs(change["deviation_mm"] - 1e-7) < 1e-12
