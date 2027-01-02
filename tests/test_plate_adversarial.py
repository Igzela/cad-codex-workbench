"""Independent STEP fixtures. Never import the candidate or its job parser."""

import json
import math

import pytest
from build123d import Axis, Plane, Solid, export_step

from step_acceptance.plate import verify


FRAME = {"origin": [0, 0, 0], "x": [1, 0, 0], "z": [0, 0, 1]}
SIDE = {"origin": [27, -19, 51], "x": [0, 1, 0], "z": [1, 0, 0]}
HOLES = [(-14, 5, 4), (10, -7, 6), (4, 9, 3)]


def _check(tmp_path, shape, status, *, reason=None, holes=HOLES, frame=FRAME, disk=False):
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({
        "units": "mm", "frame": frame, "thickness": 10,
        "profile": {"diameter": 60} if disk else {"width": 60, "height": 40},
        "holes": holes,
    }))
    artifact = tmp_path / "independent.step"
    assert export_step(shape, artifact)
    report = verify(contract, artifact)
    assert report["status"] == status, report
    if status == "FAIL":
        assert report["integrity"]["status"] == "PASS", report
    if status != "PASS":
        assert reason and reason in report["reason"], report


def _bore(x, y, diameter, start=-1, end=11):
    return Solid.make_cylinder(diameter / 2, end - start, Plane((x, y, start)))


def _plate(holes, *, disk=False):
    shape = (Solid.make_cylinder(30, 10) if disk
             else Solid.make_box(60, 40, 10, Plane((-30, -20, 0))))
    for hole in holes:
        shape = shape.cut(_bore(*hole))
    return shape


@pytest.mark.parametrize("side", [False, True])
def test_independent_plate_accepts_permuted_tools_and_local_frame(tmp_path, side):
    shape = _plate(reversed(HOLES))
    if side:
        # Cycle world axes X -> Y -> Z -> X without the verifier's frame code.
        shape = shape.rotate(Axis((0, 0, 0), (1, 1, 1)), 120).translate((27, -19, 51))
    _check(tmp_path, shape, "PASS", frame=SIDE if side else FRAME)


LOCATION_ERROR = "missing, reused or ambiguous hole at"


@pytest.mark.parametrize("holes,reason", [
    pytest.param(HOLES[1:], "found 2 holes, expected 3", id="missing"),
    pytest.param(HOLES + [(20, 4, 3)], "found 4 holes, expected 3", id="extra"),
    pytest.param([(-13.9, 5, 4), *HOLES[1:]], LOCATION_ERROR, id="offset-0.10-mm"),
    pytest.param([(-14, 5, 6), (10, -7, 4), HOLES[2]], "diameter error 2.0 mm", id="diameters-swapped"),
    pytest.param([(-x, y, d) for x, y, d in HOLES], LOCATION_ERROR, id="mirrored"),
])
def test_rejects_wrong_hole_map(tmp_path, holes, reason):
    _check(tmp_path, _plate(holes), "FAIL", reason=reason)


@pytest.mark.parametrize("phase", [0, 1])
def test_disk_pattern_requires_absolute_phase(tmp_path, phase):
    nominal = [(18, 0, 4), (0, 18, 4), (-18, 0, 4), (0, -18, 4)]
    shape = _plate(nominal, disk=True).rotate(Axis.Z, phase)
    _check(tmp_path, shape, "FAIL" if phase else "PASS", holes=nominal, disk=True,
           reason=LOCATION_ERROR if phase else None)


@pytest.mark.parametrize("membrane", [False, True], ids=["blind", "opposed-blind"])
def test_rejects_obstructed_bore_even_with_correct_volume(tmp_path, membrane):
    # Leave 1 mm of stock in the first bore and remove exactly that volume
    # elsewhere. Opposed cuts have both expected mouths and the full axial span.
    shape = _plate(HOLES[1:])
    shape = shape.cut(_bore(*HOLES[0], end=4 if membrane else 9))
    if membrane:
        shape = shape.cut(_bore(*HOLES[0], start=5))
    depth = math.pi / 4
    shape = shape.cut(Solid.make_box(4, 4, depth + 1, Plane((18, 4, 10 - depth))))
    assert shape.volume == pytest.approx(_plate(HOLES).volume, abs=1e-7, rel=0)
    _check(tmp_path, shape, "FAIL", reason="expected two end planes, found")


@pytest.mark.parametrize("nominal,actual,disk", [
    pytest.param([(28, 0, 4)], [(27.995, 0, 4)], False, id="tangent-side"),
    pytest.param([(28, 0, 4)], [(27.995, 0, 4)], True, id="tangent-rim"),
    pytest.param([(0, 0, 4), (4, 0, 4)], [(0, 0, 4), (4.005, 0, 4)], False,
                 id="tangent-holes"),
])
def test_invalid_contract_cannot_hide_in_measurement_tolerance(tmp_path, nominal, actual, disk):
    # A valid STEP within 0.01 mm of a zero-web nominal design must not pass.
    reason = "touch or overlap" if len(nominal) == 2 else "touches or crosses the profile"
    _check(tmp_path, _plate(actual, disk=disk), "EXECUTION_ERROR", holes=nominal,
           disk=disk, reason=reason)
