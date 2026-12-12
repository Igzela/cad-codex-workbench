"""Nominal contact between two opposed, axis-aligned support planes."""

import math

from build123d import Compound, GeomType
from OCP.BOPAlgo import BOPAlgo_CellsBuilder
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
from OCP.gp import gp_Pnt

from step_acceptance.assembly import RESOLUTION_MM, select_pair
from step_acceptance.regression import PartitionUncertain, _check_partition, _shape_list, partition_solids
from step_acceptance.verify import bounds_mm


def _support(solid, axis, sign, mode):
    limit = bounds_mm(solid.wrapped)["max_mm" if sign > 0 else "min_mm"][axis]
    candidates = []
    for face in solid.faces():
        if face.geom_type != GeomType.PLANE:
            continue
        normal = tuple(face.normal_at())
        if any(value != (sign if i == axis else 0) for i, value in enumerate(normal)):
            continue
        location = BRepAdaptor_Surface(face.wrapped).Plane().Location().Coord()[axis]
        if abs(location - limit) <= RESOLUTION_MM:
            candidates.append((face, location))
    if not candidates or (mode == "single" and len(candidates) != 1):
        raise PartitionUncertain("no_unique_axis_aligned_support_face", {"sign": sign, "hits": len(candidates)})
    # A face partition can silently flatten a second, slightly lifted foot.
    # Only combine patches on the exact same imported analytic plane.
    levels = sorted({location for _, location in candidates})
    if len(levels) != 1:
        raise PartitionUncertain("unresolved_support_levels", {"sign": sign, "levels_mm": levels})
    faces = [face for face, _ in candidates]
    return (faces[0] if len(faces) == 1 else Compound(faces)), levels[0]


def _common_area(first, second):
    op = BOPAlgo_CellsBuilder()
    op.SetNonDestructive(True)
    op.AddArgument(first.wrapped)
    op.AddArgument(second.wrapped)
    op.Perform()
    _check_partition(op)
    op.AddToResult(_shape_list((first.wrapped, second.wrapped)), _shape_list(()))
    _check_partition(op)
    if op.Shape().IsNull():
        raise PartitionUncertain("null_contact_partition")
    common = Compound(op.Shape())
    if not common.is_valid:
        raise PartitionUncertain("invalid_contact_partition")
    area = common.area
    if not math.isfinite(area) or area < 0 or area > min(first.area, second.area) + 1e-9:
        raise PartitionUncertain("inconsistent_contact_area")
    return area


def _point_status(point, support):
    states = [BRepClass_FaceClassifier(face.wrapped, point, RESOLUTION_MM).State()
              for face in support.faces()]
    if all(state == TopAbs_OUT for state in states):
        return "OUT"
    if states.count(TopAbs_IN) == 1 and states.count(TopAbs_OUT) == len(states) - 1:
        return "IN"
    return "UNKNOWN"


def _contact_point(coords, axis, level, lower, upper):
    # The 3D face classifier projects onto its surface. Check the plane separately.
    offset = coords[axis] - level
    if offset:
        return {"point_mm": coords, "plane_offset_mm": offset,
                "status": "UNKNOWN" if abs(offset) <= RESOLUTION_MM else "FAIL"}
    point = gp_Pnt(*coords)
    states = [_point_status(point, support) for support in (lower, upper)]
    status = "FAIL" if "OUT" in states else "UNKNOWN" if "UNKNOWN" in states else "PASS"
    return {"point_mm": coords, "support_states": states, "status": status}


def measure_contact(check, solids):
    first, second, selectors = select_pair(check, solids)
    axis = "xyz".index(check["axis"])
    required = check["minimum_area_mm2"]
    mode = check.get("support_mode", "single")
    evidence = {**selectors, "method": "opposed support planes and OCCT face and solid partitions",
                "axis": check["axis"], "minimum_area_mm2": required, "support_mode": mode}
    if first is None:
        return evidence
    try:
        lower, high = _support(first, axis, 1, mode)
        upper, low = _support(second, axis, -1, mode)
        evidence["support_face_counts"] = [len(lower.faces()), len(upper.faces())]
        gap = low - high
        evidence.update(support_planes_mm=[high, low], signed_plane_gap_mm=gap)
        # Native common faces and distance can both collapse a tiny gap.
        if not math.isfinite(gap) or 0 < abs(gap) <= RESOLUTION_MM:
            raise PartitionUncertain("unresolved_plane_separation")
        if gap > 0:
            return {**evidence, "status": "FAIL", "reason": "separated_support_planes"}
        partition = partition_solids(first, second)
        evidence["overlap_mm3"] = partition["shared_mm3"]
        if partition["shared_mm3"] > 0:
            return {**evidence, "status": "FAIL", "reason": "solid_interference",
                    "interference_bounds_mm": partition["shared_bounds_mm"]}
        if gap < 0:
            return {**evidence, "status": "FAIL", "reason": "support_planes_out_of_order"}
        area = _common_area(lower, upper)
        guard = RESOLUTION_MM * math.fsum(edge.length for face in (lower, upper) for edge in face.edges())
        evidence.update(actual_area_mm2=area, deviation_mm2=area - required, area_guard_mm2=guard)
        if "contact_points_mm" in check:
            points = [_contact_point(p, axis, high, lower, upper) for p in check["contact_points_mm"]]
            evidence["contact_points"] = points
            if any(p["status"] == "FAIL" for p in points):
                return {**evidence, "status": "FAIL", "reason": "missing_contact_at_required_point"}
            if any(p["status"] == "UNKNOWN" for p in points) and area >= required - guard:
                raise PartitionUncertain("unresolved_contact_point")
        if not math.isfinite(guard) or abs(area - required) <= guard:
            raise PartitionUncertain("contact_area_near_limit")
        if area < required:
            return {**evidence, "status": "FAIL", "reason": "insufficient_contact_area"}
        return {**evidence, "status": "PASS"}
    except PartitionUncertain as exc:
        return {**evidence, "status": "UNKNOWN", "reason": exc.reason, "detail": exc.detail}
