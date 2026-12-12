"""Measure a round counterbore with a complete shoulder and a through pilot."""

from __future__ import annotations

from dataclasses import dataclass
import math

from build123d import GeomType
from OCP.BRep import BRep_Tool
from OCP.Geom import Geom_CylindricalSurface
from OCP.TopLoc import TopLoc_Location

from step_acceptance.holes import (
    EPS_MM,
    Bore,
    _axis_hits,
    _edge_on_wire,
    _end_role,
    circular_wall_rims,
    cylindrical_topology,
)
from validators.common.geometry import Vec3, add, cross, dot, scale, sub, unit


@dataclass
class Counterbore:
    bore: Bore
    recess_diameter: float
    recess_depth: float
    shoulder: Vec3


def _neighbor(neighbors_by_edge, edge, wall):
    neighbors = [face for face in neighbors_by_edge[edge] if face != wall]
    return neighbors[0] if len(neighbors) == 1 else None


def _coaxial(pilot, recess, axes) -> bool:
    # A shared rigid placement preserves coincidence. Testing the local
    # axes avoids subtracting two independently transformed world points.
    first, second = TopLoc_Location(), TopLoc_Location()
    a = BRep_Tool.Surface_s(pilot.wrapped, first)
    b = BRep_Tool.Surface_s(recess.wrapped, second)
    if first.IsEqual(second) and all(isinstance(s, Geom_CylindricalSurface) for s in (a, b)):
        position, axis = a.Axis().Location().Coord(), a.Axis().Direction().Coord()
        other, direction = b.Axis().Location().Coord(), b.Axis().Direction().Coord()
    else:
        position, axis = axes[pilot]
        other, direction = axes[recess]
    return cross(axis, direction) == (0, 0, 0) and cross(sub(other, position), axis) == (0, 0, 0)


def _join_shoulder(solid, pilot, rim_index, profiles, neighbors_by_edge, axes) -> Counterbore | None:
    position, axis = axes[pilot]
    rims, stations = profiles[pilot]
    rim = rims[rim_index]
    shoulder = _neighbor(neighbors_by_edge, rim, pilot)
    if shoulder is None or shoulder.geom_type != GeomType.PLANE:
        return None
    border = [edge for edge in shoulder.edges() if edge != rim]
    if len(border) != 1 or not _edge_on_wire(rim, shoulder.inner_wires()):
        return None
    outer = border[0]
    if not _edge_on_wire(outer, [shoulder.outer_wire()]):
        return None
    recess = _neighbor(neighbors_by_edge, outer, shoulder)
    if recess not in profiles or recess.radius <= pilot.radius:
        return None
    if not _coaxial(pilot, recess, axes):
        return None
    recess_rims, _ = profiles[recess]
    if outer not in recess_rims:
        return None
    annulus_area = math.pi * (recess.radius**2 - pilot.radius**2)
    if abs(shoulder.area - annulus_area) > EPS_MM * math.tau * recess.radius:
        return None

    pilot_open = rims[1 - rim_index]
    recess_open = recess_rims[1 - recess_rims.index(outer)]
    shoulder_station = stations[rim_index]
    pilot_station = stations[1 - rim_index]
    recess_station = dot(sub(tuple(recess_open.arc_center), position), axis)
    if (pilot_station - shoulder_station) * (recess_station - shoulder_station) >= 0:
        return None
    direction = 1 if recess_station > shoulder_station else -1
    outward = scale(axis, direction)
    if dot(tuple(shoulder.normal_at()), outward) < 1 - 1e-10:
        return None
    if _end_role(pilot_open, pilot, neighbors_by_edge, axes) != "rim":
        return None
    if _end_role(recess_open, recess, neighbors_by_edge, axes) != "rim":
        return None
    if _axis_hits(solid, position, axis) != []:
        return None

    span = (pilot_station * direction, recess_station * direction)
    bore = Bore(position, outward, 2 * pilot.radius, span, "counterbore", ("opening", "opening"), 2)
    return Counterbore(
        bore, 2 * recess.radius, abs(recess_station - shoulder_station),
        add(position, scale(axis, shoulder_station)),
    )


def inspect_counterbores(solid) -> list[Counterbore]:
    neighbors, axes, _ = cylindrical_topology(solid)
    profiles = {}
    for wall, (position, axis) in axes.items():
        profile = circular_wall_rims(wall, position, axis, wall.radius)
        if profile is not None:
            profiles[wall] = profile
    found = []
    for pilot in profiles:
        for rim_index in (0, 1):
            match = _join_shoulder(solid, pilot, rim_index, profiles, neighbors, axes)
            if match is not None:
                found.append(match)
    return found


def measure_counterbore(check: dict, counterbores: list[Counterbore]) -> dict:
    axis = unit(check["axis"])
    point = check["position_mm"]
    dimensions = {
        "pilot_diameter_mm": "diameter_tolerance_mm",
        "counterbore_diameter_mm": "diameter_tolerance_mm",
        "counterbore_depth_mm": "depth_tolerance_mm",
    }
    expected = {key: check[key] for key in dimensions}
    expected.update(position_mm=point, axis=axis)
    tolerances = {key: check[key] for key in (
        "diameter_tolerance_mm", "depth_tolerance_mm", "position_tolerance_mm",
        "angle_tolerance_deg", "search_radius_mm",
    )}
    evidence = {
        "method": "analytic coaxial cylinders, complete planar annulus and B-rep axis intersection",
        "expected": expected, "tolerances": tolerances,
    }
    candidates = []
    for match in counterbores:
        observed = match.bore.at_datum(point, axis)
        if observed is None or observed["position_error_mm"] > check["search_radius_mm"]:
            continue
        if dot(observed["axis"], axis) < 0:
            observed["angle_error_deg"] = 180 - observed["angle_error_deg"]
        observed.update(
            pilot_diameter_mm=observed.pop("diameter_mm"), counterbore_diameter_mm=match.recess_diameter,
            counterbore_depth_mm=match.recess_depth, shoulder_mm=match.shoulder,
        )
        candidates.append(observed)
    if not candidates:
        return {**evidence, "status": "UNKNOWN", "reason": "no_proven_counterbore_at_datum"}
    if len(candidates) != 1:
        return {**evidence, "status": "UNKNOWN", "reason": "ambiguous_counterbores",
                "candidate_count": len(candidates), "candidates": candidates[:4]}

    actual = candidates[0]
    deviations = {key: actual[key] - expected[key] for key in dimensions}
    failed = [key.removesuffix("_mm") for key, tolerance in dimensions.items()
              if abs(deviations[key]) > check[tolerance]]
    if actual["position_error_mm"] > check["position_tolerance_mm"]:
        failed.append("position")
    if actual["angle_error_deg"] > check["angle_tolerance_deg"]:
        failed.append("opening_axis")
    deviations.update(position_mm=sub(actual["position_mm"], point), angle_deg=actual["angle_error_deg"])
    return {
        **evidence, "status": "FAIL" if failed else "PASS", "actual": actual,
        "deviations": deviations, "failed_dimensions": failed,
    }
