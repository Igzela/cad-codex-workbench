"""Circular plate: one axial extrusion, an optional bore, and through holes.

Holes are either a list of centres or one bolt circle. A bolt circle is placed
with the first hole on +X so the file is repeatable. The checker treats
rotation about the plate axis as free. The plate axis is Z and the mid-plane
is Z = 0. Units are millimetres.
"""

from __future__ import annotations

import math
from typing import Any

from cadquery.scripts.solids import single_solid
from validators.common.fields import as_number, require_mapping, require_number, require_positive


def parse_circular_plate(spec: dict[str, Any]) -> dict[str, Any]:
    block = require_mapping(spec, "circular_plate")
    outside = require_positive(
        require_number(block, "outside_diameter", "circular_plate"),
        "circular_plate.outside_diameter",
    )
    thickness = require_positive(
        require_number(block, "thickness", "circular_plate"),
        "circular_plate.thickness",
    )
    bore = None
    if "bore" in block and block["bore"] is not None:
        bore = require_positive(as_number(block["bore"], "circular_plate.bore"), "circular_plate.bore")
        if bore >= outside:
            raise ValueError(
                f"circular_plate bore {bore} mm must be smaller than outside_diameter {outside} mm"
            )

    has_bolt_circle = block.get("bolt_circle") is not None
    has_holes = bool(block.get("holes"))
    if has_bolt_circle and has_holes:
        raise ValueError("circular_plate accepts a bolt_circle or a holes list, not both")

    holes: list[dict[str, Any]] = []
    if has_bolt_circle:
        holes.extend(_bolt_circle_holes(block["bolt_circle"]))
    elif has_holes:
        holes.extend(_explicit_holes(block["holes"]))
    _assert_holes_fit(outside, bore, holes)
    return {
        "outside_diameter": outside,
        "thickness": thickness,
        "bore": bore,
        "holes": holes,
    }


def expected_area_mm2(spec: dict[str, Any]) -> float:
    """Net face area from the construction fields, in mm^2."""
    plate = parse_circular_plate(spec)
    area = math.pi / 4.0 * plate["outside_diameter"] ** 2
    if plate["bore"] is not None:
        area -= math.pi / 4.0 * plate["bore"] ** 2
    for hole in plate["holes"]:
        area -= math.pi / 4.0 * hole["diameter"] ** 2
    return area


def expected_volume_mm3(spec: dict[str, Any]) -> float:
    """Analytical volume: net area times thickness."""
    plate = parse_circular_plate(spec)
    return expected_area_mm2(spec) * plate["thickness"]


def build_circular_plate(spec: dict[str, Any]):
    """Return one plate solid. Field checks run before the kernel import."""
    plate = parse_circular_plate(spec)
    from build123d import Cylinder, Pos

    thickness = plate["thickness"]
    cutter = thickness + 2.0
    part = Cylinder(plate["outside_diameter"] / 2.0, thickness)
    if plate["bore"] is not None:
        part = part - Cylinder(plate["bore"] / 2.0, cutter)
    for hole in plate["holes"]:
        center_x, center_y = hole["center"]
        part = part - Pos(center_x, center_y, 0) * Cylinder(hole["diameter"] / 2.0, cutter)
    return single_solid(part, "circular plate")


def _bolt_circle_holes(bolt: Any) -> list[dict[str, Any]]:
    if not isinstance(bolt, dict):
        raise ValueError("circular_plate.bolt_circle must be a mapping")
    circle_diameter = require_positive(require_number(bolt, "diameter", "bolt_circle"), "bolt_circle.diameter")
    hole_diameter = require_positive(
        require_number(bolt, "hole_diameter", "bolt_circle"),
        "bolt_circle.hole_diameter",
    )
    count_raw = require_number(bolt, "count", "bolt_circle")
    if count_raw != int(count_raw) or int(count_raw) < 1:
        raise ValueError(f"bolt_circle.count must be an integer >= 1, got {count_raw!r}")
    count = int(count_raw)
    radius = circle_diameter / 2.0
    holes = []
    for index in range(count):
        angle = 2.0 * math.pi * index / count
        holes.append(
            {
                "center": (radius * math.cos(angle), radius * math.sin(angle)),
                "diameter": hole_diameter,
            }
        )
    return holes


def _explicit_holes(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise ValueError("circular_plate.holes must be a list")
    holes = []
    for index, hole in enumerate(raw):
        if not isinstance(hole, dict):
            raise ValueError(f"circular_plate hole {index} must be a mapping")
        center = hole.get("center")
        if not isinstance(center, (list, tuple)) or len(center) != 2:
            raise ValueError(f"circular_plate hole {index} center must be [x, y]")
        center_x = as_number(center[0], f"circular_plate hole {index} x")
        center_y = as_number(center[1], f"circular_plate hole {index} y")
        diameter = require_positive(
            require_number(hole, "diameter", f"circular_plate hole {index}"),
            f"circular_plate hole {index} diameter",
        )
        holes.append({"center": (center_x, center_y), "diameter": diameter})
    return holes


def _assert_holes_fit(outside: float, bore: float | None, holes: list[dict[str, Any]]) -> None:
    outer_radius = outside / 2.0
    bore_radius = 0.0 if bore is None else bore / 2.0
    placed: list[tuple[float, float, float]] = []
    for index, hole in enumerate(holes):
        center_x, center_y = hole["center"]
        hole_radius = hole["diameter"] / 2.0
        distance = math.hypot(center_x, center_y)
        if distance + hole_radius > outer_radius + 1e-9:
            raise ValueError(
                f"circular_plate hole {index} breaks out of the outside diameter "
                f"{outside} mm"
            )
        if bore_radius and distance - hole_radius < bore_radius - 1e-9:
            raise ValueError(f"circular_plate hole {index} intersects the bore")
        placed.append((center_x, center_y, hole_radius))
    for index, first in enumerate(placed):
        for other_index, second in enumerate(placed[index + 1 :], start=index + 1):
            gap = math.hypot(first[0] - second[0], first[1] - second[1])
            if gap < first[2] + second[2] - 1e-9:
                raise ValueError(f"circular_plate holes {index} and {other_index} overlap")
