import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys

import pytest
import yaml
from build123d import Axis, Compound, Plane, Solid, Vector, export_step

from examples.step_acceptance.build123d_models import box, clevis, cylinder, sensor_block, split_block
from step_acceptance.verify import verify


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/step_acceptance"


def _step(tmp_path, shape, **kwargs):
    artifact = tmp_path / "candidate.step"
    assert export_step(shape, artifact, **kwargs)
    return artifact


def _contract(tmp_path, *checks):
    path = tmp_path / "contract.yaml"
    path.write_text(yaml.safe_dump({
        "version": 1, "artifact": {"format": "step", "units": "mm", "frame": "step_world"},
        "checks": list(checks),
    }))
    return path


def _checks(report):
    return {check["id"]: check for check in report["checks"]}


def _mount_check(**updates):
    checks = yaml.safe_load((EXAMPLES / "clevis.yaml").read_text())["checks"]
    return {**checks[-1], **updates}


@pytest.mark.parametrize("variant, status", [
    ("nominal", "PASS"),
    ("opposite_opening", "PASS"),
    ("wrong_angle", "FAIL"),
    ("flat_bottom", "FAIL"),
    ("truncated_tip", "UNKNOWN"),
    ("offset_tip", "UNKNOWN"),
    ("ungraded_tip", "UNKNOWN"),
])
def test_conical_blind_socket_from_exported_step(tmp_path, variant, status):
    opening = -1 if variant == "opposite_opening" else 1
    angle = 90 if variant == "wrong_angle" else 118
    cutter = cylinder(3, 7, (10, 9, 6), (0, 0, opening))
    if variant != "flat_bottom":
        small_radius = 0.3 if variant == "truncated_tip" else 0
        cone_x = 10.2 if variant == "offset_tip" else 10
        depth = (3 - small_radius) / math.tan(math.radians(angle / 2))
        cutter += Solid.make_cone(
            3, small_radius, depth, Plane(origin=(cone_x, 9, 6), z_dir=(0, 0, -opening)),
        )
    artifact = _step(tmp_path, box(24, 20, 12) - cutter)
    check = yaml.safe_load((EXAMPLES / "drilled_socket.yaml").read_text())["checks"][0]
    if opening == -1:
        check["position_mm"][2] = 2
    if variant == "ungraded_tip":
        del check["tip_angle_deg"], check["tip_angle_tolerance_deg"]
    contract = _contract(tmp_path, check)
    report = verify(contract, artifact)
    row = _checks(report)[check["id"]]
    assert report["status"] == status, report
    if status == "UNKNOWN":
        assert row["reason"] == "unresolved_bore_topology"
        assert "drill_tip" not in row["candidate"]
    elif variant == "flat_bottom":
        assert row["failed_dimensions"] == ["drill_tip"]
    else:
        assert row["actual"]["drill_tip"]["angle_deg"] == pytest.approx(angle)
        assert row["actual"]["drill_tip"]["depth_mm"] == pytest.approx(depth)
        assert row["actual"]["drill_tip"]["apex_mm"] == pytest.approx((10, 9, 6 - opening * depth))
        assert row["actual"]["length_mm"] == pytest.approx(6)
        assert set(end["role"] for end in row["actual"]["ends"]) == {"tip_start", "opening"}
        if variant == "wrong_angle":
            assert row["failed_dimensions"] == ["tip_angle"]
            assert row["deviations"]["tip_angle_deg"] == pytest.approx(-28)


@pytest.mark.parametrize("fields", [
    {"tip_angle_deg": 118},
    {"tip_angle_deg": 180, "tip_angle_tolerance_deg": 0.5, "kind": "blind"},
    {"tip_angle_deg": 118, "tip_angle_tolerance_deg": 0.5, "kind": "through"},
])
def test_contract_rejects_invalid_tip_angle(tmp_path, fields):
    report = verify(_contract(tmp_path, _mount_check(**fields)), tmp_path / "unopened.step")
    assert report["status"] == "EXECUTION_ERROR"
    assert report["contract"]["reason"] == "invalid_or_unreadable_contract"
    assert report["artifact"]["status"] == "NOT_TESTED"


@pytest.mark.parametrize("shell", [0, 1], ids=["outer", "void"])
def test_repeated_closed_shell_face_declaration_is_rejected(tmp_path, shell):
    artifact = _step(tmp_path, box(10, 10, 10) - box(4, 4, 4, (3, 3, 3)))
    contract = _contract(tmp_path, {"id": "valid", "type": "solid_validity"}, {
        "id": "volume", "type": "volume", "expected_mm3": 936, "tolerance_mm3": 0.05,
    })
    assert verify(contract, artifact)["status"] == "PASS"
    source = artifact.read_bytes()
    declarations = list(re.finditer(rb"\bCLOSED_SHELL\('',\((#\d+)([^)]*)\)\)", source))
    assert len(declarations) == 2
    chosen = declarations[shell]
    replacement = chosen[0][:-2] + b"," + chosen[1] + b"))"
    artifact.write_bytes(source[:chosen.start()] + replacement + source[chosen.end():])
    report = verify(contract, artifact)
    assert report["status"] == "EXECUTION_ERROR", report
    assert "repeats a face reference" in report["artifact"]["detail"]
    assert all(row["status"] == "NOT_TESTED" for row in report["checks"])


@pytest.mark.parametrize("entity, reason", [
    ("EDGE_CURVE", "same_sense inconsistent"),
    ("ORIENTED_EDGE", "disconnected edge loop"),
    ("FACE_BOUND", "edges without two opposing uses"),
])
def test_closed_shell_with_wrong_edge_or_bound_orientation_is_rejected(tmp_path, entity, reason):
    artifact = _step(tmp_path, box(10, 10, 10) - box(4, 4, 4, (3, 3, 3)))
    contract = _contract(tmp_path, {"id": "valid", "type": "solid_validity"})
    assert verify(contract, artifact)["status"] == "PASS"
    raw = artifact.read_bytes()
    pattern = rb"(\b" + entity.encode() + rb"\s*\([^;]*?,\s*)\.(T|F)\.(\s*\))"
    flipped, count = re.subn(
        pattern, lambda part: part[1] + (b".F." if part[2] == b"T" else b".T.") + part[3],
        raw, count=1,
    )
    assert count == 1
    artifact.write_bytes(flipped)
    report = verify(contract, artifact)
    assert report["status"] == "EXECUTION_ERROR", report
    assert reason in report["artifact"]["detail"]
    assert _checks(report)["valid"]["status"] == "NOT_TESTED"


@pytest.mark.parametrize("variant, status, reason", [
    ("valid_void", "PASS", None),
    ("backwards_void", "FAIL", "missing_or_invalid_solid"),
    ("external_void", "FAIL", "missing_or_invalid_solid"),
    ("void_contains_outer", "FAIL", "missing_or_invalid_solid"),
    ("reversed_shell", "FAIL", "nonpositive_signed_solid_volume"),
])
def test_shell_orientation_and_voids_are_graded_as_exchanged(tmp_path, variant, status, reason):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS, TopoDS_Iterator, TopoDS_Solid

    exterior = box(10, 10, 10)
    cavity = box(4, 4, 4, (3, 3, 3))
    if variant == "valid_void":
        shape = exterior - cavity
    elif variant == "reversed_shell":
        shape = Solid(TopoDS.Solid(exterior.wrapped.Reversed()))
    else:
        outer = cavity if variant == "void_contains_outer" else exterior
        if variant == "external_void":
            cavity = box(4, 4, 4, (11, 0, 0))
        elif variant == "void_contains_outer":
            cavity = exterior
        inner = cavity.wrapped if variant == "backwards_void" else cavity.wrapped.Reversed()
        builder = BRep_Builder()
        combined = TopoDS_Solid()
        builder.MakeSolid(combined)
        for boundary in (outer.wrapped, inner):
            shells = TopoDS_Iterator(boundary)
            assert shells.More()
            builder.Add(combined, shells.Value())
        shape = Solid(combined)
    artifact = _step(tmp_path, shape)
    if variant != "reversed_shell":
        assert b"BREP_WITH_VOIDS" in artifact.read_bytes()
    contract = _contract(tmp_path, {"id": "valid", "type": "solid_validity"}, {
        "id": "material", "type": "volume", "expected_mm3": 936, "tolerance_mm3": 0.01,
    })
    report = verify(contract, artifact)
    assert report["status"] == status, report
    assert report["artifact"]["integrity"].get("reason") == reason
    assert _checks(report)["material"]["status"] == ("PASS" if status == "PASS" else "NOT_TESTED")


@pytest.mark.parametrize("name, make", [("clevis", lambda: clevis("nominal")), ("sensor_block", sensor_block)])
def test_external_families(tmp_path, name, make):
    artifact = _step(tmp_path, make())
    contract = EXAMPLES / f"{name}.yaml"
    report = verify(contract, artifact)
    assert report["status"] == "PASS", report
    assert report["artifact"]["sha256"] == hashlib.sha256(artifact.read_bytes()).hexdigest()
    assert report["contract"]["sha256"] == hashlib.sha256(contract.read_bytes()).hexdigest()
    assert not report["feedback"]["attention"]
    if name == "sensor_block":
        socket = _checks(report)["sensor_socket"]["actual"]
        assert socket["kind"] == "blind"
        assert socket["length_mm"] == pytest.approx(12)


@pytest.mark.parametrize("pocket_x, status", [(4, "PASS"), (14, "FAIL")])
def test_volume_center_detects_misplaced_pocket_with_equal_size_and_volume(tmp_path, pocket_x, status):
    shape = box(40, 24, 8) - box(6, 4, 3, (pocket_x, 10, 6))
    artifact = _step(tmp_path, shape)
    report = verify(EXAMPLES / "key_pocket.yaml", artifact)
    rows = _checks(report)
    assert report["status"] == status, report
    assert rows["envelope"]["status"] == rows["material"]["status"] == "PASS"
    assert rows["balance"]["actual_mm"] == pytest.approx([20 + (17 - pocket_x) / 159, 12, 4 - 3 / 159])
    assert rows["balance"]["deviation_mm"] == pytest.approx([(4 - pocket_x) / 159, 0, 0])


def test_volume_center_requires_one_solid(tmp_path):
    artifact = _step(tmp_path, Compound(children=[box(4, 4, 4), box(4, 4, 4, (8, 0, 0))]))
    contract = _contract(tmp_path, {
        "id": "balance", "type": "center_of_volume", "expected_mm": [6, 2, 2], "tolerance_mm": 0.02,
    })
    report = verify(contract, artifact)
    assert report["status"] == "UNSUPPORTED"
    assert _checks(report)["balance"]["reason"] == "centroid_requires_one_solid"


@pytest.mark.parametrize(
    "variant, check_id, status, reason",
    [
        ("wrong-diameter", "base_mount", "FAIL", None),
        ("wrong-position", "base_mount", "FAIL", None),
        ("oversize", "envelope", "FAIL", None),
        ("missing", "base_mount", "FAIL", "bore_missing_from_search_region"),
        ("ambiguous", "base_mount", "UNKNOWN", "ambiguous_bore"),
        ("chamfered", "base_mount", "UNKNOWN", "unresolved_bore_topology"),
    ],
)
def test_negative_geometry(tmp_path, variant, check_id, status, reason):
    report = verify(EXAMPLES / "clevis.yaml", _step(tmp_path, clevis(variant)))
    check = _checks(report)[check_id]
    assert report["status"] == "FAIL"  # At least the target or volume is out of band.
    assert check["status"] == status, check
    assert check.get("reason") == reason
    assert "front_pin_bore" in report["feedback"]["passed"]
    assert check_id in report["feedback"]["attention"]
    if variant == "wrong-position":
        assert check["deviations"]["position_mm"] == pytest.approx([0, 1, 0])
        assert _checks(report)["material"]["status"] == "PASS"
    elif variant == "wrong-diameter":
        assert check["actual"]["diameter_mm"] == pytest.approx(5)
        assert check["deviations"]["diameter_mm"] == pytest.approx(-1)
    elif variant == "oversize":
        assert check["deviation"]["max_mm"] == pytest.approx([1, 0, 0])
    elif variant == "ambiguous":
        assert check["candidate_count"] == 2


@pytest.mark.parametrize("variant", ["ambiguous", "chamfered"])
def test_required_unknown_blocks_pass(tmp_path, variant):
    contract = _contract(tmp_path, _mount_check())
    report = verify(contract, _step(tmp_path, clevis(variant)))
    assert report["status"] == "UNKNOWN", report


def test_blind_rejected_for_through_requirement(tmp_path):
    block = box(12, 40, 10) - cylinder(3, 7, (5, 18, 3))
    report = verify(_contract(tmp_path, _mount_check()), _step(tmp_path, block))
    result = _checks(report)["base_mount"]
    assert result["status"] == "FAIL"
    assert result["actual"]["kind"] == "blind"
    assert result["failed_dimensions"] == ["kind"]


def test_convex_cylinder_is_not_a_bore(tmp_path):
    boss = cylinder(3, 8, (5, 18, 0))
    report = verify(_contract(tmp_path, _mount_check()), _step(tmp_path, boss))
    assert report["status"] == "FAIL"
    assert _checks(report)["base_mount"]["reason"] == "bore_missing_from_search_region"


def test_enclosed_cylindrical_void_is_unresolved(tmp_path):
    block = box(14, 35, 10) - cylinder(3, 5, (5, 18, 2))
    report = verify(_contract(tmp_path, _mount_check()), _step(tmp_path, block))
    assert report["status"] == "UNKNOWN"
    assert _checks(report)["base_mount"]["reason"] == "unresolved_bore_topology"


def test_oblique_openings_are_unresolved(tmp_path):
    block = box(15, 35, 8)
    # An oblique cylindrical cutter fails the circular rim condition.
    block -= cylinder(2, 12, (5, 18, -1), (0, 0.1, 1))
    report = verify(_contract(tmp_path, _mount_check()), _step(tmp_path, block))
    assert report["status"] == "UNKNOWN"
    assert _checks(report)["base_mount"]["reason"] == "unresolved_bore_topology"


def test_non_axis_aligned_bore_and_angle_deviation(tmp_path):
    rotation = Axis.X
    block = clevis("nominal").rotate(rotation, 25)
    position = tuple(Vector(5, 18, 4).rotate(rotation, 25))
    direction = tuple(Vector(0, 0, 1).rotate(rotation, 25))
    artifact = _step(tmp_path, block)
    contract = _contract(tmp_path, _mount_check(position_mm=position, axis=direction))
    report = verify(contract, artifact)
    assert report["status"] == "PASS", report
    direction = tuple(Vector(0, 0, 1).rotate(rotation, 26))
    contract = _contract(tmp_path, _mount_check(position_mm=position, axis=direction))
    report = verify(contract, artifact)
    assert report["status"] == "FAIL"
    check = _checks(report)["base_mount"]
    assert check["failed_dimensions"] == ["axis"]
    assert check["deviations"]["angle_deg"] == pytest.approx(1)


def _inch_step(tmp_path):
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    artifact = tmp_path / "inches.step"
    writer = STEPControl_Writer()
    previous = Interface_Static.CVal_s("write.step.unit")
    assert Interface_Static.SetCVal_s("write.step.unit", "INCH")
    try:
        shape = box(50.8, 76.2, 101.6, (25.4, 0, 0))
        assert writer.Transfer(shape.wrapped, STEPControl_AsIs) == IFSelect_RetDone
        assert writer.Write(str(artifact)) == IFSelect_RetDone
    finally:
        Interface_Static.SetCVal_s("write.step.unit", previous)
    content = artifact.read_bytes()
    assert b"CONVERSION_BASED_UNIT('INCH'" in content
    return artifact


@pytest.mark.parametrize("offset, status", [
    (1e-9, "PASS"), (1e-8, "EXECUTION_ERROR"), (1, "EXECUTION_ERROR"),
])
def test_millimetre_uncertainty_for_inch_geometry(tmp_path, offset, status):
    artifact = _inch_step(tmp_path)
    raw = artifact.read_bytes()
    millimetre = re.search(rb"(#\d+) = \( LENGTH_UNIT\(\) NAMED_UNIT\(\*\) SI_UNIT\(\.MILLI\.,\.METRE\.\)", raw)
    assert millimetre
    raw, count = re.subn(
        rb"(UNCERTAINTY_MEASURE_WITH_UNIT\(LENGTH_MEASURE\()[^)]+\),\s*#\d+",
        lambda m: m[1] + b"1.E-07)," + millimetre[1], raw,
    )
    assert count == 1
    raw, count = re.subn(
        rb"(LINE\('',(#\d+),#\d+\);\s*\2 = CARTESIAN_POINT\('',\()([^,]+),",
        lambda m: m[1] + f"{float(m[3]) + offset:.12f},".encode(), raw, count=1,
    )
    assert count == 1
    artifact.write_bytes(raw)
    report = verify(_contract(tmp_path, {"id": "valid", "type": "solid_validity"}), artifact)
    assert report["status"] == status, report
    if status == "EXECUTION_ERROR":
        assert "exceeding length uncertainty 3.93700787402e-09" in report["artifact"]["detail"]


@pytest.mark.parametrize("conversion, status", [
    ("original", "PASS"),
    ("generic_typed", "PASS"),
    ("wrong_exponents", "EXECUTION_ERROR"),
    ("wrong_measure_value", "EXECUTION_ERROR"),
    ("wrong_measure_entity", "EXECUTION_ERROR"),
])
def test_step_inches_are_normalized_to_mm(tmp_path, conversion, status):
    artifact = _inch_step(tmp_path)
    content = artifact.read_bytes()
    if conversion == "wrong_exponents":
        assert b"DIMENSIONAL_EXPONENTS(1.," in content
        artifact.write_bytes(content.replace(b"DIMENSIONAL_EXPONENTS(1.,", b"DIMENSIONAL_EXPONENTS(2.,", 1))
    elif conversion != "original":
        replacements = {
            "generic_typed": b"MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),",
            "wrong_measure_value": b"LENGTH_MEASURE_WITH_UNIT(PLANE_ANGLE_MEASURE(25.4),",
            "wrong_measure_entity": b"PLANE_ANGLE_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),",
        }
        source = rb"\bLENGTH_MEASURE_WITH_UNIT\(\s*(?:LENGTH_MEASURE\()?25\.4\)?,"
        content, count = re.subn(source, replacements[conversion], content)
        assert count == 1
        artifact.write_bytes(content)
    contract = _contract(tmp_path, {
        "id": "box", "type": "bounding_box", "min_mm": [25.4, 0, 0],
        "max_mm": [76.2, 76.2, 101.6], "tolerance_mm": 0.001,
    })
    report = verify(contract, artifact)
    assert report["status"] == status, report
    if status == "EXECUTION_ERROR":
        assert "length unit" in report["artifact"]["detail"]
        assert _checks(report)["box"]["status"] == "NOT_TESTED"


def test_two_solids_keep_count_and_gate_hole_selection(tmp_path):
    artifact = _step(tmp_path, Compound(children=[clevis("nominal"), box(4, 4, 4, (70, 0, 0))]))
    count = {"id": "body", "type": "solid_count", "expected": 1}
    report = verify(_contract(tmp_path, count, _mount_check()), artifact)
    checks = _checks(report)
    assert report["status"] == "FAIL"
    assert checks["body"]["actual"] == 2
    assert checks["base_mount"]["status"] == "UNSUPPORTED"


def test_only_surface_cannot_pass_integrity(tmp_path):
    from build123d import Face

    contract = _contract(tmp_path, {"id": "valid", "type": "solid_validity"}, _mount_check())
    artifact = _step(tmp_path, Face.make_rect(10, 20, Plane.XY))
    report = verify(contract, artifact)
    assert report["status"] == "FAIL"
    assert _checks(report)["valid"]["actual"]["solid_count"] == 0
    assert _checks(report)["base_mount"]["status"] == "NOT_TESTED"


def test_required_unsupported_blocks_pass(tmp_path):
    artifact = _step(tmp_path, box(4, 4, 4))
    unsupported = {"id": "strength", "type": "yield_strength"}
    valid = {"id": "valid", "type": "solid_validity"}
    for required, status in ((True, "UNSUPPORTED"), (False, "PASS")):
        report = verify(_contract(tmp_path, valid, {**unsupported, "required": required}), artifact)
        assert report["status"] == status
        assert _checks(report)["strength"]["status"] == "UNSUPPORTED"


@pytest.mark.parametrize("defect", ["garbage", "truncated", "missing", "invalid_reference"])
def test_unreadable_step_cli_keeps_json_and_skips_checks(tmp_path, defect):
    if defect == "garbage":
        artifact = tmp_path / "garbage.step"
        artifact.write_bytes(b"not a STEP")
    elif defect == "missing":
        artifact = tmp_path / "missing.step"
    else:
        artifact = _step(tmp_path, box(4, 4, 4))
        content = artifact.read_bytes()
        if defect == "truncated":
            content = content[:len(content) // 2]
        else:
            content = re.sub(rb"(ADVANCED_FACE\('[^']*',\(#)\d+", rb"\g<1>999999", content, count=1)
            assert content != artifact.read_bytes()
        artifact.write_bytes(content)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/verify_step.py"), str(EXAMPLES / "clevis.yaml"), str(artifact)],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode == 2, result
    report = json.loads(result.stdout)
    assert report["status"] == "EXECUTION_ERROR"
    assert all(row["status"] == "NOT_TESTED" for row in report["checks"])


@pytest.mark.parametrize("bad_check", [
    {"type": "volume", "expected_mm3": math.nan, "tolerance_mm3": 1},
    {"type": "solid_count", "expected": True},
    {"type": "solid_validity", "requird": False},
    {"type": "solid_validity", "required": False},
    _mount_check(axis=[0, 0, 0]),
])
def test_contract_errors_are_explicit(tmp_path, bad_check):
    contract = _contract(tmp_path, {"id": "bad", **bad_check})
    report = verify(contract, tmp_path / "missing.step")
    assert report["status"] == "EXECUTION_ERROR"
    assert report["contract"]["reason"] == "invalid_or_unreadable_contract"
    assert report["artifact"]["status"] == "NOT_TESTED"


def test_duplicate_yaml_key_rejected(tmp_path):
    contract = tmp_path / "bad.yaml"
    contract.write_text((EXAMPLES / "clevis.yaml").read_text().replace(
        "    diameter_mm: 10", "    diameter_mm: 10\n    diameter_mm: 9", 1,
    ))
    report = verify(contract, tmp_path / "missing.step")
    assert report["status"] == "EXECUTION_ERROR"
    assert "unique strings" in report["contract"]["detail"]


def test_counterbore_does_not_pass_plain_through_check(tmp_path):
    block = clevis("nominal") - cylinder(4, 3, (5, 18, 6))
    report = verify(_contract(tmp_path, _mount_check()), _step(tmp_path, block))
    assert report["status"] == "UNKNOWN"
    check = _checks(report)["base_mount"]
    assert check["reason"] == "unresolved_bore_topology"
    assert "length_mm" not in check["candidate"]


@pytest.mark.parametrize("depth, status", [(12, "PASS"), (9, "FAIL")])
def test_blind_hole_depth_and_end_locations(tmp_path, depth, status):
    block = box(44, 30, 20) - cylinder(3.5, depth + 1, (20, -1, 10), (0, 1, 0))
    artifact = _step(tmp_path, block)
    socket = next(check for check in yaml.safe_load((EXAMPLES / "sensor_block.yaml").read_text())["checks"]
                  if check["id"] == "sensor_socket")
    # The old dimensional checks pass on the shallow part. Depth is opt-in.
    assert verify(_contract(tmp_path, socket), artifact)["status"] == "PASS"
    socket.update(length_mm=12, length_tolerance_mm=0.05)
    report = verify(_contract(tmp_path, socket), artifact)
    result = _checks(report)["sensor_socket"]
    assert report["status"] == status, report
    assert result["deviations"]["length_mm"] == pytest.approx(depth - 12)
    assert result["failed_dimensions"] == ([] if status == "PASS" else ["length"])
    opening, bottom = result["actual"]["ends"]
    assert opening["role"] == "opening"
    assert opening["position_mm"] == pytest.approx([20, 0, 10])
    assert bottom["role"] == "bottom"
    assert bottom["position_mm"] == pytest.approx([20, depth, 10])


def test_through_hole_span_respects_datum_direction(tmp_path):
    artifact = _step(tmp_path, clevis("nominal"))
    contract = _contract(tmp_path, _mount_check(axis=[0, 0, -1], length_mm=8, length_tolerance_mm=0.01))
    report = verify(contract, artifact)
    assert report["status"] == "PASS", report
    assert _checks(report)["base_mount"]["actual"]["ends"] == [
        {"role": "opening", "position_mm": (5.0, 18.0, 8.0)},
        {"role": "opening", "position_mm": (5.0, 18.0, 0.0)},
    ]


def test_unresolved_bore_never_reports_measured_length(tmp_path):
    artifact = _step(tmp_path, clevis("chamfered"))
    contract = _contract(tmp_path, _mount_check(length_mm=8, length_tolerance_mm=0.01))
    report = verify(contract, artifact)
    assert report["status"] == "UNKNOWN", report
    candidate = _checks(report)["base_mount"]["candidate"]
    assert "length_mm" not in candidate
    assert "ends" not in candidate


@pytest.mark.parametrize("length_fields", [
    {"length_mm": 8}, {"length_tolerance_mm": 0.1},
    {"length_mm": 0, "length_tolerance_mm": 0.1},
    {"length_mm": 8, "length_tolerance_mm": -0.1},
])
def test_bore_length_requires_paired_valid_fields(tmp_path, length_fields):
    contract = _contract(tmp_path, _mount_check(**length_fields))
    report = verify(contract, tmp_path / "unused.step")
    assert report["contract"]["status"] == "EXECUTION_ERROR"
    assert "length" in report["contract"]["detail"]


@pytest.mark.parametrize("radius, status", [(3, "PASS"), (2.5, "FAIL")])
def test_split_cylindrical_wall_measured_as_one_bore(tmp_path, radius, status):
    artifact = _step(tmp_path, split_block(radius))
    report = verify(EXAMPLES / "split_block.yaml", artifact)
    bore = _checks(report)["bore"]
    assert bore["status"] == status, bore
    assert bore["actual"]["wall_face_count"] >= 2
    assert bore["actual"]["diameter_mm"] == pytest.approx(2 * radius)
    assert bore["actual"]["length_mm"] == pytest.approx(8)
    assert bore["failed_dimensions"] == ([] if status == "PASS" else ["diameter"])


@pytest.mark.parametrize("variant, status, failed", [
    ("nominal", "PASS", []),
    ("narrow", "FAIL", ["diameter"]),
    ("shallow", "FAIL", ["length"]),
    ("through", "FAIL", ["kind", "length"]),
    ("punctured_bottom", "UNKNOWN", []),
])
def test_split_blind_wall_and_closed_bottom_are_measured(tmp_path, variant, status, failed):
    from build123d.topology import SkipClean

    bottom_z = {"through": -2, "shallow": 4}.get(variant, 3)
    shape = split_block(2.5 if variant == "narrow" else 3, bottom_z=bottom_z)
    if variant == "punctured_bottom":
        with SkipClean():
            shape -= cylinder(0.5, 5, (11, 10, -1))
    report = verify(EXAMPLES / "split_blind_block.yaml", _step(tmp_path, shape))
    assert report["status"] == status, report
    row = _checks(report)["split_blind_socket"]
    if status == "UNKNOWN":
        assert row["reason"] == "unresolved_bore_topology"
        assert "actual" not in row
    else:
        assert row["actual"]["wall_face_count"] >= 2
        assert row["failed_dimensions"] == failed
        if variant != "through":
            assert row["actual"]["ends"][0]["role"] == "bottom"
            assert row["actual"]["ends"][0]["position_mm"] == pytest.approx((10, 10, bottom_z))


@pytest.mark.parametrize("defect", ["step", "interruption"])
def test_split_wall_with_changed_boundary_remains_unresolved(tmp_path, defect):
    from build123d.topology import SkipClean

    part = split_block()
    with SkipClean():
        if defect == "step":
            part -= cylinder(4, 4, (10, 10, 6))
        else:
            part -= box(11, 2, 2, (10, 9, 3))
    source = yaml.safe_load((EXAMPLES / "split_block.yaml").read_text())
    report = verify(_contract(tmp_path, source["checks"][-1]), _step(tmp_path, part))
    bore = _checks(report)["bore"]
    assert report["status"] == "UNKNOWN", report
    assert "actual" not in bore


@pytest.mark.parametrize("defect", ["missing", "conflicting", "wrong_dimension", "child_missing"])
def test_bad_step_length_units_block_acceptance(tmp_path, defect):
    shape = box(4, 4, 4)
    if defect == "child_missing":
        shape = Compound(children=[shape, box(4, 4, 4, (8, 0, 0))])
    artifact = _step(tmp_path, shape)
    content = artifact.read_bytes()
    count = 2 if defect == "child_missing" else 1
    control = _contract(
        tmp_path,
        {"id": "solids", "type": "solid_count", "expected": count},
        {
            "id": "bounds", "type": "bounding_box", "min_mm": [0, 0, 0],
            "max_mm": [12 if count == 2 else 4, 4, 4], "tolerance_mm": 0.01,
        },
    )
    assert verify(control, artifact)["status"] == "PASS"
    if defect == "wrong_dimension":
        content = content.replace(b"SI_UNIT(.MILLI.,.METRE.)", b"SI_UNIT(.MILLI.,.SECOND.)", 1)
    else:
        contexts = list(re.finditer(rb"GLOBAL_UNIT_ASSIGNED_CONTEXT\s*\(\s*\((#\d+),", content))
        if defect == "child_missing":
            assert len(contexts) >= 3
        target = contexts[-1] if defect == "child_missing" else contexts[0]
        if defect == "conflicting":
            content = content[:target.start(1)] + b"#999999," + content[target.start(1):]
            content = content.replace(
                b"ENDSEC;\nEND-ISO",
                b"#999999 = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT($,.METRE.) );\nENDSEC;\nEND-ISO",
            )
        else:
            content = content[:target.start(1)] + content[target.end():]
    assert content != artifact.read_bytes()
    artifact.write_bytes(content)
    report = verify(control, artifact)
    assert report["status"] == "EXECUTION_ERROR", report
    assert "length unit" in report["artifact"]["detail"]
    assert re.search(r"shape representation at model index [1-9]\d*", report["artifact"]["detail"])
    assert _checks(report)["solids"]["status"] == "NOT_TESTED"


@pytest.mark.parametrize("assignment, status", [
    ("missing", "EXECUTION_ERROR"),
    ("conflicting", "EXECUTION_ERROR"),
    ("wrong_dimension", "EXECUTION_ERROR"),
    ("negative_scale", "EXECUTION_ERROR"),
    ("wrong_conversion_exponents", "EXECUTION_ERROR"),
    ("wrong_conversion_measure", "EXECUTION_ERROR"),
    ("degree", "PASS"),
])
def test_step_plane_angle_context_is_explicit_and_dimensionally_valid(tmp_path, assignment, status):
    artifact = _step(tmp_path, clevis("nominal"))
    contract = EXAMPLES / "clevis.yaml"
    content = artifact.read_bytes()
    assert verify(contract, artifact)["status"] == "PASS"
    context = re.search(rb"GLOBAL_UNIT_ASSIGNED_CONTEXT\s*\(\s*\(#\d+,\s*(#\d+),", content)
    assert context
    radian = context[1]
    if assignment == "missing":
        replacement = b""
    elif assignment == "wrong_dimension":
        assert b"SI_UNIT($,.RADIAN.)" in content
        artifact.write_bytes(content.replace(b"SI_UNIT($,.RADIAN.)", b"SI_UNIT($,.STERADIAN.)", 1))
    else:
        conversion = b"-0.0174532925199433" if assignment == "negative_scale" else b"0.0174532925199433"
        degree = (
            b"#999997=(CONVERSION_BASED_UNIT('DEGREE',#999998)NAMED_UNIT(#999999)PLANE_ANGLE_UNIT());\n"
            b"#999998=PLANE_ANGLE_MEASURE_WITH_UNIT(PLANE_ANGLE_MEASURE(" + conversion + b")," + radian + b");\n"
            b"#999999=DIMENSIONAL_EXPONENTS(0.,0.,0.,0.,0.,0.,0.);\n"
        )
        if assignment == "wrong_conversion_exponents":
            degree = degree.replace(b"DIMENSIONAL_EXPONENTS(0.,", b"DIMENSIONAL_EXPONENTS(1.,")
        elif assignment == "wrong_conversion_measure":
            degree = degree.replace(b"(PLANE_ANGLE_MEASURE(", b"(LENGTH_MEASURE(")
        replacement = b"#999997," + (radian + b"," if assignment == "conflicting" else b"")
    if assignment != "wrong_dimension":
        content = content[:context.start(1)] + replacement + content[context.end():]
        if assignment != "missing":
            content = content.replace(b"ENDSEC;\nEND-ISO", degree + b"ENDSEC;\nEND-ISO")
        artifact.write_bytes(content)
    report = verify(contract, artifact)
    assert report["status"] == status, report
    if status == "EXECUTION_ERROR":
        assert "plane angle unit" in report["artifact"]["detail"]
        assert all(row["status"] == "NOT_TESTED" for row in report["checks"])


@pytest.mark.parametrize("tip", [False, True])
@pytest.mark.parametrize("side", [1, -1])
def test_blind_opening_follows_contract_axis_not_step_parameterization(tmp_path, tip, side):
    check = yaml.safe_load((EXAMPLES / "drilled_socket.yaml").read_text())["checks"][0]
    check["position_mm"][2] = 5
    origin = (10, 9, 5 - side)
    cutter = cylinder(3, 7, origin, (0, 0, side))
    if tip:
        cutter += Solid.make_cone(3, 0, 3 / math.tan(math.radians(59)),
                                  Plane(origin=origin, z_dir=(0, 0, -side)))
    else:
        del check["tip_angle_deg"], check["tip_angle_tolerance_deg"]
    path = _step(tmp_path, box(24, 20, 10) - cutter)
    assert verify(_contract(tmp_path, check), path)["status"] == "PASS"
    for axis in (1, -1):
        check["axis"] = [0, 0, axis]
        measured = "positive" if axis == side else "negative"
        for expected in ("positive", "negative"):
            report = verify(_contract(tmp_path, dict(check, opening_side=expected)), path)
            row = _checks(report)[check["id"]]
            assert report["status"] == ("PASS" if measured == expected else "FAIL"), report
            assert row["failed_dimensions"] == ([] if measured == expected else ["opening_side"])
            assert row["actual"]["opening_side"] == measured
            assert row["expected"]["opening_side"] == expected
            end = next(e for e in row["actual"]["ends"] if e["role"] == "opening")
            assert end["position_mm"][2] == pytest.approx(10 if side == 1 else 0)


@pytest.mark.parametrize("kind, side", [("through", "positive"), ("blind", "top"), ("blind", True)])
def test_opening_side_requires_blind_bore_and_explicit_side(tmp_path, kind, side):
    check = _mount_check(kind=kind, opening_side=side)
    report = verify(_contract(tmp_path, check), tmp_path / "unused.step")
    assert report["status"] == "EXECUTION_ERROR"
    assert "opening_side" in report["contract"]["detail"]
    assert report["artifact"]["status"] == "NOT_TESTED"


def test_split_socket_side_and_unresolved_bottom(tmp_path):
    from build123d.topology import SkipClean

    check = yaml.safe_load((EXAMPLES / "split_blind_block.yaml").read_bytes())["checks"][0]
    contract = _contract(tmp_path, dict(check, opening_side="negative"))
    shape = split_block(bottom_z=3)
    report = verify(contract, _step(tmp_path, shape))
    assert report["status"] == "FAIL"
    assert _checks(report)[check["id"]]["failed_dimensions"] == ["opening_side"]
    with SkipClean():
        shape -= cylinder(0.5, 5, (11, 10, -1))
    report = verify(contract, _step(tmp_path, shape))
    assert report["status"] == "UNKNOWN"
    assert "opening_side" not in _checks(report)[check["id"]]["candidate"]


def test_line_reparameterization_preserves_valid_reverse_sense(tmp_path):
    artifact = _step(tmp_path, box(10, 10, 10), write_pcurves=False)
    contract = _contract(tmp_path, {
        "id": "volume", "type": "volume", "expected_mm3": 1000, "tolerance_mm3": 0.001,
    })
    raw = artifact.read_bytes()
    # The first box edge is parameterized upward on the Z axis.
    upward = b"DIRECTION('',(0.,0.,1.))"
    header, edge = raw.split(b"EDGE_CURVE", 1)
    assert upward in edge
    reversed_direction = header + b"EDGE_CURVE" + edge.replace(upward, b"DIRECTION('',(0.,0.,-1.))", 1)
    artifact.write_bytes(reversed_direction)
    report = verify(contract, artifact)
    assert report["status"] == "EXECUTION_ERROR", report
    assert "same_sense inconsistent" in report["artifact"]["detail"]
    consistent, count = re.subn(rb"(EDGE_CURVE\([^;]*,)\.T\.", rb"\g<1>.F.", reversed_direction, count=1)
    assert count == 1
    artifact.write_bytes(consistent)
    report = verify(contract, artifact)
    assert report["status"] == "PASS", report
    assert _checks(report)["volume"]["actual_mm3"] == pytest.approx(1000)


@pytest.mark.parametrize("variant, offset, status", [
    ("single", 20, "EXECUTION_ERROR"),
    ("single", 0.00000005, "PASS"),
    ("assembly", 0.000001, "EXECUTION_ERROR"),
    ("void", 0.01, "EXECUTION_ERROR"),
])
def test_line_endpoint_distance_uses_own_shell_accuracy(tmp_path, variant, offset, status):
    base = box(10, 10, 10)
    if variant == "assembly":
        base = Compound(children=[base, box(5, 5, 5, (20, 0, 0))])
    elif variant == "void":
        base = base - box(4, 4, 4, (3, 3, 3))
    path = _step(tmp_path, base, write_pcurves=False)
    contract = _contract(tmp_path, {"id": "valid", "type": "solid_validity"})
    assert verify(contract, path)["status"] == "PASS"
    raw = path.read_bytes()
    if variant == "assembly":
        # A looser parent context must not mask corruption inside a child.
        raw = raw.replace(b"LENGTH_MEASURE(1.E-07)", b"LENGTH_MEASURE(0.01)", 1)
    shells = list(re.finditer(rb"\bCLOSED_SHELL\(", raw))
    assert len(shells) == (1 if variant == "single" else 2)
    start = shells[-1].start()
    point = re.search(rb"LINE\('',(#\d+),#\d+\);\s*\1 = CARTESIAN_POINT\('',\(([^,]+),", raw[start:])
    assert point
    changed = f"{float(point[2]) + offset:.12f}".encode()
    path.write_bytes(raw[:start + point.start(2)] + changed + raw[start + point.end(2):])
    report = verify(contract, path)
    assert report["status"] == status, report
    if status == "EXECUTION_ERROR":
        assert "exceeding length uncertainty" in report["artifact"]["detail"]
        assert _checks(report)["valid"]["status"] == "NOT_TESTED"


@pytest.mark.parametrize("defect", ["angle_unit", "angle_measure", "negative"])
def test_invalid_distance_uncertainty_blocks_transfer(tmp_path, defect):
    artifact = _step(tmp_path, box(10, 10, 10))
    raw = artifact.read_bytes()
    radian = re.search(rb"(#\d+) = [^;]*SI_UNIT\(\$,\.RADIAN\.\)", raw)
    assert radian
    match = re.search(rb"UNCERTAINTY_MEASURE_WITH_UNIT\(LENGTH_MEASURE\(1.E-07\),(#\d+)", raw)
    assert match
    replacements = {
        "angle_unit": match[0].replace(match[1], radian[1]),
        "angle_measure": match[0].replace(b"LENGTH_MEASURE", b"PLANE_ANGLE_MEASURE"),
        "negative": match[0].replace(b"1.E-07", b"-1.E-07"),
    }
    artifact.write_bytes(raw.replace(match[0], replacements[defect]))
    report = verify(_contract(tmp_path, {"id": "valid", "type": "solid_validity"}), artifact)
    assert report["status"] == "EXECUTION_ERROR", report
    assert "length uncertainty" in report["artifact"]["detail"]
    assert _checks(report)["valid"]["status"] == "NOT_TESTED"


@pytest.mark.parametrize("pcurves", [True, False])
@pytest.mark.parametrize("defect", ["translated_center", "wrong_radius", "wrong_plane"])
def test_displaced_step_circle_cannot_be_healed_into_a_pass(tmp_path, pcurves, defect):
    artifact = _step(tmp_path, box(10, 10, 10) - cylinder(2, 12, (5, 5, -1)), write_pcurves=pcurves)
    contract = _contract(tmp_path, {
        "id": "volume", "type": "volume", "expected_mm3": 1000 - 40 * math.pi, "tolerance_mm3": 0.001,
    })
    assert verify(contract, artifact)["status"] == "PASS"
    raw = artifact.read_bytes()
    circle = re.search(
        rb"CIRCLE\('',(#\d+),2\.\);\s*\1 = AXIS2_PLACEMENT_3D\('',(#\d+),#\d+,#\d+\);\s*"
        rb"\2 = CARTESIAN_POINT\('',\(5\.,5\.,([^,\)]+)\)\);", raw,
    )
    assert circle
    changed = {
        "translated_center": circle[0].replace(b"(5.,5.,", b"(5.,25.,"),
        "wrong_radius": circle[0].replace(b",2.);", b",2.1);"),
        "wrong_plane": circle[0].replace(b"(5.,5.," + circle[3], b"(5.,5.,4."),
    }
    artifact.write_bytes(raw.replace(circle[0], changed[defect]))
    report = verify(contract, artifact)
    assert report["status"] == "EXECUTION_ERROR", report
    assert "circular edge" in report["artifact"]["detail"]
    assert "exceeding length uncertainty" in report["artifact"]["detail"]
    assert _checks(report)["volume"]["status"] == "NOT_TESTED"


@pytest.mark.parametrize("pcurves", [True, False])
@pytest.mark.parametrize("defect", ["same_seam", "rotated_plane", "tangential_shift", "diagonal"])
def test_ring_support_can_disagree_away_from_seam(tmp_path, pcurves, defect):
    artifact = _step(tmp_path, box(10, 10, 10) - cylinder(2, 12, (5, 5, -1)), write_pcurves=pcurves)
    contract = _contract(tmp_path, {"id": "valid", "type": "solid_validity"})
    raw = artifact.read_bytes()
    circle = re.search(
        rb"CIRCLE\('',(#\d+),2\.\);\s*\1 = AXIS2_PLACEMENT_3D\('',(#\d+),(#\d+),#\d+\);\s*"
        rb"\2 = CARTESIAN_POINT\('',\(5\.,5\.,10\.\)\);\s*\3 = DIRECTION\('',\(0\.,0\.,1\.\)\);", raw,
    )
    assert circle
    # Both centers and radii below put the seam vertex at (7, 5, 10).
    changes = {
        "same_seam": circle[0].replace(b",2.);", b",1.);").replace(b"(5.,5.,10.", b"(6.,5.,10."),
        "rotated_plane": circle[0].replace(b"(0.,0.,1.)", b"(0.,1.,0.)"),
        "diagonal": circle[0].replace(b"(5.,5.,10.", b"(5.00000009,5.00000009,10."),
        "tangential_shift": circle[0].replace(b"(5.,5.,10.", b"(5.,5.000001,10."),
    }
    artifact.write_bytes(raw.replace(circle[0], changes[defect]))
    report = verify(contract, artifact)
    assert report["status"] == "EXECUTION_ERROR", report
    assert "maximum support distance" in report["artifact"]["detail"]
    assert _checks(report)["valid"]["status"] == "NOT_TESTED"


@pytest.mark.parametrize("variant, status, counts", [
    ("bore", "PASS", (13, 2, 0)),
    ("missing_accuracy", "UNKNOWN", (0, 0, 15)),
    ("ellipse", "UNSUPPORTED", (1, 0, 2)),
])
def test_required_shell_endpoint_evidence_is_not_vacuous(tmp_path, variant, status, counts):
    from build123d import Edge, Face, Wire

    if variant == "ellipse":
        solid = Solid.extrude(Face(Wire([Edge.make_ellipse(10, 5)])), (0, 0, 3))
    else:
        solid = box(10, 10, 10) - cylinder(2, 12, (5, 5, -1))
    artifact = _step(tmp_path, solid)
    if variant == "missing_accuracy":
        raw, count = re.subn(rb"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT\(\(#\d+\)\)", b"", artifact.read_bytes())
        assert count == 1
        artifact.write_bytes(raw)
    contract = _contract(tmp_path, {"id": "body", "type": "solid_validity"},
                         {"id": "edges", "type": "shell_edge_endpoints"})
    report = verify(contract, artifact)
    assert report["status"] == status, report
    assert _checks(report)["body"]["status"] == "PASS"
    assert _checks(report)["edges"]["status"] == status
    coverage = report["artifact"]["exchange_coverage"]
    assert coverage["shell_edges"] == sum(counts)
    assert coverage["endpoint_checks"] == {**dict(zip(("straight", "circular", "not_tested"), counts)), "spline": 0}
    if variant == "bore":
        assert "first_unmeasured_edge" not in coverage
        assert coverage["ring_supports"] == {"maximum": 4, "sampled": 0, "not_tested": 0}
    elif variant == "missing_accuracy":
        assert coverage["ring_supports"]["not_tested"] == 4
        assert coverage["shells_without_distance_limit"] == 1
        assert coverage["first_unmeasured_edge"]["reason"] == "missing_shell_distance_limit"
    else:
        sample = coverage["first_unmeasured_edge"]
        assert sample["curve_type"] == "StepGeom_Ellipse"
        assert sample["frame"] == "step_local" and sample["units"] == "native"
        assert len(sample["endpoints"]) == 2


def test_spline_endpoint_evidence_requires_matching_natural_domain(tmp_path):
    from build123d import Edge, Face, Wire

    profile = Wire([
        Edge.make_spline([(0, 0, 0), (4, -1, 0), (8, 0, 0)]),
        Edge.make_line((8, 0, 0), (8, 6, 0)),
        Edge.make_line((8, 6, 0), (0, 6, 0)),
        Edge.make_line((0, 6, 0), (0, 0, 0)),
    ])
    artifact = _step(tmp_path, Solid.extrude(Face(profile), (0, 0, 4)), write_pcurves=False)
    contract = _contract(tmp_path, {"id": "edges", "type": "shell_edge_endpoints"}, {
        "id": "volume", "type": "volume", "expected_mm3": 640 / 3, "tolerance_mm3": 0.001,
    })
    raw = artifact.read_bytes()
    spline = re.search(rb"(#\d+) = B_SPLINE_CURVE_WITH_KNOTS\('',2,\((#\d+),(#\d+),(#\d+)\)", raw)
    assert spline
    curve, a, b, c = spline.groups()
    reversed_poles = raw.replace(b",".join([a, b, c]), b",".join([c, b, a]), 1)
    reversed_edge = reversed_poles.replace(curve + b",.T.);", curve + b",.F.);", 1)
    # Extend the same parabola from t in [0,1] to [-0.5,1.5]. The trimmed
    # edge retains its vertices, but neither is now a natural spline endpoint.
    extended = raw
    for pole, xy in ((a, b"-4.,3."), (b, b"4.,-5."), (c, b"12.,3.")):
        extended, n = re.subn(
            pole + rb" = CARTESIAN_POINT\('',\([^,]+,[^,]+,",
            pole + b" = CARTESIAN_POINT('',(" + xy + b",", extended,
        )
        assert n == 1
    for data, status, witnessed in (
        (raw, "PASS", 2), (reversed_edge, "PASS", 2),
        (reversed_poles, "UNSUPPORTED", 1), (extended, "UNSUPPORTED", 1),
    ):
        artifact.write_bytes(data)
        report = verify(contract, artifact)
        assert report["status"] == status, report
        assert _checks(report)["volume"]["status"] == "PASS"
        counts = _checks(report)["edges"]["actual"]
        assert counts["spline"] == witnessed
        assert counts["not_tested"] == 2 - witnessed
        if status == "UNSUPPORTED":
            sample = report["artifact"]["exchange_coverage"]["first_unmeasured_edge"]
            assert sample["reason"] == "natural_spline_endpoints_do_not_match"
            assert sample["max_endpoint_distance"] > sample["length_uncertainty"]
            assert sample["endpoints"] == [(0, 0, 4), (8, 0, 4)]
