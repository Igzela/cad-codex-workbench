"""Conservative detection of simple cylindrical bores in one imported solid."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math

from build123d import GeomType
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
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
    wall_face_count: int = 1
    drill_tip: dict | None = None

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
            "wall_face_count": self.wall_face_count,
        }
        if self.kind is not None:
            result["length_mm"] = self.span[1] - self.span[0]
            ends = [
                {"role": role, "position_mm": add(self.position, scale(self.axis, station))}
                for station, role in zip(self.span, self.end_roles)
            ]
            result["ends"] = ends if alignment > 0 else ends[::-1]
        if self.drill_tip is not None:
            result["drill_tip"] = self.drill_tip
        return result


def _edge_on_wire(edge, wires) -> bool:
    return any(edge.wrapped.IsSame(other.wrapped) for wire in wires for other in wire.edges())


def _has_coaxial_wall(face, wall_faces, neighbors_by_edge, axes, position, axis) -> bool:
    for border in face.edges():
        for other in neighbors_by_edge[border]:
            if other in wall_faces or other not in axes:
                continue
            other_position, other_axis = axes[other]
            if norm(cross(axis, other_axis)) <= 1e-8 and norm(cross(sub(other_position, position), axis)) <= EPS_MM:
                return True
    return False


def _end_role(edge, wall, neighbors_by_edge, axes) -> str | None:
    neighbors = [face for face in neighbors_by_edge[edge] if face != wall]
    if len(neighbors) != 1 or neighbors[0].geom_type != GeomType.PLANE:
        return None
    face = neighbors[0]
    if _edge_on_wire(edge, face.inner_wires()):
        position, axis = axes[wall]
        if _has_coaxial_wall(face, {wall}, neighbors_by_edge, axes, position, axis):
            return None
        return "rim"
    if len(face.edges()) == 1 and _edge_on_wire(edge, [face.outer_wire()]):
        return "cap"
    return None


def _axis_hits(solid, position: Vec3, axis: Vec3) -> list[float] | None:
    intersector = IntCurvesFace_ShapeIntersector()
    intersector.Load(solid.wrapped, EPS_MM)
    intersector.Perform(gp_Lin(gp_Pnt(*position), gp_Dir(*axis)), -math.inf, math.inf)
    if not intersector.IsDone():
        return None
    return [intersector.WParameter(index) for index in range(1, intersector.NbPnt() + 1)]


def circular_wall_rims(wall, position: Vec3, axis: Vec3, radius: float) -> tuple | None:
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
    return rims, stations


def _bore_ends(solid, neighbors_by_edge, axes, wall, radius: float) -> tuple | None:
    position, axis = axes[wall]
    measured = circular_wall_rims(wall, position, axis, radius)
    if measured is None:
        return None
    rims, stations = measured
    ends = tuple(_end_role(rim, wall, neighbors_by_edge, axes) for rim in rims)
    if None in ends or "rim" not in ends:
        return None
    return _axial_bore(solid, position, axis, stations, ends)


def _axial_bore(solid, position: Vec3, axis: Vec3, stations: tuple, ends: tuple) -> tuple | None:
    # Intersect the entire axis with the same solid. A through axis is clear.
    # A simple blind axis meets one planar bottom and exits in the other direction.
    hits = _axis_hits(solid, position, axis)
    if ends.count("rim") == 2 and hits == []:
        return "through", stations, ("opening", "opening")
    if ends.count("cap") == 1 and hits:
        bottom = ends.index("cap")
        first_hit = min(hits) if bottom == 1 else max(hits)
        if abs(first_hit - stations[bottom]) <= EPS_MM:
            return "blind", stations, tuple("bottom" if role == "cap" else "opening" for role in ends)
    return None


def _wall_groups(neighbors_by_edge, axes):
    """Group connected faces with identical analytic cylinder measurements."""
    remaining = set(axes)
    for first, (position, axis) in axes.items():
        if first not in remaining:
            continue
        remaining.remove(first)
        walls = [first]
        radius = first.radius
        for wall in walls:
            for edge in wall.edges():
                for neighbor in neighbors_by_edge[edge]:
                    if neighbor not in remaining or neighbor.radius != radius:
                        continue
                    other_position, other_axis = axes[neighbor]
                    if cross(axis, other_axis) == (0, 0, 0) and cross(sub(other_position, position), axis) == (0, 0, 0):
                        remaining.remove(neighbor)
                        walls.append(neighbor)
        yield walls


def _complete_rim(edges, axis: Vec3, radius: float) -> bool:
    """Require analytic arcs to cover the circle once, with no gap or overlap."""
    if not edges or abs(math.fsum(edge.length for edge in edges) - math.tau * radius) > EPS_MM:
        return False
    center = tuple(edges[0].arc_center)
    x_axis = unit(sub(tuple(edges[0].position_at(0)), center))
    y_axis = cross(axis, x_axis)
    intervals = []
    for edge in edges:
        start = sub(tuple(edge.position_at(0)), center)
        middle = sub(tuple(edge.position_at(0.5)), center)
        angle = math.atan2(dot(start, y_axis), dot(start, x_axis))
        mid_angle = math.atan2(dot(middle, y_axis), dot(middle, x_axis))
        sweep = edge.length / radius
        if (mid_angle - angle) % math.tau > math.pi:
            angle -= sweep
        begin = angle % math.tau
        end = begin + sweep
        intervals.append((begin, min(end, math.tau)))
        if end > math.tau:
            intervals.append((0.0, end - math.tau))
    previous = 0.0
    for start, end in sorted(intervals):
        if abs(start - previous) * radius > EPS_MM:
            return False
        previous = end
    return abs(previous - math.tau) * radius <= EPS_MM


def _drilled_blind(solid, neighbors_by_edge, axes, wall, radius: float) -> tuple | None:
    position, axis = axes[wall]
    borders = defaultdict(list)
    for edge in wall.edges():
        if BRep_Tool.IsClosed_s(edge.wrapped, wall.wrapped):
            continue
        neighbors = [face for face in neighbors_by_edge[edge] if face != wall]
        if len(neighbors) != 1 or edge.geom_type != GeomType.CIRCLE:
            return None
        offset = sub(tuple(edge.arc_center), position)
        normal = BRepAdaptor_Curve(edge.wrapped).Circle().Axis().Direction().Coord()
        if norm(cross(offset, axis)) > EPS_MM or abs(edge.radius - radius) > EPS_MM or (
            norm(cross(normal, axis)) > 1e-8
        ):
            return None
        borders[neighbors[0]].append(edge)
    planes = [face for face in borders if face.geom_type == GeomType.PLANE]
    cones = [face for face in borders if face.geom_type == GeomType.CONE]
    if len(borders) != 2 or len(planes) != 1 or len(cones) != 1:
        return None
    opening, tip = planes[0], cones[0]
    stations = []
    for face in (opening, tip):
        edges = borders[face]
        ring = [dot(sub(tuple(edge.arc_center), position), axis) for edge in edges]
        if max(ring) - min(ring) > EPS_MM or not _complete_rim(edges, axis, radius):
            return None
        stations.append(math.fsum(ring) / len(ring))
    mouth, base = stations
    length = abs(mouth - base)
    if length <= EPS_MM or abs(wall.area / (math.tau * radius) - length) > EPS_MM:
        return None
    direction = 1 if mouth > base else -1
    if dot(tuple(opening.normal_at()), axis) * direction < 1 - 1e-10:
        return None
    if any(not _edge_on_wire(edge, opening.inner_wires()) for edge in borders[opening]):
        return None

    cone = BRepAdaptor_Surface(tip.wrapped).Cone()
    apex = cone.Apex().Coord()
    offset = sub(apex, position)
    station = dot(offset, axis)
    depth = (base - station) * direction
    half_angle = abs(cone.SemiAngle())
    if (
        norm(cross(offset, axis)) > EPS_MM
        or norm(cross(cone.Axis().Direction().Coord(), axis)) > 1e-8
        or depth <= EPS_MM
        or abs(depth * math.tan(half_angle) - radius) > EPS_MM
        or abs(tip.area - math.pi * radius * math.hypot(depth, radius)) > EPS_MM * math.tau * radius
    ):
        return None
    tip_borders = {
        edge for edge in tip.edges() if not BRep_Tool.IsClosed_s(edge.wrapped, tip.wrapped)
        and not BRep_Tool.Degenerated_s(edge.wrapped)
    }
    if tip_borders != set(borders[tip]) or not any(
        norm(sub(tuple(vertex.center()), apex)) <= EPS_MM for vertex in tip.vertices()
    ):
        return None
    hits = _axis_hits(solid, position, axis)
    if not hits or abs(max(direction * t for t in hits) - direction * station) > EPS_MM:
        return None
    roles = ("tip_start", "opening") if direction > 0 else ("opening", "tip_start")
    return tuple(sorted(stations)), roles, {
        "angle_deg": math.degrees(2 * half_angle), "depth_mm": depth, "apex_mm": apex,
    }


def _closed_disk(ring, neighbors_by_edge, radius: float) -> bool:
    boundary = {edge for edge, _ in ring}
    faces = {face for _, face in ring}
    area = math.fsum(face.area for face in faces)
    if abs(area - math.pi * radius**2) > EPS_MM * math.tau * radius:
        return False
    for face in faces:
        for edge in face.edges():
            if edge in boundary:
                continue
            neighbors = neighbors_by_edge[edge]
            if len(neighbors) != 2 or any(neighbor not in faces for neighbor in neighbors):
                return False
    return True


def _split_planar_bore(solid, neighbors_by_edge, axes, walls, radius: float) -> tuple | None:
    position, axis = axes[walls[0]]
    wall_faces = set(walls)
    rings = defaultdict(list)
    for wall in walls:
        for edge in wall.edges():
            neighbors = neighbors_by_edge[edge]
            if BRep_Tool.IsClosed_s(edge.wrapped, wall.wrapped):
                continue
            if len(neighbors) != 2:
                return None
            other = neighbors[1] if neighbors[0] == wall else neighbors[0]
            if other in wall_faces:
                continue
            if edge.geom_type != GeomType.CIRCLE or other.geom_type != GeomType.PLANE:
                return None
            offset = sub(tuple(edge.arc_center), position)
            if norm(cross(offset, axis)) > EPS_MM or abs(edge.radius - radius) > EPS_MM:
                return None
            rings[dot(offset, axis)].append((edge, other))
    if len(rings) != 2:
        return None
    stations = tuple(sorted(rings))
    length = stations[1] - stations[0]
    area = math.fsum(wall.area for wall in walls)
    if length <= EPS_MM or abs(area / (math.tau * radius) - length) > EPS_MM:
        return None
    ends = []
    for station, sign in zip(stations, (-1, 1)):
        ring = rings[station]
        for _, face in ring:
            if _has_coaxial_wall(face, wall_faces, neighbors_by_edge, axes, position, axis):
                return None
        if not _complete_rim([edge for edge, _ in ring], axis, radius):
            return None
        normals = [dot(tuple(face.normal_at()), axis) * sign for _, face in ring]
        if min(normals) >= 1 - 1e-10:
            ends.append("rim")
        elif max(normals) <= -1 + 1e-10 and _closed_disk(ring, neighbors_by_edge, radius):
            ends.append("cap")
        else:
            return None
    return _axial_bore(solid, position, axis, stations, tuple(ends))


def cylindrical_topology(solid) -> tuple:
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
    return neighbors_by_edge, axes, has_other_surfaces


def inspect_bores(solid, *, prove_drill_tips: bool = False) -> tuple[list[Bore], bool]:
    neighbors_by_edge, axes, has_other_surfaces = cylindrical_topology(solid)
    bores = []
    for walls in _wall_groups(neighbors_by_edge, axes):
        first = walls[0]
        position, axis = axes[first]
        radius = float(first.radius)
        if len(walls) == 1:
            resolved = _bore_ends(solid, neighbors_by_edge, axes, first, radius)
        else:
            resolved = _split_planar_bore(solid, neighbors_by_edge, axes, walls, radius)
        if resolved is not None:
            kind, stations, roles = resolved
            bores.append(Bore(position, axis, 2.0 * radius, stations, kind, roles, len(walls)))
            continue
        if prove_drill_tips and len(walls) == 1:
            drilled = _drilled_blind(solid, neighbors_by_edge, axes, first, radius)
            if drilled is not None:
                stations, roles, evidence = drilled
                bores.append(Bore(position, axis, 2.0 * radius, stations, "blind", roles, drill_tip=evidence))
                continue
        # Use a conservative span to select an unresolved candidate.
        bounds = [wall.bounding_box() for wall in walls]
        projected = [
            dot(sub((x, y, z), position), axis)
            for box in bounds
            for x in (box.min.X, box.max.X)
            for y in (box.min.Y, box.max.Y)
            for z in (box.min.Z, box.max.Z)
        ]
        span = (min(projected), max(projected))
        bores.append(Bore(position, axis, 2.0 * radius, span, None, wall_face_count=len(walls)))
    return bores, has_other_surfaces


def measure_hole(check: dict, inventory: tuple[list[Bore], bool]) -> dict:
    bores, has_other_surfaces = inventory
    datum = check["position_mm"]
    axis = unit(check["axis"])
    expected = {"kind": check["kind"], "position_mm": datum, "axis": axis, "diameter_mm": check["diameter_mm"]}
    tolerances = {key: check[key] for key in (
        "position_tolerance_mm", "angle_tolerance_deg", "diameter_tolerance_mm", "search_radius_mm",
    )}
    if "opening_side" in check:
        expected["opening_side"] = check["opening_side"]
    if "length_mm" in check:
        expected["length_mm"] = check["length_mm"]
        tolerances["length_tolerance_mm"] = check["length_tolerance_mm"]
    if "tip_angle_deg" in check:
        expected["tip_angle_deg"] = check["tip_angle_deg"]
        tolerances["tip_angle_tolerance_deg"] = check["tip_angle_tolerance_deg"]
    method = "analytic inward cylinder, circular rim topology and B-rep axis intersection"
    if "tip_angle_deg" in check:
        method += ", with analytic cone and apex evidence"
    result = {
        "method": method,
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
    elif "opening_side" in expected:
        # at_datum orders measured ends along the contract axis, independent
        # of the parameter direction chosen by the STEP author.
        roles = [end["role"] for end in actual["ends"]]
        if roles.count("opening") != 1:
            return {**result, "status": "UNKNOWN", "reason": "unresolved_opening_side", "candidate": actual}
        actual["opening_side"] = "negative" if roles[0] == "opening" else "positive"
        if actual["opening_side"] != expected["opening_side"]:
            failed.append("opening_side")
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
    if "tip_angle_deg" in expected:
        tip = actual.get("drill_tip")
        if tip is None:
            failed.append("drill_tip")
        else:
            angle_error = tip["angle_deg"] - expected["tip_angle_deg"]
            deviations["tip_angle_deg"] = angle_error
            if abs(angle_error) > check["tip_angle_tolerance_deg"]:
                failed.append("tip_angle")
    return {**result, "status": "FAIL" if failed else "PASS", "actual": actual,
            "deviations": deviations, "failed_dimensions": failed}


def measure_approach(solid, bore: dict, requirement: dict) -> dict:
    """Bound a swept sphere along the actual outward blind-bore axis."""
    from build123d import Edge
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    length = requirement["length_mm"]
    minimum = requirement["minimum_radius_mm"]
    evidence = {"method": "OCCT minimum distance from outward axis segment to solid",
                **requirement, "resolution_mm": EPS_MM}
    ends = bore["ends"]
    openings = [end for end in ends if end["role"] == "opening"]
    if len(openings) != 1 or len(ends) != 2:
        return {**evidence, "status": "UNKNOWN", "reason": "unresolved_approach_direction"}
    origin = openings[0]["position_mm"]
    other = next(end["position_mm"] for end in ends if end["role"] != "opening")
    target = add(origin, scale(unit(sub(origin, other)), length))
    evidence.update(start_mm=origin, end_mm=target)
    if length <= EPS_MM:
        return {**evidence, "status": "UNKNOWN", "reason": "approach_length_below_resolution"}
    segment = Edge.make_line(origin, target)
    measure = BRepExtrema_DistShapeShape(segment.wrapped, solid.wrapped, EPS_MM)
    if not measure.IsDone() or measure.NbSolution() < 1:
        return {**evidence, "status": "UNKNOWN", "reason": "unresolved_approach_distance"}
    radius = 0.0 if measure.InnerSolution() else measure.Value()
    if not math.isfinite(radius) or radius < 0:
        return {**evidence, "status": "UNKNOWN", "reason": "invalid_approach_distance"}
    evidence.update(actual_radius_mm=radius, deviation_mm=radius - minimum)
    if not measure.InnerSolution():
        evidence.update(axis_point_mm=measure.PointOnShape1(1).Coord(),
                        solid_point_mm=measure.PointOnShape2(1).Coord())
    if abs(radius - minimum) <= EPS_MM:
        return {**evidence, "status": "UNKNOWN", "reason": "approach_radius_near_limit"}
    if radius < minimum:
        return {**evidence, "status": "FAIL", "reason": "insufficient_approach_clearance"}
    return {**evidence, "status": "PASS"}
