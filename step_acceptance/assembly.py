"""Measure minimum clearance between uniquely selected STEP solids."""

from __future__ import annotations

import math

from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.TopAbs import TopAbs_IN, TopAbs_ON, TopAbs_OUT, TopAbs_UNKNOWN
from OCP.gp import gp_Pnt

from step_acceptance.regression import PartitionUncertain, partition_solids
from step_acceptance.verify import bounds_mm


RESOLUTION_MM = 1e-7


def _material_owner(solids, point: tuple, expected_bounds: dict | None) -> tuple:
    position = gp_Pnt(*point)
    inside = []
    boundary = unresolved = near_bounds_limit = 0
    nearest = None
    nearest_error = math.inf
    for solid in solids:
        state = BRepClass3d_SolidClassifier(solid.wrapped, position, RESOLUTION_MM).State()
        if state == TopAbs_OUT:
            continue
        if expected_bounds is not None:
            measured = bounds_mm(solid.wrapped)
            deviations = [
                abs(actual - target)
                for key in ("min_mm", "max_mm")
                for actual, target in zip(measured[key], expected_bounds[key])
            ]
            if not all(map(math.isfinite, deviations)):
                unresolved += 1
                continue
            error = max(deviations)
            if error < nearest_error:
                nearest, nearest_error = measured, error
            limit = expected_bounds["tolerance_mm"]
            if abs(error - limit) <= RESOLUTION_MM:
                near_bounds_limit += 1
                continue
            if error > limit:
                continue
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
    if expected_bounds is not None:
        evidence.update(expected_bounds=expected_bounds, bounds_near_tolerance_hits=near_bounds_limit)
        if nearest is not None:
            evidence.update(nearest_bounds=nearest, bounds_max_deviation_mm=nearest_error)
    if near_bounds_limit:
        return None, {**evidence, "status": "UNKNOWN", "reason": "witness_bounds_at_kernel_resolution_of_tolerance"}
    if boundary or unresolved or len(inside) > 1:
        return None, {**evidence, "status": "UNKNOWN", "reason": "interior_witness_is_ambiguous"}
    if not inside:
        reason = "witness_bounds_did_not_match" if nearest is not None else "interior_witness_missed_solids"
        return None, {**evidence, "status": "FAIL", "reason": reason}
    return inside[0], {**evidence, "status": "PASS"}


def select_pair(check: dict, solids: list) -> tuple:
    first, first_evidence = _material_owner(solids, check["first_inside_mm"], check.get("first_bounds"))
    second, second_evidence = _material_owner(solids, check["second_inside_mm"], check.get("second_bounds"))
    evidence = {"selectors": {"first": first_evidence, "second": second_evidence}}
    if first is None or second is None:
        statuses = (first_evidence["status"], second_evidence["status"])
        return None, None, {**evidence, "status": "FAIL" if "FAIL" in statuses else "UNKNOWN",
                "reason": "solid_selection_did_not_resolve"}
    if first.wrapped.IsSame(second.wrapped):
        return None, None, {**evidence, "status": "FAIL", "reason": "witnesses_select_the_same_solid"}

    return first, second, evidence


def measure_clearance(check: dict, solids: list) -> dict:
    first, second, selectors = select_pair(check, solids)
    expected = check["minimum_mm"]
    maximum = check.get("maximum_mm")
    evidence = {
        "method": "OCCT solid classification, B-rep minimum distance and occupied-volume partition",
        "minimum_mm": expected, "resolution_mm": RESOLUTION_MM,
        **selectors,
    }
    if maximum is not None:
        evidence["maximum_mm"] = maximum
    if first is None:
        return evidence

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
    if maximum is not None:
        evidence["deviation_from_maximum_mm"] = actual - maximum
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
    if actual < expected:
        return {**evidence, "status": "FAIL"}
    if maximum is not None:
        if abs(actual - maximum) <= RESOLUTION_MM:
            return {**evidence, "status": "UNKNOWN", "reason": "clearance_at_kernel_resolution_of_maximum"}
        if actual > maximum:
            return {**evidence, "status": "FAIL", "reason": "clearance_above_maximum"}
    return {**evidence, "status": "PASS"}
