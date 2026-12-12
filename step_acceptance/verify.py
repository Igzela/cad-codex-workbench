"""Measure a STEP artifact against an independent acceptance contract."""

from __future__ import annotations

from functools import cached_property
import hashlib
from importlib.metadata import version
from io import BytesIO
import json
import math
from pathlib import Path

from validators.common.geometry import dot, norm, scale, sub
from step_acceptance.contract import CHECK_FIELDS, parse_contract


class StepGeometry:
    def __init__(self, content: bytes):
        from build123d import Solid
        from build123d.topology import downcast
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_Reader
        from OCP.TCollection import TCollection_AsciiString
        from OCP.TopAbs import TopAbs_COMPOUND, TopAbs_COMPSOLID, TopAbs_SOLID
        from OCP.TopoDS import TopoDS_Iterator

        from step_acceptance.declarations import validate_exchange_declarations

        reader = STEPControl_Reader()
        if reader.ReadStream("artifact.step", BytesIO(content)) != IFSelect_RetDone:
            raise ValueError("OCCT could not read the STEP stream")
        session = reader.WS()
        if not session.ModelCheckList().IsEmpty(True):
            raise ValueError("STEP contains OCCT model errors")
        self.exchange_coverage = validate_exchange_declarations(reader.StepModel())
        # Keep invalid closed shells visible to the integrity check. OCCT can
        # otherwise reverse an exterior or turn a misplaced void into a body.
        parameters = reader.GetShapeFixParameters()
        parameters.Bind(TCollection_AsciiString("FixShape.FixShellOrientationMode"), TCollection_AsciiString("0"))
        reader.SetShapeFixParameters(parameters)
        reader.SetSystemLengthUnit(1.0)  # millimetres, including files authored in other units
        roots = reader.NbRootsForTransfer()
        if roots == 0 or reader.TransferRoots() != roots or reader.NbShapes() == 0:
            raise ValueError("OCCT did not transfer all STEP roots")
        if not session.TransferReader().LastCheckList().IsEmpty(True):
            raise ValueError("STEP contains OCCT transfer errors")

        self.shape = reader.OneShape()
        self.solids = []
        self.non_solid_leaves = 0
        remaining = [self.shape]
        while remaining:
            shape = remaining.pop()
            kind = shape.ShapeType()
            if kind == TopAbs_SOLID:
                self.solids.append(Solid(downcast(shape)))
            elif kind in (TopAbs_COMPOUND, TopAbs_COMPSOLID):
                children = TopoDS_Iterator(shape)
                while children.More():
                    remaining.append(children.Value())
                    children.Next()
            else:
                self.non_solid_leaves += 1

    @cached_property
    def volumes(self) -> list[float]:
        return [solid.volume for solid in self.solids]

    @cached_property
    def validity(self) -> dict:
        invalid = sum(not solid.is_valid for solid in self.solids)
        actual = {
            "solid_count": len(self.solids), "invalid_solid_count": invalid,
            "non_solid_leaf_count": self.non_solid_leaves,
        }
        if not self.solids or invalid:
            return {"status": "FAIL", "actual": actual, "reason": "missing_or_invalid_solid"}
        if self.non_solid_leaves:
            return {"status": "UNSUPPORTED", "actual": actual, "reason": "mixed_solid_and_non_solid_topology"}
        if any(not math.isfinite(volume) for volume in self.volumes):
            return {"status": "UNKNOWN", "actual": actual, "reason": "nonfinite_solid_volume"}
        nonpositive = sum(volume <= 0 for volume in self.volumes)
        if nonpositive:
            return {
                "status": "FAIL", "actual": {**actual, "nonpositive_volume_solid_count": nonpositive},
                "reason": "nonpositive_signed_solid_volume",
            }
        return {"status": "PASS", "actual": actual}

    @cached_property
    def bores(self):
        from step_acceptance.holes import inspect_bores

        return inspect_bores(self.solids[0])

    @cached_property
    def drilled_bores(self):
        from step_acceptance.holes import inspect_bores
        return inspect_bores(self.solids[0], prove_drill_tips=True)

    @cached_property
    def counterbores(self):
        from step_acceptance.counterbores import inspect_counterbores

        return inspect_counterbores(self.solids[0])



def bounds_mm(shape) -> dict:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    bounds = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, bounds, False, False)
    if bounds.IsVoid() or bounds.IsOpen():
        raise ValueError("STEP has no finite bounding box")
    return {
        "min_mm": (bounds.GetXMin(), bounds.GetYMin(), bounds.GetZMin()),
        "max_mm": (bounds.GetXMax(), bounds.GetYMax(), bounds.GetZMax()),
    }


def _center_of_volume(check: dict, model: StepGeometry) -> dict:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    expected, tolerance = check["expected_mm"], check["tolerance_mm"]
    evidence = {
        "method": "OCCT B-rep volume centroid at uniform density",
        "expected_mm": expected, "tolerance_mm": tolerance,
    }
    if len(model.solids) != 1:
        return {**evidence, "status": "UNSUPPORTED", "reason": "centroid_requires_one_solid"}
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(model.solids[0].wrapped, props)
    volume = props.Mass()
    actual = props.CentreOfMass().Coord()
    if not math.isfinite(volume) or volume <= 0 or not all(map(math.isfinite, actual)):
        return {**evidence, "status": "UNKNOWN", "reason": "invalid_volume_properties"}
    deviation = sub(actual, expected)
    return {
        **evidence, "status": "PASS" if max(map(abs, deviation)) <= tolerance else "FAIL",
        "actual_mm": actual, "deviation_mm": deviation, "volume_mm3": volume,
    }


def _hole_center_distance(check: dict, measured: dict[str, dict]) -> dict:
    sources = [measured[check[key]] for key in ("first_id", "second_id")]
    expected = check["expected_mm"]
    tolerance = check["tolerance_mm"]
    evidence = {
        "method": "measured bore axis intersections with a common datum plane",
        "expected_mm": expected, "tolerance_mm": tolerance,
        "sources": {row["id"]: row["status"] for row in sources},
    }
    if any(row["status"] != "PASS" for row in sources):
        return {**evidence, "status": "NOT_TESTED", "reason": "hole_prerequisite_did_not_pass"}
    points = [row["actual"]["position_mm"] for row in sources]
    normal = sources[0]["expected"]["axis"]
    between = sub(points[0], points[1])
    distance = norm(sub(between, scale(normal, dot(between, normal))))
    delta = distance - expected
    return {
        **evidence, "status": "PASS" if abs(delta) <= tolerance else "FAIL",
        "actual_mm": distance, "deviation_mm": delta, "measured_centers_mm": points,
    }


def _evaluate(check: dict, model: StepGeometry, integrity: dict, measured: dict[str, dict]) -> dict:
    kind = check["type"]
    if kind not in CHECK_FIELDS:
        return {"status": "UNSUPPORTED", "reason": "check_type_not_implemented"}
    if kind == "solid_count":
        actual = len(model.solids)
        expected = check["expected"]
        return {
            "status": "PASS" if actual == expected else "FAIL",
            "method": "OCCT solid instances", "expected": expected, "actual": actual,
            "deviation": actual - expected,
        }
    if kind == "solid_validity":
        return {**integrity, "expected": "one or more valid positive-volume solids and no loose topology"}
    if integrity["status"] != "PASS":
        return {"status": "NOT_TESTED", "reason": "artifact_integrity_check_did_not_pass"}
    if kind == "shell_edge_endpoints":
        coverage = model.exchange_coverage
        result = {"method": "declared shell edge endpoints against native curves and STEP uncertainty",
                  "actual": coverage["endpoint_checks"]}
        if not coverage["closed_shells"] or coverage["shells_without_edges"]:
            return {**result, "status": "UNKNOWN", "reason": "missing_shell_edge_evidence"}
        if coverage["shells_without_distance_limit"]:
            return {**result, "status": "UNKNOWN", "reason": "missing_shell_distance_limit"}
        if coverage["shells_with_unhandled_loops"] or coverage["endpoint_checks"]["not_tested"]:
            return {**result, "status": "UNSUPPORTED", "reason": "unmeasured_shell_edges_or_loops"}
        return {**result, "status": "PASS"}
    if kind == "hole_center_distance":
        return _hole_center_distance(check, measured)
    if kind == "bounding_box":
        actual = bounds_mm(model.shape)
        expected = {key: check[key] for key in ("min_mm", "max_mm")}
        deviation = {key: sub(actual[key], expected[key]) for key in expected}
        tolerance = check["tolerance_mm"]
        error = max(abs(value) for vector in deviation.values() for value in vector)
        return {
            "status": "PASS" if error <= tolerance else "FAIL", "method": "OCCT optimal B-rep bounds",
            "actual": actual, "expected": expected, "deviation": deviation, "tolerance_mm": tolerance,
        }
    if kind == "volume":
        actual = math.fsum(model.volumes)
        expected = check["expected_mm3"]
        tolerance = check["tolerance_mm3"]
        return {
            "status": "PASS" if abs(actual - expected) <= tolerance else "FAIL",
            "method": "OCCT B-rep volume summed over solid instances",
            "actual_mm3": actual, "expected_mm3": expected,
            "deviation_mm3": actual - expected, "tolerance_mm3": tolerance,
        }
    if kind == "planar_contact":
        from step_acceptance.contact import measure_contact

        return measure_contact(check, model.solids)
    if kind == "solid_clearance":
        from step_acceptance.assembly import measure_clearance

        return measure_clearance(check, model.solids)
    if kind == "center_of_volume":
        return _center_of_volume(check, model)
    if len(model.solids) != 1:
        return {"status": "UNSUPPORTED", "reason": "bore_selection_requires_one_solid"}
    if kind == "counterbored_hole":
        from step_acceptance.counterbores import measure_counterbore

        return measure_counterbore(check, model.counterbores)

    from step_acceptance.holes import measure_hole

    result = measure_hole(check, model.drilled_bores if "tip_angle_deg" in check else model.bores)
    if "approach" in check:
        from step_acceptance.holes import measure_approach

        if result["status"] != "PASS":
            result["approach"] = {"status": "NOT_TESTED", "reason": "bore_check_did_not_pass"}
        else:
            approach = measure_approach(model.solids[0], result["actual"], check["approach"])
            result["approach"] = approach
            result["status"] = approach["status"]
            if approach["status"] == "FAIL":
                result["failed_dimensions"].append("approach")
            if "reason" in approach:
                result["reason"] = approach["reason"]
    return result


STATUS_ORDER = ("PASS", "NOT_TESTED", "UNSUPPORTED", "UNKNOWN", "FAIL", "EXECUTION_ERROR")


def _error(reason: str, error: Exception) -> dict:
    return {"status": "EXECUTION_ERROR", "reason": reason, "detail": str(error)}


def verify(contract: Path, artifact: Path) -> dict:
    """Return evidence for the exact contract and artifact bytes evaluated."""
    contract_info = {"path": str(contract)}
    artifact_info = {"path": str(artifact), "status": "NOT_TESTED"}
    rows = []
    report = {
        "report_version": 1, "scope": "declared STEP geometry checks",
        "contract": contract_info, "artifact": artifact_info, "checks": rows,
    }
    try:
        source = contract.read_bytes()
        contract_info["sha256"] = hashlib.sha256(source).hexdigest()
        checks = parse_contract(source)
        contract_info["status"] = "PASS"
    except (OSError, ValueError) as exc:
        contract_info.update(_error("invalid_or_unreadable_contract", exc))
        return {**report, "status": "EXECUTION_ERROR"}

    model = None
    integrity = {"status": "NOT_TESTED"}
    try:
        content = artifact.read_bytes()
        artifact_info["sha256"] = hashlib.sha256(content).hexdigest()
        artifact_info["engine"] = {
            "build123d": version("build123d"), "cadquery-ocp-novtk": version("cadquery-ocp-novtk"),
        }
        model = StepGeometry(content)
        artifact_info["status"] = "PASS"
        artifact_info["exchange_coverage"] = model.exchange_coverage
        artifact_info["units"] = "mm"
        artifact_info["frame"] = "step_world"
        try:
            integrity = model.validity
        except Exception as exc:
            integrity = _error("solid_integrity_measurement_failed", exc)
        artifact_info["integrity"] = {
            **integrity, "method": "OCCT BRepCheck, solid-only topology and positive signed volume",
        }
    except Exception as exc:
        artifact_info.update(_error("step_import_failed", exc))
    measured = {}
    # Spatial relationships consume measured hole rows. Report order stays in YAML order.
    for check in sorted(checks, key=lambda item: item["type"] == "hole_center_distance"):
        row = {key: check[key] for key in ("id", "type", "required")}
        if model is None:
            row.update(status="NOT_TESTED", reason="step_import_failed")
        else:
            try:
                evidence = _evaluate(check, model, artifact_info["integrity"], measured)
                json.dumps(evidence, allow_nan=False)
                row.update(evidence)
            except Exception as exc:
                row.update(_error("measurement_failed", exc))
        measured[row["id"]] = row
    rows.extend(measured[check["id"]] for check in checks)
    statuses = [artifact_info["status"], integrity["status"]]
    statuses.extend(row["status"] for row in rows if row["required"])
    return {
        **report,
        "status": max(statuses, key=STATUS_ORDER.index),
        "feedback": {
            "passed": [row["id"] for row in rows if row["status"] == "PASS"],
            "attention": [row["id"] for row in rows if row["status"] != "PASS"],
        },
    }
