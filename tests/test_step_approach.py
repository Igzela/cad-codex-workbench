import gzip
import hashlib
import json
from pathlib import Path

from build123d import export_step
import pytest
import yaml

from examples.step_acceptance.build123d_models import box, cylinder
from step_acceptance.contract import parse_contract
from step_acceptance.verify import verify


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/step_acceptance/socket_approach.yaml"


@pytest.mark.parametrize("radius, offset, length, status, clearance", [
    (5, 0, 20, "PASS", 3),
    (1, 0, 20, "FAIL", 1),
    (3, 1, 20, "FAIL", 2),
    (2.5, 0, 20, "UNKNOWN", 2.5),
    (1, 0, 5, "PASS", 3),
    (1, 0, 8, "FAIL", 5 ** 0.5),  # rounded end stops 2 mm short of the plate
    (1, 0, 1e-8, "UNKNOWN", None),
])
def test_bore_approach_is_measured_from_actual_opening(tmp_path, radius, offset, length, status, clearance):
    shape = box(20, 20, 10) - cylinder(3, 8, (10, 10, 4))
    shape += box(3, 20, 10, (0, 0, 10))
    shape += box(20, 20, 3, (0, 0, 20)) - cylinder(radius, 5, (10 + offset, 10, 19))
    path = tmp_path / "seat.step"
    assert export_step(shape, path)
    data = yaml.safe_load(EXAMPLE.read_bytes())
    data["checks"][0]["approach"]["length_mm"] = length
    contract = tmp_path / "accept.yaml"
    contract.write_text(yaml.safe_dump(data))
    report = verify(contract, path)
    assert report["status"] == status, report
    row = report["checks"][0]
    evidence = row["approach"]
    assert evidence["status"] == status
    assert evidence["start_mm"] == pytest.approx((10, 10, 10))
    assert evidence["end_mm"] == pytest.approx((10, 10, 10 + length))
    if clearance is not None:
        assert evidence["actual_radius_mm"] == pytest.approx(clearance)
    if status == "FAIL":
        assert row["failed_dimensions"] == ["approach"]
        assert 20 <= evidence["solid_point_mm"][2] <= 23


@pytest.mark.parametrize("fields", [
    {"kind": "through"}, {"approach": {"length_mm": 10}},
    {"approach": {"length_mm": 20, "minimum_radius_mm": 0}},
])
def test_bad_approach_contract(fields):
    data = yaml.safe_load(EXAMPLE.read_bytes())
    data["checks"][0].update(fields)
    with pytest.raises(ValueError, match="approach|minimum_radius_mm"):
        parse_contract(yaml.safe_dump(data).encode())


@pytest.mark.parametrize("negative, side, status", [
    (True, "negative", "PASS"), (True, "positive", "FAIL"), (False, "positive", "PASS"),
])
def test_approach_uses_measured_direction_and_only_passing_socket(tmp_path, negative, side, status):
    # The contract datum is inside the bore. Its center is displaced within tolerance.
    start = (10.02, 10, 6 if negative else 4)
    tool = cylinder(3, 8, start, (0, 0, -1 if negative else 1))
    path = tmp_path / "socket.step"
    assert export_step(box(20, 20, 10) - tool, path)
    data = yaml.safe_load(EXAMPLE.read_bytes())
    data["checks"][0].update(opening_side=side, position_mm=[10, 10, 5])
    contract = tmp_path / "accept.yaml"
    contract.write_text(yaml.safe_dump(data))
    report = verify(contract, path)
    row = report["checks"][0]
    assert report["status"] == status, report
    if status == "FAIL":
        assert row["approach"]["status"] == "NOT_TESTED"
        assert "actual_radius_mm" not in row["approach"]
    else:
        expected = (10.02, 10, -20 if negative else 30)
        assert row["approach"]["end_mm"] == pytest.approx(expected)


FIXTURES = Path(__file__).parent / "fixtures/step_approach"
REPLAYS = json.loads((FIXTURES / "manifest.json").read_bytes())


@pytest.mark.parametrize("case", REPLAYS, ids=lambda case: case["name"])
def test_foreign_cover_clearance(tmp_path, case):
    data = gzip.decompress((FIXTURES / case["name"]).read_bytes())
    assert hashlib.sha256(data).hexdigest() == case["step_sha256"]
    path = tmp_path / "cover.step"
    path.write_bytes(data)
    report = verify(EXAMPLE, path)
    assert report["status"] == case["status"], report
    row = report["checks"][0]
    assert row["actual"]["opening_side"] == "positive"
    approach = row["approach"]
    assert approach["status"] == case["status"]
    assert approach["actual_radius_mm"] == pytest.approx(case["radius_mm"])
    if case["status"] == "UNKNOWN":
        assert approach["reason"] == "approach_radius_near_limit"
    elif case["status"] == "FAIL":
        assert approach["reason"] == "insufficient_approach_clearance"
        assert approach["deviation_mm"] == pytest.approx(-1.5)
