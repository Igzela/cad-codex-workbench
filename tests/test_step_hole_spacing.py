from pathlib import Path

from build123d import export_step
import pytest
import yaml

from examples.step_acceptance.build123d_models import box, cylinder
from step_acceptance.verify import verify


def _hole(check_id, x, normal=(0, 0, 1)):
    return {
        "id": check_id, "type": "cylindrical_hole", "kind": "through",
        "position_mm": [x, 10, 4], "axis": list(normal), "diameter_mm": 2,
        "diameter_tolerance_mm": 0.02, "position_tolerance_mm": 1.55,
        "angle_tolerance_deg": 0.05, "search_radius_mm": 1.7,
    }


def _checks():
    # The distance refers forward to both checks. One datum normal is reversed.
    return [
        {"id": "pattern_spacing", "type": "hole_center_distance", "first_id": "a",
         "second_id": "b", "expected_mm": 3, "tolerance_mm": 0.05},
        _hole("a", 8.5),
        _hole("b", 11.5, (0, 0, -1)),
    ]


def _contract(tmp_path, checks):
    path = tmp_path / "spacing.yaml"
    path.write_text(yaml.safe_dump({
        "version": 1, "artifact": {"format": "step", "units": "mm", "frame": "step_world"},
        "checks": checks,
    }))
    return path


def _artifact(tmp_path, centers):
    artifact = tmp_path / "block.step"
    part = box(20, 20, 8)
    for x in centers:
        part -= cylinder(1, 12, (x, 10, -2))
    assert export_step(part, artifact)
    return artifact


@pytest.mark.parametrize("centers, status, actual", [
    ((8.5, 11.5), "PASS", 3),
    ((10,), "FAIL", 0),
    ((8.5, 11.75), "FAIL", 3.25),
])
def test_spacing_grades_actual_distinct_bore_centers(tmp_path, centers, status, actual):
    report = verify(_contract(tmp_path, _checks()), _artifact(tmp_path, centers))
    assert report["status"] == status, report
    assert [row["id"] for row in report["checks"]] == ["pattern_spacing", "a", "b"]
    assert [row["status"] for row in report["checks"][1:]] == ["PASS", "PASS"]
    spacing = report["checks"][0]
    assert spacing["actual_mm"] == pytest.approx(actual)
    assert spacing["deviation_mm"] == pytest.approx(actual - 3)


def test_unproven_optional_bore_blocks_required_spacing(tmp_path):
    checks = _checks()
    checks[1].update(diameter_mm=3, required=False)
    report = verify(_contract(tmp_path, checks), _artifact(tmp_path, [8.5, 11.5]))
    assert report["status"] == "NOT_TESTED"
    assert report["checks"][0]["sources"] == {"a": "FAIL", "b": "PASS"}
    assert "actual_mm" not in report["checks"][0]


@pytest.mark.parametrize("defect", ["missing_id", "same_id", "different_plane", "allows_zero"])
def test_invalid_spacing_contract_fails_before_import(tmp_path, defect):
    relation, first, second = _checks()
    if defect == "missing_id":
        relation["second_id"] = "missing"
    elif defect == "same_id":
        relation["second_id"] = relation["first_id"]
    elif defect == "different_plane":
        second["position_mm"][2] = 5
    else:
        relation["tolerance_mm"] = 3
    report = verify(_contract(tmp_path, [relation, first, second]), tmp_path / "unused.step")
    assert report["status"] == "EXECUTION_ERROR"
    assert report["artifact"]["status"] == "NOT_TESTED"


def test_spacing_can_reuse_a_counterbore_measurement(tmp_path):
    template = Path(__file__).resolve().parents[1] / "examples/step_acceptance/counterbore_block.yaml"
    counterbore = yaml.safe_load(template.read_text())["checks"][0]
    straight = _hole("b", 25)
    spacing = {
        "id": "pitch", "type": "hole_center_distance", "first_id": counterbore["id"],
        "second_id": "b", "expected_mm": 15, "tolerance_mm": 0.05,
    }
    mounting_block = box(40, 20, 10) - cylinder(3, 12, (10, 10, -1))
    mounting_block -= cylinder(5, 6, (10, 10, 6))
    mounting_block -= cylinder(1, 12, (25, 10, -1))
    artifact = tmp_path / "mixed.step"
    assert export_step(mounting_block, artifact)
    report = verify(_contract(tmp_path, [spacing, counterbore, straight]), artifact)
    assert report["status"] == "PASS", report
    assert report["checks"][0]["actual_mm"] == pytest.approx(15)
