"""Conservative detection of simple cylindrical bores in one imported solid."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math

from build123d import GeomType
from OCP.BRep import BRep_Tool
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt

from validators.common.geometry import Vec3, add, cross, dot, norm, scale, sub, unit


# Geometry recognition epsilon, independent of the user's acceptance tolerances.
EPS_MM = 1e-6


@dataclass
class Bore:
    position: Vec3
    axis: Vec3
    diameter: float
    span: tuple[float, float]
    kind: str | None
    end_roles: tuple[str, ...] = ()

    def at_datum(self, datum: Vec3, normal: Vec3) -> dict | None:
        alignment = dot(self.axis, normal)
        if abs(alignment) < 1e-8:
            return None
        distance = dot(sub(datum, self.position), normal) / alignment
        if not self.span[0] - EPS_MM <= distance <= self.span[1] + EPS_MM:
            return None
        position = add(self.position, scale(self.axis, distance))
        angle = math.degrees(math.atan2(norm(cross(self.axis, normal)), abs(alignment)))
        result = {
            "position_mm": position,
            "axis": self.axis,
            "diameter_mm": self.diameter,
            "kind": self.kind,
            "position_error_mm": norm(sub(position, datum)),
            "angle_error_deg": angle,
        }
        if self.kind is not None:
            result["length_mm"] = self.span[1] - self.span[0]
            ends = [
                {"role": role, "position_mm": add(self.position, scale(self.axis, station))}
                for station, role in zip(self.span, self.end_roles)
            ]
            result["ends"] = ends if alignment > 0 else ends[::-1]
        return result


def _edge_on_wire(edge, wires) -> bool:
    return any(edge.wrapped.IsSame(other.wrapped) for wire in wires for other in wire.edges())


def _end_role(edge, wall, neighbors_by_edge, axes) -> str | None:
    neighbors = [face for face in neighbors_by_edge[edge] if face != wall]
    if len(neighbors) != 1 or neighbors[0].geom_type != GeomType.PLANE:
        return None
    face = neighbors[0]
    if _edge_on_wire(edge, face.inner_wires()):
        position, axis = axes[wall]
        # A coaxial inward wall connected across the rim's planar face is
        # a diameter step, not a simple mouth.
        for border in face.edges():
            for other in neighbors_by_edge[border]:
                if other == wall or other not in axes:
                    continue
                other_position, other_axis = axes[other]
                parallel = norm(cross(axis, other_axis)) <= 1e-8
                coaxial = norm(cross(sub(other_position, position), axis)) <= EPS_MM
                if parallel and coaxial:
                    return None
        return "rim"
    if len(face.edges()) == 1 and _edge_on_wire(edge, [face.outer_wire()]):
        return "cap"
    return None


def _bore_ends(solid, neighbors_by_edge, axes, wall, radius: float) -> tuple | None:
    position, axis = axes[wall]
    rims = [edge for edge in wall.edges() if not BRep_Tool.IsClosed_s(edge.wrapped, wall.wrapped)]
    if len(rims) != 2:
        return None
    for rim in rims:
        if (
            rim.geom_type != GeomType.CIRCLE
            or not rim.is_closed
            or abs(rim.length - math.tau * radius) > EPS_MM
            or norm(cross(sub(tuple(rim.arc_center), position), axis)) > EPS_MM
        ):
            return None

    rims.sort(key=lambda rim: dot(sub(tuple(rim.arc_center), position), axis))
    stations = tuple(dot(sub(tuple(rim.arc_center), position), axis) for rim in rims)
    length = stations[1] - stations[0]
    if length <= EPS_MM or abs(wall.area / (math.tau * radius) - length) > EPS_MM:
        return None

    ends = tuple(_end_role(rim, wall, neighbors_by_edge, axes) for rim in rims)
    if None in ends or "rim" not in ends:
        return None

    # Intersect the entire axis with the same solid. A through axis is clear.
    # A simple blind axis meets one planar bottom and exits in the other direction.
    intersector = IntCurvesFace_ShapeIntersector()
    intersector.Load(solid.wrapped, EPS_MM)
    intersector.Perform(gp_Lin(gp_Pnt(*position), gp_Dir(*axis)), -math.inf, math.inf)
    if not intersector.IsDone():
        return None
    hits = [intersector.WParameter(index) for index in range(1, intersector.NbPnt() + 1)]
    if ends.count("rim") == 2 and not hits:
        return "through", stations, ("opening", "opening")
    if ends.count("cap") == 1 and hits:
        bottom = ends.index("cap")
        first_hit = min(hits) if bottom == 1 else max(hits)
        if abs(first_hit - stations[bottom]) <= EPS_MM:
            return "blind", stations, tuple("bottom" if role == "cap" else "opening" for role in ends)
    return None


def inspect_bores(solid) -> tuple[list[Bore], bool]:
    faces = list(solid.faces())
    neighbors_by_edge = defaultdict(list)
    for face in faces:
        for edge in face.edges():
            neighbors_by_edge[edge].append(face)

    axes = {}
    has_other_surfaces = False
    for face in faces:
        if face.geom_type != GeomType.CYLINDER:
            has_other_surfaces |= face.geom_type != GeomType.PLANE
            continue
        line = face.axis_of_rotation
        position, axis = tuple(line.position), tuple(line.direction)
        sample = tuple(face.position_at(0.5, 0.5))
        offset = sub(sample, position)
        radial = sub(offset, scale(axis, dot(offset, axis)))
        if dot(tuple(face.normal_at(sample)), radial) < 0:
            axes[face] = position, axis

    bores = []
    for face, (position, axis) in axes.items():
        radius = float(face.radius)
        resolved = _bore_ends(solid, neighbors_by_edge, axes, face, radius)
        if resolved is not None:
            kind, stations, roles = resolved
            bores.append(Bore(position, axis, 2.0 * radius, stations, kind, roles))
            continue
        # A simple bore has circular rims. For unsupported trimming, project the
        # whole face AABB so the selector can still report an unresolved feature.
        bounds = face.bounding_box()
        projected = [
            dot(sub((x, y, z), position), axis)
            for x in (bounds.min.X, bounds.max.X)
            for y in (bounds.min.Y, bounds.max.Y)
            for z in (bounds.min.Z, bounds.max.Z)
        ]
        bores.append(Bore(position, axis, 2.0 * radius, (min(projected), max(projected)), None))
    return bores, has_other_surfaces


def measure_hole(check: dict, inventory: tuple[list[Bore], bool]) -> dict:
    bores, has_other_surfaces = inventory
    datum = check["position_mm"]
    axis = unit(check["axis"])
    expected = {"kind": check["kind"], "position_mm": datum, "axis": axis, "diameter_mm": check["diameter_mm"]}
    tolerances = {key: check[key] for key in (
        "position_tolerance_mm", "angle_tolerance_deg", "diameter_tolerance_mm", "search_radius_mm",
    )}
    if "length_mm" in check:
        expected["length_mm"] = check["length_mm"]
        tolerances["length_tolerance_mm"] = check["length_tolerance_mm"]
    result = {
        "method": "analytic inward cylinder, circular rim topology and B-rep axis intersection",
        "expected": expected, "tolerances": tolerances,
    }
    candidates = [item for bore in bores if (item := bore.at_datum(datum, axis)) is not None]
    candidates.sort(key=lambda item: (item["position_error_mm"], item["position_mm"], item["diameter_mm"]))
    nearby = [item for item in candidates if item["position_error_mm"] <= check["search_radius_mm"]]
    if not nearby:
        status = "UNKNOWN" if has_other_surfaces else "FAIL"
        reason = "non_analytic_or_missing_bore" if has_other_surfaces else "bore_missing_from_search_region"
        return {**result, "status": status, "reason": reason, "nearest_outside_search": candidates[:1]}
    if len(nearby) > 1:
        return {**result, "status": "UNKNOWN", "reason": "ambiguous_bore",
                "candidate_count": len(nearby), "candidates": nearby[:4]}
    actual = nearby[0]
    if actual["kind"] is None:
        return {**result, "status": "UNKNOWN", "reason": "unresolved_bore_topology", "candidate": actual}
    diameter_error = actual["diameter_mm"] - check["diameter_mm"]
    deviations = {
        "diameter_mm": diameter_error,
        "position_mm": sub(actual["position_mm"], datum),
        "position_error_mm": actual["position_error_mm"],
        "angle_deg": actual["angle_error_deg"],
    }
    failed = []
    if actual["kind"] != expected["kind"]:
        failed.append("kind")
    if abs(diameter_error) > check["diameter_tolerance_mm"]:
        failed.append("diameter")
    if actual["position_error_mm"] > check["position_tolerance_mm"]:
        failed.append("position")
    if actual["angle_error_deg"] > check["angle_tolerance_deg"]:
        failed.append("axis")
    if "length_mm" in expected:
        length_error = actual["length_mm"] - expected["length_mm"]
        deviations["length_mm"] = length_error
        if abs(length_error) > check["length_tolerance_mm"]:
            failed.append("length")
    return {**result, "status": "FAIL" if failed else "PASS", "actual": actual,
            "deviations": deviations, "failed_dimensions": failed}
