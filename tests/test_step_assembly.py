from pathlib import Path

from build123d import Compound, export_step
import pytest
import yaml

from examples.step_acceptance.build123d_models import shaft_clearance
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
