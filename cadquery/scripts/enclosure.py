"""Build the electronics enclosure base from a YAML spec.

The solid is an open-top tub. The plan frame matches the DXF generator:
X is ``outer_width``, Y is ``outer_height``, and the origin is the outer
minimum corner. Z is vertical, zero on the outer bottom face.

Vertical edges are filleted to ``corner_radius``. The inner corner radius is
``corner_radius - wall_thickness`` because the cavity is a smaller rounded
rectangle, not a shell offset of a different shape. Cable-gland holes are
cylinders through the named side wall. Standoffs stand on the inner floor.
Each pilot is drilled from the top of the boss to ``hole_depth`` and stops
inside the floor.
"""

from __future__ import annotations

import math
from typing import Any

# Buried into the floor so the boss fuses into the tub instead of sitting on a
# coincident face. The extra length is already floor material, so it does not
# change the volume above the floor.
BOSS_FUSE_OVERLAP_MM = 0.2
# Cutter stick-out on each side of a wall. The extra length is outside the
# solid or in the open cavity, so the removed volume is the wall chord only.
HOLE_CUTTER_CLEARANCE_MM = 1.0
# Pilot cutter stick-out above the boss, in open air.
PILOT_TOP_CLEARANCE_MM = 0.5


def _f(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite, got {value!r}")
    return number


def _required(mapping: dict[str, Any], key: str, label: str) -> Any:
    if key not in mapping:
        raise ValueError(f"{label} is missing required key {key!r}")
    return mapping[key]


def rounded_rect_area(width: float, height: float, radius: float) -> float:
    """Area of a rectangle with circular corner fillets, in mm^2."""
    if radius < 0:
        raise ValueError(f"corner radius must be >= 0, got {radius}")
    if radius == 0:
        return width * height
    return width * height - (4.0 - math.pi) * radius * radius


def expected_volume_mm3(spec: dict[str, Any]) -> float:
    """Analytical volume for the enclosure this module builds.

    Assumes each cable hole passes through one flat wall of thickness
    ``wall_thickness`` and does not break out of that wall, and each pilot
    removes a full cylinder of ``hole_depth`` from solid material.
    """
    width, height, depth, wall, radius = _enclosure_values(spec)
    outer_area = rounded_rect_area(width, height, radius)
    inner_radius = radius - wall
    inner_area = rounded_rect_area(width - 2.0 * wall, height - 2.0 * wall, inner_radius)
    shell = outer_area * wall + (outer_area - inner_area) * (depth - wall)

    holes = 0.0
    for hole in spec["cable_gland_holes"]:
        radius_hole = _f(hole["diameter"], "cable hole diameter") / 2.0
        holes += math.pi * radius_hole * radius_hole * wall

    standoffs = spec["pcb"]["standoffs"]
    count = len(standoffs["positions"])
    boss_radius = _f(standoffs["diameter"], "standoff diameter") / 2.0
    pilot_radius = _f(standoffs["hole_diameter"], "standoff hole_diameter") / 2.0
    boss_height = _f(standoffs["height"], "standoff height")
    hole_depth = _f(standoffs["hole_depth"], "standoff hole_depth")
    net_bosses = count * math.pi * (
        boss_height * boss_radius * boss_radius - hole_depth * pilot_radius * pilot_radius
    )
    return shell - holes + net_bosses


def _enclosure_values(spec: dict[str, Any]) -> tuple[float, float, float, float, float]:
    enclosure = _required(spec, "enclosure", "spec")
    width = _f(_required(enclosure, "outer_width", "enclosure"), "enclosure.outer_width")
    height = _f(_required(enclosure, "outer_height", "enclosure"), "enclosure.outer_height")
    depth = _f(_required(enclosure, "outer_depth", "enclosure"), "enclosure.outer_depth")
    wall = _f(_required(enclosure, "wall_thickness", "enclosure"), "enclosure.wall_thickness")
    radius = _f(_required(enclosure, "corner_radius", "enclosure"), "enclosure.corner_radius")
    if min(width, height, depth, wall) <= 0:
        raise ValueError("enclosure width, height, depth, and wall thickness must be positive")
    if wall * 2.0 >= min(width, height):
        raise ValueError("wall thickness leaves no interior cavity")
    if wall >= depth:
        raise ValueError("wall thickness must be smaller than outer_depth so the top can be open")
    if radius < 0 or radius * 2.0 > min(width, height):
        raise ValueError("corner_radius must be >= 0 and at most half the shorter plan side")
    if radius <= wall:
        raise ValueError(
            "corner_radius must be greater than wall_thickness so the inner corners stay filleted"
        )
    return width, height, depth, wall, radius


def build_enclosure(spec: dict[str, Any]):
    """Return a single open-top enclosure solid in millimetres."""
    from build123d import Cylinder, Pos, Rot, extrude

    width, height, depth, wall, radius = _enclosure_values(spec)
    standoffs = _required(_required(spec, "pcb", "spec"), "standoffs", "pcb")
    boss_diameter = _f(_required(standoffs, "diameter", "standoffs"), "standoff diameter")
    pilot_diameter = _f(_required(standoffs, "hole_diameter", "standoffs"), "standoff hole_diameter")
    boss_height = _f(_required(standoffs, "height", "standoffs"), "standoff height")
    hole_depth = _f(_required(standoffs, "hole_depth", "standoffs"), "standoff hole_depth")
    positions = _required(standoffs, "positions", "standoffs")
    if boss_diameter <= pilot_diameter:
        raise ValueError("standoff diameter must be larger than hole_diameter")
    if boss_height <= 0 or hole_depth <= 0:
        raise ValueError("standoff height and hole_depth must be positive")
    if hole_depth >= boss_height + wall:
        raise ValueError(
            "standoff hole_depth would break through the outer bottom; "
            f"hole_depth={hole_depth} mm, height+wall={boss_height + wall} mm"
        )

    outer = extrude(_placed_profile(width, height, radius, width / 2.0, height / 2.0), amount=depth)
    inner_profile = _placed_profile(
        width - 2.0 * wall,
        height - 2.0 * wall,
        radius - wall,
        width / 2.0,
        height / 2.0,
    )
    # Protrude above the rim so the subtraction opens the top.
    inner = Pos(0, 0, wall) * extrude(inner_profile, amount=depth - wall + 1.0)
    part = outer - inner

    holes = spec.get("cable_gland_holes") or []
    for hole in holes:
        part = part - _cable_cutter(hole, width, height, depth, wall, radius)

    bosses = []
    pilots = []
    boss_radius = boss_diameter / 2.0
    pilot_radius = pilot_diameter / 2.0
    for index, position in enumerate(positions):
        if len(position) != 2:
            raise ValueError(f"standoff position {index} must be [x, y]")
        x = _f(position[0], f"standoff {index} x")
        y = _f(position[1], f"standoff {index} y")
        margin = wall + boss_radius
        if not (margin <= x <= width - margin and margin <= y <= height - margin):
            raise ValueError(
                f"standoff at ({x}, {y}) does not fit inside the cavity "
                f"with diameter {boss_diameter} mm"
            )
        boss_top = wall + boss_height
        boss_bottom = wall - BOSS_FUSE_OVERLAP_MM
        bosses.append(
            Pos(x, y, (boss_top + boss_bottom) / 2.0)
            * Cylinder(boss_radius, boss_top - boss_bottom)
        )
        pilot_top = boss_top + PILOT_TOP_CLEARANCE_MM
        pilot_bottom = boss_top - hole_depth
        pilots.append(
            Pos(x, y, (pilot_top + pilot_bottom) / 2.0)
            * Cylinder(pilot_radius, pilot_top - pilot_bottom)
        )

    if bosses:
        part = part + bosses
    if pilots:
        part = part - pilots

    solids = list(part.solids())
    if len(solids) != 1:
        raise RuntimeError(f"enclosure builder produced {len(solids)} solids; expected 1")
    solid = solids[0]
    if not solid.is_valid:
        raise RuntimeError("enclosure solid is not valid")
    return solid


def _placed_profile(width: float, height: float, radius: float, center_x: float, center_y: float):
    from build123d import Pos, Rectangle, fillet

    profile = fillet(Rectangle(width, height).vertices(), radius=radius)
    return Pos(center_x, center_y) * profile


def _cable_cutter(hole: dict[str, Any], width: float, height: float, depth: float, wall: float, corner_radius: float):
    from build123d import Cylinder, Pos, Rot

    hole_id = hole.get("id", "<unnamed>")
    center = _required(hole, "center", f"cable hole {hole_id}")
    if len(center) != 2:
        raise ValueError(f"cable hole {hole_id} center must be [x, y]")
    center_x = _f(center[0], f"cable hole {hole_id} center x")
    center_y = _f(center[1], f"cable hole {hole_id} center y")
    z = _f(_required(hole, "z", f"cable hole {hole_id}"), f"cable hole {hole_id} z")
    diameter = _f(_required(hole, "diameter", f"cable hole {hole_id}"), f"cable hole {hole_id} diameter")
    side = _required(hole, "side", f"cable hole {hole_id}")
    if diameter <= 0:
        raise ValueError(f"cable hole {hole_id} diameter must be positive")
    radius = diameter / 2.0
    if z - radius < wall or z + radius > depth:
        raise ValueError(
            f"cable hole {hole_id} breaks out of the side wall vertically: "
            f"z={z} mm, diameter={diameter} mm, wall={wall} mm, depth={depth} mm"
        )

    length = wall + 2.0 * HOLE_CUTTER_CLEARANCE_MM
    if side == "left":
        _require_near(center_x, 0.0, f"cable hole {hole_id} center x", "0 for side left")
        _require_clear_of_fillet(center_y, radius, corner_radius, height, hole_id)
        location = (wall / 2.0, center_y, z)
        rotation = Rot(0, 90, 0)
    elif side == "right":
        _require_near(center_x, width, f"cable hole {hole_id} center x", "outer_width for side right")
        _require_clear_of_fillet(center_y, radius, corner_radius, height, hole_id)
        location = (width - wall / 2.0, center_y, z)
        rotation = Rot(0, 90, 0)
    elif side == "front":
        _require_near(center_y, 0.0, f"cable hole {hole_id} center y", "0 for side front")
        _require_clear_of_fillet(center_x, radius, corner_radius, width, hole_id)
        location = (center_x, wall / 2.0, z)
        rotation = Rot(90, 0, 0)
    elif side == "back":
        _require_near(center_y, height, f"cable hole {hole_id} center y", "outer_height for side back")
        _require_clear_of_fillet(center_x, radius, corner_radius, width, hole_id)
        location = (center_x, height - wall / 2.0, z)
        rotation = Rot(90, 0, 0)
    else:
        raise ValueError(f"cable hole {hole_id} side must be left, right, front, or back, got {side!r}")

    return Pos(*location) * rotation * Cylinder(radius, length)


def _require_near(actual: float, expected: float, label: str, description: str) -> None:
    if abs(actual - expected) > 0.5:
        raise ValueError(f"{label} is {actual} mm; expected {description}")


def _require_clear_of_fillet(
    along_wall: float, hole_radius: float, corner_radius: float, wall_length: float, hole_id: str
) -> None:
    low = along_wall - hole_radius
    high = along_wall + hole_radius
    if low < corner_radius or high > wall_length - corner_radius:
        raise ValueError(
            f"cable hole {hole_id} intersects a corner fillet; "
            "move it toward the middle of the wall or reduce the diameter"
        )
