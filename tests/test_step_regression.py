import json
import math
from pathlib import Path
import subprocess
import sys

from build123d import Compound, export_step
import pytest

from examples.step_acceptance.build123d_models import box, clevis, cylinder, split_block
from step_acceptance import regression
from step_acceptance.regression import compare_steps


ROOT = Path(__file__).resolve().parents[1]
MOUNT_REPAIR_BOX = (1, 14, -1, 9, 23, 9)


def _export(folder, name, shape):
    target = folder / f"{name}.step"
    assert export_step(shape, target)
    return target


@pytest.fixture(scope="module")
def clevis_steps(tmp_path_factory):
    folder = tmp_path_factory.mktemp("step-regression")
    return (
        _export(folder, "reference", clevis("nominal")),
        _export(folder, "moved", clevis("wrong-position")),
        _export(folder, "leak", clevis("wrong-position") - cylinder(2, 10, (55, 18, -1))),
    )


def test_equivalent_split_topology_passes_zero_volume_budget(tmp_path):
    plain = box(20, 20, 8) - cylinder(3, 12, (10, 10, -2))
    reference = _export(tmp_path, "plain", plain)
    candidate = _export(tmp_path, "split", split_block())
    report = compare_steps(reference, candidate, 0)
    assert report["status"] == "PASS", report
    assert report["inputs"]["reference"]["sha256"] != report["inputs"]["candidate"]["sha256"]
    assert report["graded_volume_mm3"] == 0
    assert report["changes"]["whole_model"]["removed"]["bounds_mm"] is None


def test_equal_volume_hole_movement_fails_whole_model(clevis_steps):
    reference, moved, _ = clevis_steps
    report = compare_steps(reference, moved, 0.1)
    assert report["status"] == "FAIL", report
    assert report["inputs"]["reference"]["volume_mm3"] == pytest.approx(report["inputs"]["candidate"]["volume_mm3"])
    changes = report["changes"]["whole_model"]
    assert changes["removed"]["volume_mm3"] == pytest.approx(changes["added"]["volume_mm3"])
    assert report["graded_volume_mm3"] == pytest.approx(95.5536850801)


def test_allowed_box_keeps_a_hole_repair_but_rejects_collateral_cut(clevis_steps):
    reference, moved, leak = clevis_steps
    accepted = compare_steps(reference, moved, 0, MOUNT_REPAIR_BOX)
    assert accepted["status"] == "PASS", accepted
    assert accepted["graded_volume_mm3"] == 0
    assert accepted["changes"]["whole_model"]["removed"]["volume_mm3"] > 0

    rejected = compare_steps(reference, leak, 0, MOUNT_REPAIR_BOX)
    assert rejected["status"] == "FAIL", rejected
    changes = rejected["changes"]["outside_allowed_box"]
    assert changes["added"]["volume_mm3"] == 0
    assert changes["removed"]["volume_mm3"] == pytest.approx(32 * math.pi)
    assert changes["removed"]["bounds_mm"]["min_mm"] == pytest.approx([53, 16, 0])
    assert changes["removed"]["bounds_mm"]["max_mm"] == pytest.approx([57, 20, 8])


def test_edit_crossing_allowed_boundary_measures_outside_volume(tmp_path):
    reference = _export(tmp_path, "short", box(10, 10, 10))
    candidate = _export(tmp_path, "long", box(12, 10, 10))
    report = compare_steps(reference, candidate, 99.9, (9, -1, -1, 11, 11, 11))
    assert report["status"] == "FAIL", report
    assert report["graded_volume_mm3"] == pytest.approx(100)
    assert report["changes"]["whole_model"]["added"]["volume_mm3"] == pytest.approx(200)
    assert report["changes"]["outside_allowed_box"]["added"]["bounds_mm"]["min_mm"] == pytest.approx([11, 0, 0])


@pytest.mark.parametrize("allowed_box, status, extrema", [
    (None, "UNKNOWN", {"min_mm", "max_mm"}),
    ((-1, -1, -1, 1, 11, 11), "UNKNOWN", {"max_mm"}),
    ((-1, -1, -1, 11, 11, 11), "PASS", set()),
    ((-1, 20, -1, 11, 30, 11), "UNKNOWN", {"min_mm", "max_mm"}),
])
def test_independent_extrema_detect_displacement_collapsed_by_boolean(tmp_path, allowed_box, status, extrema):
    shape = box(10, 10, 10)
    reference = _export(tmp_path, "at_origin", shape)
    candidate = _export(tmp_path, "shifted", shape.translate((2e-7, 0, 0)))
    report = compare_steps(reference, candidate, 0, allowed_box)
    assert report["status"] == status, report
    assert report["graded_volume_mm3"] == 0
    if status == "UNKNOWN":
        assert report["reason"] == "zero_partition_with_changed_extrema"
        assert all(change["axis"] == "x" for change in report["bounds_changes"])
        assert {change["extremum"] for change in report["bounds_changes"]} == extrema
        assert report["bounds_changes"][-1]["deviation_mm"] == pytest.approx(2e-7)


def test_multi_solid_comparison_returns_unsupported(tmp_path):
    reference = _export(tmp_path, "compound", Compound(children=[box(5, 5, 5), box(5, 5, 5, (10, 0, 0))]))
    report = compare_steps(reference, tmp_path / "unused.step", 0)
    assert report["status"] == "UNSUPPORTED"
    assert report["reason"] == "comparison_requires_one_solid"
    assert report["inputs"]["candidate"]["status"] == "NOT_TESTED"


def test_native_alerts_block_comparison(clevis_steps, monkeypatch):
    from OCP.BOPAlgo import BOPAlgo_AlertTooFewArguments, BOPAlgo_CellsBuilder

    operation = BOPAlgo_CellsBuilder()

    class WarnAfterPerform:
        def __getattr__(self, name):
            return getattr(operation, name)

        def Perform(self):
            operation.Perform()
            operation.AddWarning(BOPAlgo_AlertTooFewArguments())

    monkeypatch.setattr(regression, "BOPAlgo_CellsBuilder", WarnAfterPerform)
    reference, moved, _ = clevis_steps
    report = compare_steps(reference, moved, 0)
    assert report["status"] == "UNKNOWN"
    assert report["reason"] == "kernel_reported_partition_alerts"
    assert any("TooFewArguments" in alert for alert in report["detail"])


def test_invalid_box_is_an_execution_error(tmp_path):
    path = tmp_path / "unused.step"
    report = compare_steps(path, path, 0, (4, 0, 0, 1, 2, 3))
    assert report["status"] == "EXECUTION_ERROR"
    assert report["reason"] == "invalid_comparison_settings"


def test_bad_input_cli_produces_json(clevis_steps, tmp_path):
    reference, _, _ = clevis_steps
    corrupt = tmp_path / "broken.step"
    corrupt.write_bytes(b"invalid")
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts/compare_step.py"), str(reference), str(corrupt),
         "--volume-tolerance-mm3", "0"],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert completed.returncode == 2
    report = json.loads(completed.stdout)
    assert report["status"] == "EXECUTION_ERROR"
    assert report["reason"] == "step_input_failed"
    assert report["input"] == "candidate"


def test_unresolved_internal_bore_shift_with_unchanged_stock(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    before.mkdir()
    after.mkdir()

    def drilled(x):
        return box(3000, 3000, 3000) - cylinder(1000, 3002, (1500 + x, 1500, -1))

    reference = _export(before, "plate", drilled(0))
    candidate = _export(after, "plate", drilled(1e-7))
    # First-order symmetric difference 4*r*length*shift = 1.2 mm³.
    result = compare_steps(reference, candidate, 0.5)
    assert result["status"] == "UNKNOWN", result
    assert result["graded_volume_mm3"] == 0
    script = ROOT / "docs/acceptance-evidence/compare_geometry.py"
    run = subprocess.run([sys.executable, str(script), str(before), str(after)],
                         cwd=tmp_path, capture_output=True, text=True)
    assert run.returncode == 1
    row, = json.loads(run.stdout)
    assert row["status"] == "UNKNOWN"
    for report in (result, row):
        changes = report["bounds_changes"]
        assert {item["extremum"] for item in changes} == {"min_mm", "max_mm"}
        for item in changes:
            assert item["scope"] == "cylindrical_faces"
            assert item["axis"] == "x"
            assert item["deviation_mm"] == pytest.approx(1e-7, abs=1e-9)
    assert compare_steps(reference, reference, 0)["status"] == "PASS"
    allowed = (450, 450, -1, 2550, 2550, 3001)
    assert compare_steps(reference, candidate, 0, allowed)["status"] == "PASS"
    unrelated = (450, 3200, -1, 2550, 3300, 3001)
    assert compare_steps(reference, candidate, 0, unrelated)["status"] == "UNKNOWN"


def test_stock_scale_cannot_hide_missing_partition_cell(tmp_path):
    def drilled(x):
        return box(3000, 3000, 3000) - cylinder(1000, 3002, (1500 + x, 1500, -1))

    before = _export(tmp_path, "before", drilled(0))
    after = _export(tmp_path, "after", drilled(5e-7))
    # Two crescents of approximately 3 mm³ each. OCCT 8 returns only one.
    report = compare_steps(before, after, 4)
    if report["status"] == "FAIL":
        assert report["graded_volume_mm3"] == pytest.approx(6, abs=1e-4)
    else:
        assert report["status"] == "UNKNOWN", report
        assert report["reason"] == "signed_volume_balance_failed"
        detail = report["detail"]
        assert abs(detail["stock_delta_mm3"]) < 1e-4
        assert abs(detail["cell_delta_mm3"]) == pytest.approx(3, abs=1e-4)
        assert detail["noise_mm3"] < 0.001
