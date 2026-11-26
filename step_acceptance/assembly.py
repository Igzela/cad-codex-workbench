"""Measure minimum clearance between uniquely selected STEP solids."""

from __future__ import annotations

import math

from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.TopAbs import TopAbs_IN, TopAbs_ON, TopAbs_UNKNOWN
from OCP.gp import gp_Pnt

from step_acceptance.regression import PartitionUncertain, partition_solids


RESOLUTION_MM = 1e-7


def _material_owner(solids, point: tuple) -> tuple:
    position = gp_Pnt(*point)
    inside = []
    boundary = unresolved = 0
    for solid in solids:
        state = BRepClass3d_SolidClassifier(solid.wrapped, position, RESOLUTION_MM).State()
        if state == TopAbs_IN:
            inside.append(solid)
        elif state == TopAbs_ON:
            boundary += 1
        elif state == TopAbs_UNKNOWN:
            unresolved += 1
    evidence = {
        "point_mm": point, "interior_hits": len(inside),
        "boundary_hits": boundary, "unresolved_classifications": unresolved,
    }
    if boundary or unresolved or len(inside) > 1:
        return None, {**evidence, "status": "UNKNOWN", "reason": "interior_witness_is_ambiguous"}
    if not inside:
        return None, {**evidence, "status": "FAIL", "reason": "interior_witness_missed_solids"}
    return inside[0], {**evidence, "status": "PASS"}


def measure_clearance(check: dict, solids: list) -> dict:
    first, first_evidence = _material_owner(solids, check["first_inside_mm"])
    second, second_evidence = _material_owner(solids, check["second_inside_mm"])
    expected = check["minimum_mm"]
    evidence = {
        "method": "OCCT solid classification, B-rep minimum distance and occupied-volume partition",
        "minimum_mm": expected, "resolution_mm": RESOLUTION_MM,
        "selectors": {"first": first_evidence, "second": second_evidence},
    }
    if first is None or second is None:
        statuses = (first_evidence["status"], second_evidence["status"])
        return {**evidence, "status": "FAIL" if "FAIL" in statuses else "UNKNOWN",
                "reason": "solid_selection_did_not_resolve"}
    if first.wrapped.IsSame(second.wrapped):
        return {**evidence, "status": "FAIL", "reason": "witnesses_select_the_same_solid"}

    measure = BRepExtrema_DistShapeShape(first.wrapped, second.wrapped, RESOLUTION_MM)
    if not measure.IsDone() or measure.NbSolution() < 1:
        return {**evidence, "status": "UNKNOWN", "reason": "no_minimum_distance_solution"}
    distance = measure.Value()
    if not math.isfinite(distance) or distance < 0:
        return {**evidence, "status": "UNKNOWN", "reason": "invalid_minimum_distance"}
    try:
        partition = partition_solids(first, second)
    except PartitionUncertain as exc:
        return {**evidence, "status": "UNKNOWN", "reason": exc.reason, "detail": exc.detail}

    overlap = partition["shared_mm3"]
    actual = 0.0 if overlap > 0 or measure.InnerSolution() else distance
    evidence.update(actual_mm=actual, deviation_mm=actual - expected, overlap_mm3=overlap)
    if overlap > 0:
        evidence["interference_bounds_mm"] = partition["shared_bounds_mm"]
    if actual == 0.0:
        reason = "solid_interference" if overlap > 0 else "no_positive_clearance"
        return {**evidence, "status": "FAIL", "reason": reason}
    evidence["closest_points_mm"] = (
        measure.PointOnShape1(1).Coord(), measure.PointOnShape2(1).Coord(),
    )
    if abs(actual - expected) <= RESOLUTION_MM:
        return {**evidence, "status": "UNKNOWN", "reason": "clearance_at_kernel_resolution_of_minimum"}
    return {**evidence, "status": "PASS" if actual > expected else "FAIL"}
