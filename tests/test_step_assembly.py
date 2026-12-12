from pathlib import Path

from build123d import Compound, export_step
import pytest
import yaml

from examples.step_acceptance.build123d_models import box, cylinder, shaft_clearance
from step_acceptance.contract import parse_contract
from step_acceptance.verify import verify


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/step_acceptance/shaft_clearance.yaml"


def _check(report):
    return next(item for item in report["checks"] if item["id"] == "shaft_to_bushing")


@pytest.mark.parametrize("offset, status, clearance, overlap", [
    (0, "PASS", 1, 0),
    (0.75, "FAIL", 0.25, 0),
    (1, "FAIL", 0, 0),
    (1.5, "FAIL", 0, 19.7333286024),
    (0.2, "UNKNOWN", 0.8, 0),
])
def test_shaft_clearance_from_actual_step(tmp_path, offset, status, clearance, overlap):
    exported = tmp_path / "assembly.step"
    assert export_step(shaft_clearance(offset), exported)
    report = verify(EXAMPLE, exported)
    assert report["status"] == status, report
    row = _check(report)
    assert row["actual_mm"] == pytest.approx(clearance)
    assert row["overlap_mm3"] == pytest.approx(overlap)
    if overlap > 0:
        bounds = row["interference_bounds_mm"]
        assert bounds["min_mm"][0] == pytest.approx(13.75)
        assert bounds["max_mm"][0] == pytest.approx(15.5)
    if clearance > 0:
        assert len(row["closest_points_mm"]) == 2
    if status == "UNKNOWN":
        assert row["reason"] == "clearance_at_kernel_resolution_of_minimum"


@pytest.mark.parametrize("point, status, reason, hits", [
    ([15.25, 10, 4], "UNKNOWN", "solid_selection_did_not_resolve", 2),
    ([0, 2, 4], "UNKNOWN", "solid_selection_did_not_resolve", 0),
    ([-1, 2, 4], "FAIL", "solid_selection_did_not_resolve", 0),
    ([10, 10, 4], "FAIL", "witnesses_select_the_same_solid", 1),
])
def test_unresolved_or_duplicate_witness_blocks_acceptance(tmp_path, point, status, reason, hits):
    artifact = tmp_path / "overlap.step"
    assert export_step(shaft_clearance(1.5), artifact)
    contract = yaml.safe_load(EXAMPLE.read_text())
    contract["checks"][-1]["first_inside_mm"] = point
    path = tmp_path / "contract.yaml"
    path.write_text(yaml.safe_dump(contract))
    report = verify(path, artifact)
    row = _check(report)
    assert report["status"] == status, report
    assert row["reason"] == reason
    assert row["selectors"]["first"]["interior_hits"] == hits
    assert "actual_mm" not in row


def test_clearance_does_not_depend_on_step_member_order(tmp_path):
    artifact = tmp_path / "reversed.step"
    assembly = shaft_clearance()
    assert export_step(Compound(children=list(reversed(assembly.children))), artifact)
    report = verify(EXAMPLE, artifact)
    assert report["status"] == "PASS", report
    assert _check(report)["actual_mm"] == pytest.approx(1)


@pytest.mark.parametrize("bore_radius, maximum, status, reason", [
    (5, 1.2, "PASS", None),
    (6, None, "PASS", None),
    (6, 1.2, "FAIL", "clearance_above_maximum"),
    (5, 1, "UNKNOWN", "clearance_at_kernel_resolution_of_maximum"),
    (4.5, 1.2, "FAIL", None),
])
def test_clearance_band_checks_loose_as_well_as_tight_fit(tmp_path, bore_radius, maximum, status, reason):
    bushing = box(20, 20, 8) - cylinder(bore_radius, 12, (10, 10, -2))
    shaft = cylinder(4, 14, (10, 10, -3))
    artifact = tmp_path / "fit.step"
    assert export_step(Compound(children=[bushing, shaft]), artifact)
    contract = yaml.safe_load(EXAMPLE.read_text())
    if maximum is not None:
        contract["checks"][-1]["maximum_mm"] = maximum
    path = tmp_path / "contract.yaml"
    path.write_text(yaml.safe_dump(contract))
    report = verify(path, artifact)
    row = _check(report)
    assert report["status"] == status, report
    assert row.get("reason") == reason
    assert row["actual_mm"] == pytest.approx(bore_radius - 4)
    if maximum is not None:
        assert row["deviation_from_maximum_mm"] == pytest.approx(bore_radius - 4 - maximum)
    else:
        assert "maximum_mm" not in row


@pytest.mark.parametrize("maximum", [0.5, 0.8, float("nan")])
def test_clearance_band_rejects_invalid_maximum(maximum):
    contract = yaml.safe_load(EXAMPLE.read_text())
    contract["checks"][-1]["maximum_mm"] = maximum
    with pytest.raises(ValueError, match="maximum_mm"):
        parse_contract(yaml.safe_dump(contract).encode())


@pytest.mark.parametrize("case, status", [
    ("clear", "PASS"),
    ("missing_pocket_with_witness_only", "UNKNOWN"),
    ("missing_pocket", "FAIL"),
    ("wrong_envelope", "FAIL"),
    ("envelope_limit", "UNKNOWN"),
    ("matching_envelopes", "UNKNOWN"),
])
def test_clearance_uses_measured_envelopes_for_contained_members(tmp_path, case, status):
    housing = box(10, 10, 10)
    insert = box(2, 2, 2).translate((4, 4, 4))
    if case == "clear":
        housing -= box(4, 4, 4).translate((3, 3, 3))
    if case == "matching_envelopes":
        housing = box(2.04, 2.04, 2.04).translate((3.98, 3.98, 3.98))
    artifact = tmp_path / "insert.step"
    assert export_step(Compound(children=[housing, insert]), artifact)

    contract = yaml.safe_load(EXAMPLE.read_text())
    check = contract["checks"][-1]
    check.update(first_inside_mm=[1, 1, 1], second_inside_mm=[5, 5, 5])
    if case == "clear":
        check["first_bounds"] = {"min_mm": [0, 0, 0], "max_mm": [10, 10, 10], "tolerance_mm": 0.05}
    elif case == "matching_envelopes":
        check["first_inside_mm"] = [3.99, 3.99, 3.99]
    if case != "missing_pocket_with_witness_only":
        envelope = {"min_mm": [4, 4, 4], "max_mm": [6, 6, 6], "tolerance_mm": 0.05}
        if case == "wrong_envelope":
            envelope["max_mm"] = [7, 6, 6]
        elif case == "envelope_limit":
            envelope["min_mm"] = [3.95, 4, 4]
        check["second_bounds"] = envelope
    path = tmp_path / "contract.yaml"
    path.write_text(yaml.safe_dump(contract))

    report = verify(path, artifact)
    assert report["status"] == status, report
    row = _check(report)
    selector = row["selectors"]["second"]
    if case == "clear":
        assert row["actual_mm"] == pytest.approx(1)
        assert row["overlap_mm3"] == 0
        assert row["selectors"]["first"]["bounds_max_deviation_mm"] == 0
    elif case == "missing_pocket":
        assert row["reason"] == "solid_interference"
        assert row["actual_mm"] == 0
        assert row["overlap_mm3"] == pytest.approx(8)
        assert row["interference_bounds_mm"]["min_mm"] == pytest.approx((4, 4, 4))
        assert selector["interior_hits"] == 1
    elif case in {"missing_pocket_with_witness_only", "matching_envelopes"}:
        assert selector["reason"] == "interior_witness_is_ambiguous"
        assert selector["interior_hits"] == 2
    elif case == "wrong_envelope":
        assert selector["reason"] == "witness_bounds_did_not_match"
        assert selector["nearest_bounds"]["max_mm"] == pytest.approx((6, 6, 6))
        assert selector["bounds_max_deviation_mm"] == pytest.approx(1)
    elif case == "envelope_limit":
        assert selector["reason"] == "witness_bounds_at_kernel_resolution_of_tolerance"
        assert selector["bounds_near_tolerance_hits"] == 1


@pytest.mark.parametrize("envelope", [
    {"min_mm": [4, 4, 4], "max_mm": [6, 6, 6]},
    {"min_mm": [4, 4, 4], "max_mm": [3, 6, 6], "tolerance_mm": 0.05},
    {"min_mm": [4, 4, 4], "max_mm": [6, 6, 6], "tolerance_mm": float("nan")},
])
def test_clearance_refuses_malformed_selector_bounds(envelope):
    contract = yaml.safe_load(EXAMPLE.read_text())
    contract["checks"][-1]["first_bounds"] = envelope
    with pytest.raises(ValueError, match="shaft_to_bushing"):
        parse_contract(yaml.safe_dump(contract).encode())
