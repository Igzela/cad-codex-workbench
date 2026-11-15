"""Rounded rectangular plate profile.

The plan origin is the lower-left corner of the outline. When ``thickness``
is absent the part is a drawing only. When it is present the same profile is
extruded along +Z from Z = 0. There is no wall, PCB, or standoff.
"""

from __future__ import annotations

import math
from typing import Any

from cadquery.scripts.enclosure import rounded_rect_area
from cadquery.scripts.solids import single_solid
from validators.common.fields import as_number, require_mapping, require_number, require_positive


def parse_rectangular_plate(spec: dict[str, Any]) -> dict[str, Any]:
    block = require_mapping(spec, "rectangular_plate")
    width = require_positive(require_number(block, "width", "rectangular_plate"), "rectangular_plate.width")
    height = require_positive(require_number(block, "height", "rectangular_plate"), "rectangular_plate.height")
    radius = require_number(block, "corner_radius", "rectangular_plate")
    if radius < 0 or radius * 2.0 > min(width, height) + 1e-9:
        raise ValueError("rectangular_plate.corner_radius must be >= 0 and at most half the shorter side")
    thickness = None
    if "thickness" in block and block["thickness"] is not None:
        thickness = require_positive(
            as_number(block["thickness"], "rectangular_plate.thickness"),
            "rectangular_plate.thickness",
        )
    holes = _holes(block.get("holes") or [])
    _assert_holes_fit(width, height, radius, holes)
    return {
        "width": width,
        "height": height,
        "corner_radius": radius,
        "thickness": thickness,
        "holes": holes,
    }


def has_thickness(spec: dict[str, Any]) -> bool:
    return parse_rectangular_plate(spec)["thickness"] is not None


def expected_area_mm2(spec: dict[str, Any]) -> float:
    """Net plan area: rounded rectangle minus the holes."""
    plate = parse_rectangular_plate(spec)
    area = rounded_rect_area(plate["width"], plate["height"], plate["corner_radius"])
    for hole in plate["holes"]:
        area -= math.pi * (hole["diameter"] / 2.0) ** 2
    return area


def expected_volume_mm3(spec: dict[str, Any]) -> float:
    plate = parse_rectangular_plate(spec)
    if plate["thickness"] is None:
        raise ValueError("rectangular_plate has no thickness; this spec is DXF only")
    return expected_area_mm2(spec) * plate["thickness"]


def build_rectangular_plate(spec: dict[str, Any]):
    """Extrude the profile. Refuses a spec that has no thickness, before the kernel import."""
    plate = parse_rectangular_plate(spec)
    if plate["thickness"] is None:
        raise ValueError("rectangular_plate has no thickness; write DXF only, not STEP")
    from build123d import Cylinder, Pos, Rectangle, extrude, fillet

    profile = fillet(
        Rectangle(plate["width"], plate["height"]).vertices(),
        radius=plate["corner_radius"],
    )
    part = Pos(plate["width"] / 2.0, plate["height"] / 2.0, 0) * extrude(profile, amount=plate["thickness"])
    cutter = plate["thickness"] + 2.0
    for hole in plate["holes"]:
        center_x, center_y = hole["center"]
        part = part - Pos(center_x, center_y, plate["thickness"] / 2.0) * Cylinder(hole["diameter"] / 2.0, cutter)
    return single_solid(part, "rectangular plate")


def _holes(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise ValueError("rectangular_plate.holes must be a list")
    holes = []
    for index, hole in enumerate(raw):
        if not isinstance(hole, dict):
            raise ValueError(f"rectangular_plate hole {index} must be a mapping")
        center = hole.get("center")
        if not isinstance(center, (list, tuple)) or len(center) != 2:
            raise ValueError(f"rectangular_plate hole {index} center must be [x, y]")
        holes.append(
            {
                "center": (
                    as_number(center[0], f"rectangular_plate hole {index} x"),
                    as_number(center[1], f"rectangular_plate hole {index} y"),
                ),
                "diameter": require_positive(
                    require_number(hole, "diameter", f"rectangular_plate hole {index}"),
                    f"rectangular_plate hole {index} diameter",
                ),
            }
        )
    return holes


def _assert_holes_fit(width: float, height: float, radius: float, holes: list[dict[str, Any]]) -> None:
    placed: list[tuple[float, float, float]] = []
    for index, hole in enumerate(holes):
        center_x, center_y = hole["center"]
        hole_radius = hole["diameter"] / 2.0
        if not _inside_rounded_rect(center_x, center_y, hole_radius, width, height, radius):
            raise ValueError(
                f"rectangular_plate hole {index} at ({center_x}, {center_y}) "
                f"diameter {hole['diameter']} mm does not fit in the outline"
            )
        placed.append((center_x, center_y, hole_radius))
    for index, first in enumerate(placed):
        for other_index, second in enumerate(placed[index + 1 :], start=index + 1):
            gap = math.hypot(first[0] - second[0], first[1] - second[1])
            if gap < first[2] + second[2] - 1e-9:
                raise ValueError(f"rectangular_plate holes {index} and {other_index} overlap")


def _inside_rounded_rect(
    center_x: float,
    center_y: float,
    hole_radius: float,
    width: float,
    height: float,
    corner_radius: float,
) -> bool:
    if center_x - hole_radius < -1e-9 or center_y - hole_radius < -1e-9:
        return False
    if center_x + hole_radius > width + 1e-9 or center_y + hole_radius > height + 1e-9:
        return False
    if corner_radius == 0:
        return True
    corners = (
        (corner_radius, corner_radius, 0.0, 0.0),
        (width - corner_radius, corner_radius, width, 0.0),
        (width - corner_radius, height - corner_radius, width, height),
        (corner_radius, height - corner_radius, 0.0, height),
    )
    for fillet_x, fillet_y, box_x, box_y in corners:
        if math.hypot(center_x - fillet_x, center_y - fillet_y) + hole_radius <= corner_radius + 1e-9:
            continue
        toward_x = box_x - center_x
        toward_y = box_y - center_y
        toward = math.hypot(toward_x, toward_y)
        if toward <= hole_radius:
            nearest = (box_x, box_y)
        else:
            nearest = (center_x + hole_radius * toward_x / toward, center_y + hole_radius * toward_y / toward)
        low_x, high_x = sorted((box_x, fillet_x))
        low_y, high_y = sorted((box_y, fillet_y))
        if not (low_x - 1e-9 <= nearest[0] <= high_x + 1e-9 and low_y - 1e-9 <= nearest[1] <= high_y + 1e-9):
            continue
        if math.hypot(nearest[0] - fillet_x, nearest[1] - fillet_y) > corner_radius + 1e-9:
            return False
    return True
