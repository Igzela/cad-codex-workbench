"""M2a local pocket geometry, STEP and cache regression tests."""

import json
import sys

import pytest

from cx_integration.cad_ir import BuildCache, verify_incremental_equivalence
from cx_integration.pocket_ir import build_pocket, main, pocket_graph


@pytest.fixture
def job():
    return {
        "units": "mm",
        "frame": {"origin": [0, 0, 0], "x": [1, 0, 0], "z": [0, 0, 1]},
        "profile": {"diameter": 100}, "thickness": 10,
        "holes": [[14, 12, 4], [-18, 10, 6], [45, 0, 4]],
        "pocket": {"kind": "ring_tee", "side": "bottom", "depth": 4,
                   "inner": 30, "outer": 40, "half_width": 3, "branch": "+x"},
    }


def test_mirror_side_and_depth(job):
    cache = BuildCache()
    first = build_pocket(job, cache)
    assert first.ok, first.error
    assert first.rebuilt_nodes == ["profile", "solid", "pocket"]
    part = first.outputs["pocket"]
    assert not part.is_inside((16, 0, 2))
    assert part.is_inside((-16, 0, 2))
    assert not part.is_inside((0, -16, 2))
    assert not part.is_inside((35, 0, 2))
    assert part.is_inside((35, 0, 5))
    job["holes"].reverse()
    assert build_pocket(job, cache).cache_hits == ["profile", "solid", "pocket"]

    for key, value in [("branch", "-x"), ("side", "top"), ("depth", 6)]:
        job["pocket"][key] = value
        edited = build_pocket(job, cache)
        assert edited.ok, edited.error
        assert edited.cache_hits == ["profile", "solid"]
        assert edited.rebuilt_nodes == ["pocket"]
        assert verify_incremental_equivalence(edited, build_pocket(job))["equivalent"]
        z = 2 if key == "branch" else 8
        part = edited.outputs["pocket"]
        assert part.is_inside((16, 0, z))
        assert not part.is_inside((-16, 0, z))
        assert part.is_inside((-16, 0, 10-z))
        assert part.is_inside((-16, 0, 5)) == (value != 6)

    job["holes"][0][1] += 1
    moved = build_pocket(job, cache)
    assert moved.rebuilt_nodes == ["profile", "solid", "pocket"]
    assert verify_incremental_equivalence(moved, build_pocket(job))["equivalent"]


@pytest.mark.parametrize("rectangle", [True, False])
def test_oblique_step(job, rectangle, tmp_path, monkeypatch):
    import build123d as b

    job["frame"] = {"origin": [7, -4, 9], "x": [0.6, 0.8, 0], "z": [0.48, -0.36, 0.8]}
    if rectangle:
        job["profile"] = {"width": 100, "height": 80}
        job["holes"] = [[40, 8, 6]]
        job["pocket"] = {"kind": "rectangle", "side": "top", "depth": 4,
                         "bounds": [-25, -15, 30, 12]}
    source, out = tmp_path / "job.json", tmp_path / "out.step"
    source.write_text(json.dumps(job))
    monkeypatch.setattr(sys, "argv", ["pocket_ir", str(source), str(out)])
    main()
    shape = b.import_step(out)
    assert shape.is_valid and len(shape.solids()) == 1
    solid = shape.solids()[0]

    def inside(x, y, z):
        return solid.is_inside((7 + .6*x - .64*y + .48*z,
                                -4 + .8*x + .48*y - .36*z, 9 + .6*y + .8*z))

    if rectangle:
        assert not inside(27, -13, 8)
        assert inside(27, -13, 5)
        assert inside(-27, 0, 8)
        assert inside(0, 14, 8)
        assert not inside(40, 8, 3)
    else:
        assert not inside(18, 0, 2)
        assert inside(-18, 0, 2)
        assert inside(18, 0, 6)
        assert not inside(0, 35, 2)
        assert not inside(14, 12, 7)


@pytest.mark.parametrize("edit", [
    {"inner": 4}, {"outer": 50}, {"half_width": 10}, {"inner": 40},
    {"depth": 0}, {"depth": 10}, {"depth": False}, {"depth": float("nan")},
    {"side": "front"}, {"branch": "+y"}, {"extra": "x"}, {"kind": "other"},
])
def test_invalid_ring(job, edit):
    job["pocket"].update(edit)
    with pytest.raises(ValueError):
        pocket_graph(job)


@pytest.mark.parametrize("hole", [[5, 0, 2], [-5, 0, 4], [42, 0, 4], [0, 22, 2]])
def test_hole_overlap_or_tangency(job, hole):
    job["holes"] = [hole]
    with pytest.raises(ValueError):
        pocket_graph(job)


@pytest.mark.parametrize("bounds", [
    [2, 0, 1, 3], [-40, -40, 1, 1], [0, 0, 14, 10], [1, 1, 2], [0, 0, 10, True],
])
def test_invalid_rectangle(job, bounds):
    job["pocket"] = {"kind": "rectangle", "side": "top", "depth": 3, "bounds": bounds}
    with pytest.raises(ValueError):
        pocket_graph(job)
