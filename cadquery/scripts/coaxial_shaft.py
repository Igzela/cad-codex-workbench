"""Coaxial shaft: ordered plain cylinders, plus an optional cross hole.

Segments are stacked from the free end at Z = 0 along +Z, in the order given.
There is no chamfer, socket, or thread helix. A cross hole is a plain cylinder
whose axis is X, through the shaft axis, at ``distance_from_free_end``.
"""

from __future__ import annotations

import math
from typing import Any

from cadquery.scripts.solids import single_solid
from validators.common.fields import require_mapping, require_number, require_positive


def parse_coaxial_shaft(spec: dict[str, Any]) -> dict[str, Any]:
    block = require_mapping(spec, "coaxial_shaft")
    raw_segments = block.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise ValueError("coaxial_shaft.segments must be a non-empty list")
    segments = []
    for index, segment in enumerate(raw_segments):
        if not isinstance(segment, dict):
            raise ValueError(f"coaxial_shaft segment {index} must be a mapping")
        label = f"coaxial_shaft segment {index}"
        segments.append(
            {
                "diameter": require_positive(require_number(segment, "diameter", label), f"{label}.diameter"),
                "length": require_positive(require_number(segment, "length", label), f"{label}.length"),
            }
        )
    cross_hole = None
    if block.get("cross_hole") is not None:
        raw_hole = block["cross_hole"]
        if not isinstance(raw_hole, dict):
            raise ValueError("coaxial_shaft.cross_hole must be a mapping")
        cross_hole = {
            "diameter": require_positive(
                require_number(raw_hole, "diameter", "cross_hole"),
                "cross_hole.diameter",
            ),
            "distance_from_free_end": require_number(
                raw_hole, "distance_from_free_end", "cross_hole"
            ),
        }
        if cross_hole["distance_from_free_end"] < 0:
            raise ValueError("cross_hole.distance_from_free_end must be >= 0")
        _host_segment(segments, cross_hole)
    return {"segments": segments, "cross_hole": cross_hole}


def expected_volume_mm3(spec: dict[str, Any]) -> float:
    """Sum of the cylinder volumes, minus the cross-hole intersection when present."""
    shaft = parse_coaxial_shaft(spec)
    volume = 0.0
    for segment in shaft["segments"]:
        volume += math.pi / 4.0 * segment["diameter"] ** 2 * segment["length"]
    cross_hole = shaft["cross_hole"]
    if cross_hole is None:
        return volume
    host = _host_segment(shaft["segments"], cross_hole)
    removed = cross_hole_removed_volume(host["diameter"] / 2.0, cross_hole["diameter"] / 2.0)
    return volume - removed


def cross_hole_removed_volume(shaft_radius: float, hole_radius: float) -> float:
    """Volume removed by a diametral hole whose axis intersects the shaft axis.

    The two cylinders are perpendicular. The integral is

    ``8 r^2 ∫_0^{π/2} cos^2(φ) sqrt(R^2 - r^2 sin^2(φ)) dφ``.
    """
    if hole_radius <= 0 or shaft_radius <= 0:
        raise ValueError("cross-hole radii must be positive")
    if hole_radius >= shaft_radius:
        raise ValueError("cross hole must be smaller than the segment it passes through")
    steps = 4000
    limit = math.pi / 2.0
    step = limit / steps

    def integrand(phi: float) -> float:
        return math.cos(phi) ** 2 * math.sqrt(shaft_radius**2 - hole_radius**2 * math.sin(phi) ** 2)

    total = integrand(0.0) + integrand(limit)
    for index in range(1, steps):
        weight = 4.0 if index % 2 else 2.0
        total += weight * integrand(index * step)
    return 8.0 * hole_radius**2 * total * step / 3.0


def build_coaxial_shaft(spec: dict[str, Any]):
    """Fuse the segments, then cut the cross hole. Field checks run first."""
    shaft = parse_coaxial_shaft(spec)
    from build123d import Cylinder, Pos, Rot

    part = None
    station = 0.0
    for segment in shaft["segments"]:
        length = segment["length"]
        cylinder = Pos(0, 0, station + length / 2.0) * Cylinder(segment["diameter"] / 2.0, length)
        part = cylinder if part is None else part + cylinder
        station += length

    cross_hole = shaft["cross_hole"]
    if cross_hole is not None:
        host = _host_segment(shaft["segments"], cross_hole)
        cutter_length = host["diameter"] + 2.0
        cutter = Pos(0, 0, cross_hole["distance_from_free_end"]) * Rot(0, 90, 0) * Cylinder(
            cross_hole["diameter"] / 2.0,
            cutter_length,
        )
        part = part - cutter
    return single_solid(part, "coaxial shaft")


def _host_segment(segments: list[dict[str, float]], cross_hole: dict[str, float]) -> dict[str, float]:
    """Return the segment that fully contains the cross hole."""
    station = cross_hole["distance_from_free_end"]
    hole_radius = cross_hole["diameter"] / 2.0
    cursor = 0.0
    for segment in segments:
        start = cursor
        end = cursor + segment["length"]
        inside = start + hole_radius < station < end - hole_radius
        if inside and cross_hole["diameter"] < segment["diameter"]:
            return segment
        cursor = end
    raise ValueError(
        "cross hole must lie fully inside one segment and be smaller than that segment's diameter; "
        f"diameter {cross_hole['diameter']} mm at {station} mm from the free end"
    )
