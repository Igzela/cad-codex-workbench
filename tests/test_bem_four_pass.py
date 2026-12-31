"""Reference geometry, nontrivial mutants and a small real STEP round trip."""

import csv
import json
from math import dist, hypot
from itertools import combinations

import pytest

from experiments.bem_four_pass.layout import audit, read_spec, sites


def test_candidate():
    p = read_spec()
    rows = sites(p)
    audit(p, rows)
    assert rows == sites(p)
    assert [sum(r[1] == k for r in rows) for k in range(1, 5)] == [98] * 4
    assert [r[0] for r in rows[94:98]] == ["P1_23_1", "P1_22_4", "P1_17_9", "P1_13_11"]
    assert max(hypot(x, y) for _, _, x, y in rows) == pytest.approx(369.042003)
    distances = [dist(a[2:], b[2:]) for a, b in combinations(rows, 2)]
    assert len(distances) == 76636
    assert min(distances) == pytest.approx(32)
    assert sum(abs(d - 32) < 1e-7 for d in distances) == 944
    for sign in (-1, 1):
        assert sum(sign * y + 12.75 <= 198.5 for _, _, _, y in rows) == 322
        assert min(abs(sign * y - 198.5) - 12.75 for _, _, _, y in rows) > 10.45


@pytest.mark.parametrize("key,value,reason", [
    ("pitch", 34, "fixed lattice"), ("edge_web", 16, "fixed lattice"),
    ("lane_width", 26, "fixed lattice"), ("tubes", 391, "multiple"),
    ("tubes", True, "tubes"), ("baffles", 1.5, "integer"),
    ("od", float("nan"), "od"), ("wall", 12.5, "bore"),
    ("spacing", 200, "axial"), ("length", float("inf"), "length"),
    ("cut_fraction", 0.5, "cut_fraction"), ("unit", "in", "mm"),
    ("sheet_hole", 24, "sheet_hole"), ("baffle_hole", 32, "baffle_hole"),
    ("unrecognised", 1, "complete"),
])
def test_invalid(key, value, reason):
    with pytest.raises(ValueError, match=reason):
        sites({**read_spec(), key: value})


def test_mutations():
    p = read_spec()
    rows = sites(p)
    name, k, x, y = rows[0]
    for reason, changed in [
        ("count", rows[1:]),
        ("duplicate", [rows[1], *rows[1:]]),
        ("off lattice", [(name, k, x + 0.15, y), *rows[1:]]),
        ("lane/pass", [(name, k, -16, y), *rows[1:]]),
        ("lane/pass", [(name, 2, x, y), *rows[1:]]),
        ("address", [("wrong", k, x, y), *rows[1:]]),
        ("cut", [("P1_3_7", k, x, y * 7), *rows[1:]]),
        ("unbalanced", [("P1_10_12", k, -160, y * 12), *rows[1:]]),
    ]:
        with pytest.raises(ValueError, match=reason):
            audit(p, changed)


def test_round_trip_and_post_export_errors(tmp_path):
    from build123d import Location, import_step
    from experiments.bem_four_pass.model import generate, verify

    small = dict(read_spec(), tubes=12, baffles=2, length=500)
    out = tmp_path / "out"
    assert generate(small, out)["products"] == 16
    assert json.loads((out / "check.json").read_text())["tube_count"] == 12
    with (out / "candidate.csv").open(newline="") as f:
        assert len(list(csv.DictReader(f))) == 12
    with pytest.raises(FileExistsError):
        generate(small, out)
    step = out / "candidate.step"
    shape = import_step(step)
    rear = next(child for child in shape.children if child.label == "sheet_rear")
    rear.move(Location((1, 0, 0)))
    with pytest.raises(ValueError, match="sheet_rear"):
        verify(small, sites(small), shape)
    shape = import_step(step)
    shape.children[0].label = "unexpected"
    with pytest.raises(ValueError, match="product set"):
        verify(small, sites(small), shape)
