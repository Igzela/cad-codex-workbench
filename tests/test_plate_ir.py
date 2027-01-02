"""Plate compiler and incremental execution tests."""

import json
import math
import sys

import pytest

from cx_integration.cad_ir import BuildCache, verify_incremental_equivalence
from cx_integration.plate_ir import build_plate, main, plate_graph


@pytest.fixture
def job():
    return {
        "units": "mm",
        "frame": {"origin": [0, 0, 0], "x": [1, 0, 0], "z": [0, 0, 1]},
        "profile": {"diameter": 100},
        "thickness": 8,
        "holes": [[10, 4, 8], [-20, 12, 4]],
    }


def test_incremental_and_permutation(job):
    cache = BuildCache()
    initial = build_plate(job, cache)
    assert initial.ok, initial.error
    assert initial.metrics["solid"].volume_mm3 == pytest.approx(math.pi * (2500 - 16 - 4) * 8)
    job["holes"].reverse()
    reordered = build_plate(job, cache)
    assert reordered.cache_hits == ["profile", "solid"]
    assert reordered.plan_digest == initial.plan_digest

    job["thickness"] = 10
    edited = build_plate(job, cache)
    assert edited.cache_hits == ["profile"]
    assert edited.rebuilt_nodes == ["solid"]
    assert verify_incremental_equivalence(edited, build_plate(job))["equivalent"]

    job["holes"][0][1] += 1
    moved = build_plate(job, cache)
    assert moved.rebuilt_nodes == ["profile", "solid"]
    assert verify_incremental_equivalence(moved, build_plate(job))["equivalent"]
    assert moved.metrics["solid"].com_mm[1] < edited.metrics["solid"].com_mm[1]


def test_local_frame_and_step_roundtrip(job, monkeypatch, tmp_path):
    import build123d as b

    job["profile"] = {"width": 100, "height": 60}
    cache = BuildCache()
    assert build_plate(job, cache).ok
    job["frame"] = {"origin": [11, -7, 22], "x": [0, 0, 1], "z": [1, 0, 0]}
    placed = build_plate(job, cache)
    assert placed.ok, placed.error
    assert placed.cache_hits == ["profile"]

    source, out = tmp_path / "job.json", tmp_path / "out.step"
    source.write_text(json.dumps(job))
    monkeypatch.setattr(sys, "argv", ["plate_ir", str(source), str(out)])
    main()
    part = b.import_step(out)
    assert part.is_valid and len(part.solids()) == 1
    assert tuple(part.bounding_box().min) == pytest.approx((11, -37, -28))
    assert tuple(part.bounding_box().max) == pytest.approx((19, 23, 72))
    assert part.volume == pytest.approx((6000 - 20 * math.pi) * 8)
    solid = part.solids()[0]
    assert not solid.is_inside((15, -11, 32))
    assert not solid.is_inside((15, -19, 2))
    assert solid.is_inside((15, -3, 32))
    with pytest.raises(SystemExit):
        main()


@pytest.mark.parametrize("change", [
    {"units": "in"}, {"thickness": True}, {"thickness": "8"}, {"thickness": 0},
    {"thickness": float("nan")}, {"profile": {"diameter": 5, "width": 3}},
    {"profile": {"width": 20, "height": 10}}, {"profile": {"diameter": -100}},
    {"holes": [[48, 0, 4]]}, {"holes": [[0, 0, 2], [4, 0, 6]]},
    {"holes": [[1, 1, 4], [1, 1, 4]]}, {"holes": [[0, 0, -1]]},
    {"holes": [[1, 2]]}, {"holes": [[0, float("inf"), 3]]},
    {"selectors": []}, {"output_slot": 1},
    {"frame": {"origin": [0, 0, 0], "x": [1, 0, 0], "z": [1, 0, 0]}},
    {"frame": {"origin": [0, 0, 0], "x": [1, 0, 0], "z": [0, 0, 2]}},
])
def test_reject_invalid_declarations(job, change):
    with pytest.raises(ValueError):
        plate_graph({**job, **change})
