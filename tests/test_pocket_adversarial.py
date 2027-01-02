"""Cut STEP witnesses directly from stock without the plate IR or job parser."""

import json
import math

import pytest
from build123d import Axis, Plane, Solid, export_step

from step_acceptance.pocket import verify


RING = {"kind": "ring_tee", "side": "bottom", "depth": 5, "inner": 30,
        "outer": 37, "half_width": 3, "branch": "+x"}
RECT = {"kind": "rectangle", "side": "top", "depth": 4, "bounds": [-25, -15, 30, 12]}


def _check(tmp_path, shape, pocket, *, failure=None, equal_volume=True):
    disk = pocket["kind"] == "ring_tee"
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({
        "units": "mm", "thickness": 12,
        "frame": {"origin": [0, 0, 0], "x": [1, 0, 0], "z": [0, 0, 1]},
        "profile": {"diameter": 100} if disk else {"width": 120, "height": 80},
        "holes": [[40, 10, 4]], "pocket": pocket,
    }))
    # Three radial half-strips inside the ring, subtracting the two overlaps.
    strip = 3 * math.sqrt(30**2 - 3**2) + 30**2 * math.asin(3 / 30)
    area = math.pi * (37**2 - 30**2) + 3 * strip - 18 if disk else 55 * 27
    nominal = 12 * ((2500 * math.pi if disk else 120 * 80) - 4 * math.pi)
    nominal -= area * pocket["depth"]
    if equal_volume:
        assert shape.volume == pytest.approx(nominal, rel=0, abs=1e-6)
    artifact = tmp_path / "witness.step"
    assert shape.is_valid and len(shape.solids()) == 1
    assert export_step(shape, artifact)
    report = verify(contract, artifact)
    if failure:
        assert report["status"] == "FAIL", report
        assert report["reason"].startswith(failure), report
    else:
        assert report["status"] == "PASS", report
        assert report["holes_measured"] == 1
        assert report["depth_mm"] == pytest.approx(pocket["depth"])
        assert report["remaining_mm"] == pytest.approx(12 - pocket["depth"])
        assert report["floor_area_mm2"] == pytest.approx(area)
        assert report["volume_mm3"] == pytest.approx(nominal)


def _disk(*, angle=0, top=False, depth=5, bore_x=40, membrane=False, omit=False):
    body = Solid.make_cylinder(50, 12)
    if membrane:
        # Leave a 0.02 mm diaphragm. Its 0.251 mm³ is below the M1 volume tolerance.
        body = body.cut(Solid.make_cylinder(2, 7, Plane((40, 10, -1))),
                        Solid.make_cylinder(2, 7, Plane((40, 10, 6.02))))
    else:
        body = body.cut(Solid.make_cylinder(2, 14, Plane((bore_x, 10, -1))))
    if omit:
        return body
    # Tool ends lie entirely within annular stock. Fuse before cutting.
    h = depth + 1
    tool = Solid.make_cylinder(37, h).cut(Solid.make_cylinder(30, h))
    tool = tool.fuse(Solid.make_box(6, 66, h, Plane((-3, -33, 0))),
                     Solid.make_box(33, 6, h, Plane((0, -3, 0)))).clean()
    tool = tool.rotate(Axis.Z, angle).translate((0, 0, 12 - depth if top else -1))
    return body.cut(tool)


@pytest.mark.parametrize("reverse", [False, True])
def test_ring_control(tmp_path, reverse):
    pocket = dict(RING, side="top", branch="-x") if reverse else RING
    _check(tmp_path, _disk(angle=180 if reverse else 0, top=reverse), pocket)


BOUNDARY = ("pocket: unexpected straight boundary", "pocket: incorrect arc location")
LEVEL = "pocket: unexpected end plane"


@pytest.mark.parametrize("edits,reason,equal", [
    pytest.param({"angle": 90}, BOUNDARY, True, id="quarter-turn"),
    pytest.param({"angle": 180}, BOUNDARY, True, id="wrong-branch"),
    pytest.param({"top": True}, LEVEL, True, id="wrong-side"),
    pytest.param({"depth": 5.1}, LEVEL, False, id="depth-plus-0.10"),
    pytest.param({"omit": True}, "pocket: missing or split floor", False, id="absent-pocket"),
    pytest.param({"bore_x": 40.1}, "hole: ambiguous or misplaced", True, id="hole-shift-0.10"),
    pytest.param({"membrane": True}, LEVEL, False, id="opposed-blind"),
])
def test_ring_defects(tmp_path, edits, reason, equal):
    _check(tmp_path, _disk(**edits), RING, failure=reason, equal_volume=equal)


@pytest.mark.parametrize("offset,depth", [
    pytest.param(0, 4, id="control"),
    pytest.param(0.1, 4, id="translated-0.10"),
    pytest.param(0, 4.1, id="deeper-but-narrower"),
])
def test_rectangular_pocket_at_constant_volume(tmp_path, offset, depth):
    stock = Solid.make_box(120, 80, 12, Plane((-60, -40, 0)))
    bore = Solid.make_cylinder(2, 14, Plane((40, 10, -1)))
    tool = Solid.make_box(55 * 4 / depth, 27, depth + 1, Plane((-25 + offset, -15, 12 - depth)))
    failure = LEVEL if depth != 4 else BOUNDARY if offset else None
    _check(tmp_path, stock.cut(bore, tool), RECT, failure=failure)
