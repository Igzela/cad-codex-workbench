"""Independent drilled stock, including defects invisible to a volume check."""

import json
import math

import pytest
from build123d import Plane, Solid, export_step

from step_acceptance.blind import verify


THROUGH = [(40, 10, 4), (-40, -10, 6)]
BLIND = [(-10, 0, 6), (10, 0, 4), (42, -15, 6)]
VOLUME = 120 * 80 * 12 - 55 * 27 * 4 - math.pi * (13 * 12 + 22 * 5)


def _stock(*, through=THROUGH, blind=BLIND, depths=(5, 5, 5), wrong_side=False,
           slot_offset=0, no_slot=False):
    stock = Solid.make_box(120, 80, 12, Plane((-60, -40, 0)))
    tools = []
    if not no_slot:
        tools.append(Solid.make_box(55, 27, 5, Plane((-25 + slot_offset, -15, -1))))
    for x, y, d in through:
        tools.append(Solid.make_cylinder(d / 2, 14, Plane((x, y, -1))))
    for i, (x, y, d) in enumerate(blind):
        depth = depths[i]
        start = -1 if wrong_side and i == 2 else 12 - depth
        tools.append(Solid.make_cylinder(d / 2, depth + 1, Plane((x, y, start))))
    return stock.cut(*tools)


def _inspect(tmp_path, shape):
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({
        "units": "mm", "thickness": 12,
        "frame": {"origin": [0, 0, 0], "x": [1, 0, 0], "z": [0, 0, 1]},
        "profile": {"width": 120, "height": 80},
        "holes": THROUGH,
        "pocket": {"kind": "rectangle", "side": "bottom", "depth": 4,
                   "bounds": [-25, -15, 30, 12]},
        "blind": {"side": "top", "depth": 5, "holes": BLIND},
    }))
    artifact = tmp_path / "independent.step"
    assert shape.is_valid and len(shape.solids()) == 1
    assert export_step(shape, artifact)
    return verify(contract, artifact)


def test_local_web_includes_only_opposing_pocket(tmp_path):
    shape = _stock(blind=list(reversed(BLIND)))
    report = _inspect(tmp_path, shape)
    assert report["status"] == "PASS", report
    assert report["volume_mm3"] == pytest.approx(VOLUME)
    assert report["holes_measured"] == 2 and report["blind_count"] == 3
    rows = sorted(report["blind_holes"], key=lambda row: row["index"])
    assert [row["depth_mm"] for row in rows] == pytest.approx([5, 5, 5])
    assert [row["remaining_mm"] for row in rows] == pytest.approx([3, 3, 7])


@pytest.mark.parametrize("edits,reason,equal", [
    pytest.param({"wrong_side": True}, "blind:", True, id="wrong-side-outside-pocket"),
    pytest.param({"depths": (5.1, 5, 5)}, "blind:", False, id="depth-plus-0.10"),
    # Two equal diameters, opposite errors. The average depth is still correct.
    pytest.param({"depths": (5.1, 5, 4.9)}, "blind:", True, id="balanced-depths"),
    pytest.param({"depths": (8.1, 5, 5)}, "blind:", False, id="opens-into-pocket"),
    pytest.param({"depths": (5, 5, 13)}, "blind:", False, id="through-instead-of-blind"),
    pytest.param({"blind": [(-9.9, 0, 6), *BLIND[1:]]}, "blind:", True, id="shift-0.10"),
    pytest.param({"blind": [(-10, 0, 4), (10, 0, 6), BLIND[2]]}, "blind:", True,
                 id="diameters-swapped"),
    pytest.param({"blind": BLIND[:2]}, "blind:", False, id="missing-blind"),
    pytest.param({"blind": BLIND + [(36, 25, 4)], "depths": (5, 5, 5, 5)},
                 "blind:", False, id="extra-blind"),
    pytest.param({"blind": [*BLIND[:2], THROUGH[1]], "through": [THROUGH[0], BLIND[2]]},
                 "blind:", True, id="through-blind-exchanged"),
    pytest.param({"through": [(40.1, 10, 4), THROUGH[1]]}, "hole:", True, id="through-shift"),
    pytest.param({"through": THROUGH[:1]}, "hole:", False, id="missing-through"),
    pytest.param({"slot_offset": 0.1}, "pocket:", True, id="shifted-pocket"),
    pytest.param({"no_slot": True}, "pocket:", False, id="missing-pocket"),
])
def test_rejects_drilling_and_pocket_defects(tmp_path, edits, reason, equal):
    shape = _stock(**edits)
    if equal:
        assert shape.volume == pytest.approx(VOLUME, rel=0, abs=1e-6)
    report = _inspect(tmp_path, shape)
    assert report["status"] == "FAIL", report
    assert report["reason"].startswith(reason), report


def test_small_leak_between_blind_floor_and_opposite_pocket(tmp_path):
    # The recess and blind mouth still have the requested depths and diameters.
    # The extra removed volume is below the 0.5 mm³ global tolerance.
    shape = _stock().cut(Solid.make_cylinder(0.1, 5, Plane((-10, 0, 3))))
    assert VOLUME - shape.volume == pytest.approx(0.03 * math.pi)
    report = _inspect(tmp_path, shape)
    assert report["status"] == "FAIL", report
    assert report["reason"].startswith(("blind:", "pocket:")), report
