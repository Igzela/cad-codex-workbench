"""90 degree inside-corner bracket.

The outside corner is the origin. One leg occupies X = 0..leg_length and
Z = 0..thickness. The other occupies X = 0..thickness and Z = 0..leg_length.
Width is Y. Two through holes lie on each leg. Edges are sharp.
"""

from __future__ import annotations

import math
from typing import Any

from cadquery.scripts.solids import single_solid
from validators.common.fields import require_mapping, require_number, require_positive


def parse_inside_corner_bracket(spec: dict[str, Any]) -> dict[str, Any]:
    block = require_mapping(spec, "inside_corner_bracket")
    label = "inside_corner_bracket"
    leg_length = require_positive(require_number(block, "leg_length", label), f"{label}.leg_length")
    thickness = require_positive(require_number(block, "thickness", label), f"{label}.thickness")
    width = require_positive(require_number(block, "width", label), f"{label}.width")
    hole_diameter = require_positive(require_number(block, "hole_diameter", label), f"{label}.hole_diameter")
    end_distance = require_positive(require_number(block, "end_distance", label), f"{label}.end_distance")
    pitch = require_positive(require_number(block, "pitch", label), f"{label}.pitch")
    side_offset = require_positive(require_number(block, "side_offset", label), f"{label}.side_offset")
    if abs(2.0 * end_distance + pitch - leg_length) > 1e-4:
        raise ValueError(
            "inside_corner_bracket holes must be centred on the leg: "
            "2 * end_distance + pitch must equal leg_length"
        )
    hole_radius = hole_diameter / 2.0
    if side_offset - hole_radius <= 0 or width - side_offset - hole_radius <= 0:
        raise ValueError("inside_corner_bracket holes do not fit in the leg width")
    if end_distance - hole_radius <= thickness:
        raise ValueError("inside_corner_bracket holes intersect the other leg")
    return {
        "leg_length": leg_length,
        "thickness": thickness,
        "width": width,
        "hole_diameter": hole_diameter,
        "end_distance": end_distance,
        "pitch": pitch,
        "side_offset": side_offset,
        "hole_stations": (end_distance, end_distance + pitch),
    }


def expected_volume_mm3(spec: dict[str, Any]) -> float:
    """L volume minus four through holes. The corner overlap is counted once."""
    bracket = parse_inside_corner_bracket(spec)
    gross = bracket["width"] * bracket["thickness"] * (2.0 * bracket["leg_length"] - bracket["thickness"])
    hole = math.pi * (bracket["hole_diameter"] / 2.0) ** 2 * bracket["thickness"]
    return gross - 4.0 * hole


def build_inside_corner_bracket(spec: dict[str, Any]):
    """Union the two legs, then drill two holes through each. Field checks run first."""
    bracket = parse_inside_corner_bracket(spec)
    from build123d import Box, Cylinder, Pos, Rot

    leg_length = bracket["leg_length"]
    thickness = bracket["thickness"]
    width = bracket["width"]
    hole_radius = bracket["hole_diameter"] / 2.0
    horizontal = Pos(leg_length / 2.0, width / 2.0, thickness / 2.0) * Box(leg_length, width, thickness)
    vertical = Pos(thickness / 2.0, width / 2.0, leg_length / 2.0) * Box(thickness, width, leg_length)
    part = horizontal + vertical
    cutter = thickness + 2.0
    for station in bracket["hole_stations"]:
        part = part - Pos(station, bracket["side_offset"], thickness / 2.0) * Cylinder(hole_radius, cutter)
        part = part - Pos(thickness / 2.0, bracket["side_offset"], station) * Rot(0, 90, 0) * Cylinder(
            hole_radius, cutter
        )
    return single_solid(part, "inside corner bracket")
