from pathlib import Path
import math

from build123d import Compound, export_step
import pytest
import yaml

from examples.step_acceptance.build123d_models import box, cylinder
from step_acceptance.contract import parse_contract
from step_acceptance.verify import verify


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/step_acceptance/planar_contact.yaml"


def _measure(tmp_path, first, second, **updates):
    path = tmp_path / "seat.step"
    assert export_step(Compound(children=[second, first]), path)
    contract = yaml.safe_load(EXAMPLE.read_bytes())
    contract["checks"][-1].update(updates)
    source = tmp_path / "contact.yaml"
    source.write_text(yaml.safe_dump(contract))
    report = verify(source, path)
    row = report["checks"][-1]
    assert report["status"] == row["status"], report
    return row


@pytest.mark.parametrize("x, gap, status, reason, area", [
    (7, 0, "PASS", None, 30),
    (8, 0, "FAIL", "insufficient_contact_area", 20),
    (10, 0, "FAIL", "insufficient_contact_area", 0),
    (11, 0, "FAIL", "insufficient_contact_area", 0),
    (7.5, 0, "UNKNOWN", "contact_area_near_limit", 25),
    (7, 0.01, "FAIL", "separated_support_planes", None),
    (7, 2e-7, "FAIL", "separated_support_planes", None),
    (7, 1e-8, "UNKNOWN", "unresolved_plane_separation", None),
    (7, -1e-8, "UNKNOWN", "unresolved_plane_separation", None),
    (7, -0.1, "FAIL", "solid_interference", None),
])
def test_support_contact(tmp_path, x, gap, status, reason, area):
    row = _measure(tmp_path, box(10, 10, 5), box(10, 10, 5, (x, 0, 5 + gap)))
    assert row["status"] == status, row
    assert row.get("reason") == reason
    assert row["signed_plane_gap_mm"] == pytest.approx(gap, abs=1e-12)
    if area is None:
        assert "actual_area_mm2" not in row
    else:
        assert row["actual_area_mm2"] == pytest.approx(area)
    if reason == "solid_interference":
        assert row["overlap_mm3"] == pytest.approx(3)


def test_trimmed_face_excludes_through_bore(tmp_path):
    support = box(10, 10, 5) - cylinder(1, 7, (8.5, 5, -1))
    row = _measure(tmp_path, support, box(10, 10, 5, (7, 0, 5)), minimum_area_mm2=28)
    assert row["status"] == "FAIL", row
    assert row["actual_area_mm2"] == pytest.approx(30 - math.pi)


def test_x_face_and_cylindrical_tangency(tmp_path):
    row = _measure(tmp_path, box(10, 10, 10), box(5, 10, 10, (10, 0, 0)), axis="x")
    assert row["status"] == "PASS", row
    assert row["actual_area_mm2"] == pytest.approx(100)
    row = _measure(tmp_path, cylinder(5, 10, (5, 5, 0)), box(5, 10, 10, (10, 0, 0)), axis="x")
    assert row["status"] == "UNKNOWN", row
    assert row["reason"] == "no_unique_axis_aligned_support_face"


@pytest.mark.parametrize("key, value", [("axis", "xy"), ("minimum_area_mm2", 0), ("maximum_mm", 1), ("support_mode", "any")])
def test_invalid_contact_contract(key, value):
    contract = yaml.safe_load(EXAMPLE.read_bytes())
    contract["checks"][-1][key] = value
    with pytest.raises(ValueError, match=key):
        parse_contract(yaml.safe_dump(contract).encode())


@pytest.mark.parametrize("lift, mode, status, area", [
    (0, "single", "UNKNOWN", None),
    (0, "coplanar_total", "PASS", 40),
    (0.5, "coplanar_total", "FAIL", 20),
    (1e-6, "coplanar_total", "FAIL", 20),
    (1e-8, "coplanar_total", "UNKNOWN", None),
])
def test_split_feet_only_sum_coincident_patches(tmp_path, lift, mode, status, area):
    from build123d import Face, Solid, Wire

    # A Boolean cut can discard a microscopic lift before STEP export.
    profile = Wire.make_polygon([
        (0, 0, 5), (2, 0, 5), (2, 0, 7), (8, 0, 7), (8, 0, 5 + lift),
        (10, 0, 5 + lift), (10, 0, 10), (0, 0, 10),
    ])
    feet = Solid.extrude(Face(profile), (0, 10, 0))
    row = _measure(tmp_path, box(10, 10, 5), feet, support_mode=mode, second_inside_mm=[1, 2, 8])
    assert row["status"] == status, row
    if area is not None:
        assert row["actual_area_mm2"] == pytest.approx(area)
        assert row["support_face_counts"] == [1, 2 if not lift else 1]
    elif lift:
        assert row["reason"] == "unresolved_support_levels"
        assert row["detail"]["levels_mm"][1] - 5 == pytest.approx(lift, abs=1e-12)


def test_crossed_split_seats_measure_four_patches(tmp_path):
    base = box(10, 10, 5) - box(12, 6, 3, (-1, 2, 3))
    feet = box(10, 10, 5, (0, 0, 5)) - box(6, 12, 3, (2, -1, 4))
    row = _measure(tmp_path, base, feet, support_mode="coplanar_total", second_inside_mm=[1, 2, 8])
    assert row["status"] == "FAIL", row
    assert row["support_face_counts"] == [2, 2]
    assert row["actual_area_mm2"] == pytest.approx(16)


def test_near_coincident_trim_cannot_pass_at_rounded_area(tmp_path):
    # Native face common can return 100 even though the analytic area is 99.999997.
    row = _measure(tmp_path, box(10, 10, 5), box(10, 10, 5, (3e-7, 0, 5)),
                   second_inside_mm=[2, 2, 7], minimum_area_mm2=99.999999)
    assert row["status"] == "UNKNOWN", row
    assert row["reason"] == "contact_area_near_limit"


@pytest.mark.parametrize("point, status", [
    ([9, 2, 5], "PASS"), ([8.5, 5, 5], "FAIL"), ([7.5, 5, 5], "UNKNOWN"),
    ([9, 2, 5.1], "FAIL"), ([9, 2, 5.00000001], "UNKNOWN"),
])
def test_required_seat_points_exclude_holes_edges_and_wrong_planes(tmp_path, point, status):
    seat = box(10, 10, 5) - cylinder(1, 7, (8.5, 5, -1))
    row = _measure(tmp_path, seat, box(10, 10, 5, (7, 0, 5)), contact_points_mm=[point])
    assert row["actual_area_mm2"] > row["minimum_area_mm2"]
    assert row["status"] == status, row
    assert row["contact_points"][0]["status"] == status


def test_wide_left_foot_cannot_mask_missing_right_contact(tmp_path):
    base = box(10, 10, 5)
    bridge = box(10, 10, 5, (0, 0, 5)) - box(7, 12, 3, (4, -1, 4))
    row = _measure(tmp_path, base, bridge, second_inside_mm=[1, 2, 8],
                   contact_points_mm=[[1, 2, 5], [9, 2, 5]])
    assert row["actual_area_mm2"] == pytest.approx(40)
    assert row["status"] == "FAIL", row
    assert row["contact_points"][0]["status"] == "PASS"
    assert row["contact_points"][1]["support_states"] == ["IN", "OUT"]


@pytest.mark.parametrize("points", [[], 42, [[1, 2]], [[1, 2, True]]])
def test_bad_contact_points_are_invalid(points):
    contract = yaml.safe_load(EXAMPLE.read_bytes())
    contract["checks"][-1]["contact_points_mm"] = points
    with pytest.raises(ValueError, match="contact_points_mm"):
        parse_contract(yaml.safe_dump(contract).encode())
