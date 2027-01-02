"""Synthetic blind bore jobs and local material probes."""

import json
import sys

import pytest

from cx_integration.blind_ir import blind_graph, build_blind, main
from cx_integration.cad_ir import BuildCache, verify_incremental_equivalence
from cx_integration.pocket_ir import build_pocket


@pytest.fixture
def job():
    return {
        "units": "mm", "profile": {"width": 100, "height": 80}, "thickness": 12,
        "frame": {"origin": [0, 0, 0], "x": [1, 0, 0], "z": [0, 0, 1]},
        "holes": [[30, 20, 6]],
        "pocket": {"kind": "rectangle", "side": "bottom", "depth": 4,
                   "bounds": [-10, -12, 10, 12]},
        "blind": {"side": "top", "depth": 6, "holes": [[0, 0, 8], [-25, 8, 5]]},
    }


def test_shared_prefix_and_edits(job):
    cache = BuildCache()
    stock = build_pocket({k: v for k, v in job.items() if k != "blind"}, cache)
    assert stock.ok, stock.error
    first = build_blind(job, cache)
    assert first.ok, first.error
    assert first.rebuilt_nodes == ["blind"]
    assert first.cache_hits == ["profile", "solid", "pocket"]
    shape = first.outputs["blind"]
    assert not shape.is_inside((0, 0, 3))
    assert shape.is_inside((0, 0, 5))
    assert not shape.is_inside((0, 0, 7))
    job["blind"]["holes"].reverse()
    assert build_blind(job, cache).cache_hits == ["profile", "solid", "pocket", "blind"]

    for obj, key, value, rebuilt in [
        (job["blind"], "depth", 7, ["blind"]),
        (job["blind"], "holes", [[-20, 8, 5]], ["blind"]),
        (job["blind"], "side", "bottom", ["blind"]),
        (job["pocket"], "depth", 3, ["pocket", "blind"]),
        (job, "thickness", 15, ["solid", "pocket", "blind"]),
        (job, "holes", [[32, 20, 6]], ["profile", "solid", "pocket", "blind"]),
    ]:
        obj[key] = value
        inc = build_blind(job, cache)
        assert inc.ok, inc.error
        assert inc.rebuilt_nodes == rebuilt
        assert verify_incremental_equivalence(inc, build_blind(job))["equivalent"]


@pytest.mark.parametrize("side", ["bottom", "top"])
def test_oblique_ring_step(job, tmp_path, monkeypatch, side):
    import build123d as b

    job["frame"] = {"origin": [7, -4, 9], "x": [0.6, 0.8, 0], "z": [0.48, -0.36, 0.8]}
    job["profile"] = {"diameter": 100}
    job["holes"] = [[-15, 14, 6]]
    job["pocket"] = {"kind": "ring_tee", "inner": 30, "outer": 40, "half_width": 3,
                     "branch": "+x", "side": "top" if side == "bottom" else "bottom", "depth": 4}
    job["blind"] = {"side": side, "depth": 5, "holes": [[35, 0, 6], [12, 0, 4]]}
    src, out = tmp_path / "job.json", tmp_path / "output.step"
    src.write_text(json.dumps(job))
    monkeypatch.setattr(sys, "argv", ["blind_ir", str(src), str(out)])
    main()
    part = b.import_step(out)
    assert part.is_valid and len(part.solids()) == 1
    solid = part.solids()[0]

    def inside(x, y, along):
        z = along if side == "bottom" else 12 - along
        return solid.is_inside((7 + .6*x - .64*y + .48*z,
                                -4 + .8*x + .48*y - .36*z, 9 + .6*y + .8*z))

    for x, radius in [(35, 3), (12, 2)]:
        assert not inside(x, 0, 4.9)
        assert inside(x, 0, 5.1)
        assert not inside(x, 0, 8.1)
        assert inside(x, radius + .1, 2)
        assert not inside(x, radius - .1, 2)
    job["blind"]["depth"] = 8
    with pytest.raises(ValueError):
        blind_graph(job)


@pytest.mark.parametrize("edit", [
    {"side": "bottom"}, {"side": "back"}, {"depth": 8}, {"depth": 9},
    {"depth": 12, "holes": [[-20, 0, 4]]}, {"depth": False}, {"depth": 0},
    {"depth": float("nan")}, {"holes": []}, {"holes": [[48, 0, 4]]},
    {"holes": [[25, 20, 4]]}, {"holes": [[0, 0, 4], [4, 0, 4]]},
    {"holes": [[0, 0, -1]]}, {"holes": [[0, 0, 4, 5]]}, {"extra": True},
    {"holes": [[12, 0, 4]], "side": "bottom"},
])
def test_reject_invalid_envelopes(job, edit):
    job["blind"].update(edit)
    with pytest.raises(ValueError):
        blind_graph(job)
