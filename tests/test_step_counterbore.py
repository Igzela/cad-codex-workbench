from pathlib import Path

from build123d import export_step
import pytest
import yaml

from examples.step_acceptance.build123d_models import box, counterbore_block, cylinder
from step_acceptance.verify import verify


CONTRACT = Path(__file__).resolve().parents[1] / "examples/step_acceptance/counterbore_block.yaml"


@pytest.mark.parametrize("case, status, failed", [
    ("nominal", "PASS", []),
    ("shallow", "FAIL", ["counterbore_depth"]),
    ("small_pilot", "FAIL", ["pilot_diameter"]),
    ("small_recess", "FAIL", ["counterbore_diameter"]),
    ("reversed_axis", "FAIL", ["opening_axis"]),
    ("notched_shoulder", "UNKNOWN", []),
    ("off_axis", "UNKNOWN", []),
    ("blind_pilot", "UNKNOWN", []),
])
def test_counterbore_against_original_brep(tmp_path, case, status, failed):
    if case in ("nominal", "reversed_axis", "notched_shoulder"):
        part = counterbore_block()
        if case == "notched_shoulder":
            part -= box(12, 2, 6, (10, 9, 5))
    else:
        floor = 2 if case == "blind_pilot" else -1
        diameter = 2.5 if case == "small_pilot" else 3
        recess_x = 10.4 if case == "off_axis" else 10
        recess_z = 7 if case == "shallow" else 6
        recess_radius = 4.5 if case == "small_recess" else 5
        part = box(20, 20, 10) - cylinder(diameter, 12, (10, 10, floor))
        part -= cylinder(recess_radius, 6, (recess_x, 10, recess_z))

    artifact = tmp_path / "mount.step"
    assert export_step(part, artifact)
    contract = CONTRACT
    if case == "reversed_axis":
        modified = yaml.safe_load(CONTRACT.read_text())
        modified["checks"][0]["axis"] = [0, 0, -1]
        contract = tmp_path / "reverse.yaml"
        contract.write_text(yaml.safe_dump(modified))
    report = verify(contract, artifact)
    assert report["status"] == status, report
    check = report["checks"][0]
    if status == "UNKNOWN":
        assert check["reason"] == "no_proven_counterbore_at_datum"
        assert "actual" not in check
    else:
        assert check["failed_dimensions"] == failed
        assert check["actual"]["shoulder_mm"] == pytest.approx([10, 10, 7 if case == "shallow" else 6])
        assert check["actual"]["axis"] == pytest.approx([0, 0, 1])


def test_nearby_counterbores_are_ambiguous(tmp_path):
    mounting_block = box(40, 25, 10)
    for x in (10, 22):
        mounting_block -= cylinder(3, 12, (x, 10, -1))
        mounting_block -= cylinder(5, 6, (x, 10, 6))
    artifact = tmp_path / "ambiguous.step"
    assert export_step(mounting_block, artifact)
    contract = yaml.safe_load(CONTRACT.read_text())
    contract["checks"][0]["search_radius_mm"] = 15
    path = tmp_path / "ambiguous.yaml"
    path.write_text(yaml.safe_dump(contract))
    report = verify(path, artifact)
    assert report["status"] == "UNKNOWN", report
    assert report["checks"][0]["reason"] == "ambiguous_counterbores"
    assert report["checks"][0]["candidate_count"] == 2


@pytest.mark.parametrize("angle, offset, status", [
    (15, 0, "PASS"), (30, 0, "PASS"), (90, 0, "PASS"),
    (30, 0.001, "UNKNOWN"), (90, 0.4, "UNKNOWN"),
])
def test_shared_rotation_preserves_exact_local_coaxiality(tmp_path, angle, offset, status):
    import math
    from build123d import Axis

    part = box(20, 20, 10) - cylinder(3, 12, (10, 10, -1))
    part -= cylinder(5, 6, (10 + offset, 10, 6))
    artifact = tmp_path / "rotated.step"
    assert export_step(part.rotate(Axis.Y, angle), artifact)
    sine, cosine = math.sin(math.radians(angle)), math.cos(math.radians(angle))
    contract = yaml.safe_load(CONTRACT.read_bytes())
    contract["checks"][0].update(axis=[sine, 0, cosine],
                                 position_mm=[10 * cosine + 4 * sine, 10, 4 * cosine - 10 * sine])
    source = tmp_path / "rotated.yaml"
    source.write_text(yaml.safe_dump(contract))
    report = verify(source, artifact)
    assert report["status"] == status, report
    row = report["checks"][0]
    if offset:
        assert row["reason"] == "no_proven_counterbore_at_datum"
    else:
        assert row["actual"]["counterbore_depth_mm"] == pytest.approx(4)
        assert row["actual"]["shoulder_mm"] == pytest.approx(
            (10 * cosine + 6 * sine, 10, 6 * cosine - 10 * sine), abs=1e-9,
        )
