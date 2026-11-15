"""Shaft carried by two pillow blocks.

The long end of the shaft is at X = 0 and the axis runs along +X at the bore
height. Y crosses the bases. Z is up from the base bottoms. Each block is one
solid: a base, a web, and a tangent boss, with a through bore and two mounting
holes. A 1 mm chamfer on each published shaft end is not cut. The bore and the
journals are the same published diameter, so the shaft touches the bores.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import ezdxf

from cadquery.scripts.solids import single_solid
from validators.common.fields import require_mapping, require_number, require_positive


# Sheet offsets so the plan, the side elevation, and the end view do not overlap.
_SIDE_Y = 120.0
_END_X = 200.0


def parse_shaft_in_pillow_blocks(spec: dict[str, Any]) -> dict[str, Any]:
    block = require_mapping(spec, "shaft_in_pillow_blocks")
    shaft = require_mapping(block, "shaft")
    raw_segments = shaft.get("segments")
    if not isinstance(raw_segments, list) or len(raw_segments) != 3:
        raise ValueError("shaft_in_pillow_blocks shaft needs three segments")
    segments = []
    for index, segment in enumerate(raw_segments):
        if not isinstance(segment, dict):
            raise ValueError(f"shaft segment {index} must be a mapping")
        label = f"shaft segment {index}"
        segments.append(
            {
                "diameter": require_positive(require_number(segment, "diameter", label), f"{label}.diameter"),
                "length": require_positive(require_number(segment, "length", label), f"{label}.length"),
            }
        )

    support = require_mapping(block, "support")
    label = "support"
    parsed = {
        "base_length": require_positive(require_number(support, "base_length", label), "support.base_length"),
        "base_width": require_positive(require_number(support, "base_width", label), "support.base_width"),
        "base_thickness": require_positive(
            require_number(support, "base_thickness", label), "support.base_thickness"
        ),
        "web_width": require_positive(require_number(support, "web_width", label), "support.web_width"),
        "bore_axis_height": require_positive(
            require_number(support, "bore_axis_height", label), "support.bore_axis_height"
        ),
        "boss_radius": require_positive(require_number(support, "boss_radius", label), "support.boss_radius"),
        "bore_diameter": require_positive(require_number(support, "bore_diameter", label), "support.bore_diameter"),
        "hole_diameter": require_positive(require_number(support, "hole_diameter", label), "support.hole_diameter"),
        "hole_offset": require_positive(require_number(support, "hole_offset", label), "support.hole_offset"),
    }
    if abs(parsed["boss_radius"] * 2.0 - parsed["web_width"]) > 1e-9:
        raise ValueError("pillow-block boss diameter must equal the web width")
    if parsed["bore_diameter"] >= parsed["boss_radius"] * 2.0:
        raise ValueError("pillow-block bore must be smaller than the boss")
    if parsed["bore_axis_height"] <= parsed["base_thickness"]:
        raise ValueError("pillow-block bore axis must sit above the base")
    hole_reach = parsed["hole_offset"] + parsed["hole_diameter"] / 2.0
    if hole_reach >= parsed["base_length"] / 2.0:
        raise ValueError("mounting hole does not fit in the pillow-block base")
    if parsed["web_width"] / 2.0 + parsed["hole_diameter"] / 2.0 > parsed["hole_offset"]:
        raise ValueError("mounting hole intersects the pillow-block web")

    raw_placements = block.get("placements")
    if not isinstance(raw_placements, list) or len(raw_placements) != 2:
        raise ValueError("shaft_in_pillow_blocks needs two support placements")
    placements = []
    for index, placement in enumerate(raw_placements):
        if not isinstance(placement, dict):
            raise ValueError(f"support placement {index} must be a mapping")
        placements.append(
            require_number(placement, "center_from_long_end", f"support placement {index}")
        )
    return {"segments": segments, "support": parsed, "placements": placements}


def build_shaft_in_pillow_blocks(spec: dict[str, Any]):
    """Return a compound of two pillow blocks and the shaft."""
    model = parse_shaft_in_pillow_blocks(spec)
    from build123d import Box, Color, Compound, Cylinder, Pos, Rot

    supports = [
        _paint(
            _support(model["support"], center, Box, Cylinder, Pos, Rot),
            f"pillow-block-{index}",
            "#8d939b",
        )
        for index, center in enumerate(model["placements"], start=1)
    ]
    shaft = _paint(_shaft(model, Cylinder, Pos, Rot), "shaft", "#b08d57")
    return Compound(children=[*supports, shaft], label="shaft-in-pillow-blocks")


def write_shaft_in_pillow_blocks_dxf(spec: dict[str, Any], output_path: Path) -> Path:
    """Plan, side elevation, and one end view. Layers are OUTLINE and HOLES."""
    model = parse_shaft_in_pillow_blocks(spec)
    support = model["support"]
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    doc.layers.add("OUTLINE")
    doc.layers.add("HOLES")
    modelspace = doc.modelspace()

    for center in model["placements"]:
        _rect(
            modelspace,
            center - support["base_width"] / 2.0,
            -support["base_length"] / 2.0,
            support["base_width"],
            support["base_length"],
            "OUTLINE",
        )
        for sign in (-1.0, 1.0):
            modelspace.add_circle(
                (center, sign * support["hole_offset"]),
                support["hole_diameter"] / 2.0,
                dxfattribs={"layer": "HOLES"},
            )
        _rect(
            modelspace,
            center - support["base_width"] / 2.0,
            _SIDE_Y,
            support["base_width"],
            support["base_thickness"],
            "OUTLINE",
        )
        upper = support["bore_axis_height"] + support["boss_radius"] - support["base_thickness"]
        _rect(
            modelspace,
            center - support["base_width"] / 2.0,
            _SIDE_Y + support["base_thickness"],
            support["base_width"],
            upper,
            "OUTLINE",
        )

    cursor = 0.0
    for segment in model["segments"]:
        _rect(
            modelspace,
            cursor,
            -segment["diameter"] / 2.0,
            segment["length"],
            segment["diameter"],
            "OUTLINE",
        )
        cursor += segment["length"]

    modelspace.add_lwpolyline(
        _shaft_profile(model["segments"], support["bore_axis_height"], _SIDE_Y),
        close=True,
        dxfattribs={"layer": "OUTLINE"},
    )

    _rect(modelspace, _END_X, 0.0, support["base_length"], support["base_thickness"], "OUTLINE")
    web_x = _END_X + (support["base_length"] - support["web_width"]) / 2.0
    _rect(modelspace, web_x, 0.0, support["web_width"], support["bore_axis_height"], "OUTLINE")
    boss_center = (_END_X + support["base_length"] / 2.0, support["bore_axis_height"])
    modelspace.add_arc(boss_center, support["boss_radius"], 0.0, 180.0, dxfattribs={"layer": "OUTLINE"})
    modelspace.add_circle(
        boss_center,
        support["bore_diameter"] / 2.0,
        dxfattribs={"layer": "HOLES"},
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(output_path)
    return output_path


def _support(support: dict[str, float], center: float, box, cylinder, pos, rot):
    width = support["base_width"]
    base = pos(center, 0, support["base_thickness"] / 2.0) * box(
        width, support["base_length"], support["base_thickness"]
    )
    web = pos(center, 0, support["bore_axis_height"] / 2.0) * box(
        width, support["web_width"], support["bore_axis_height"]
    )
    boss = pos(center, 0, support["bore_axis_height"]) * rot(0, 90, 0) * cylinder(
        support["boss_radius"], width
    )
    part = base + web + boss
    cutter = width + 4.0
    part = part - pos(center, 0, support["bore_axis_height"]) * rot(0, 90, 0) * cylinder(
        support["bore_diameter"] / 2.0, cutter
    )
    hole_cutter = support["base_thickness"] + 4.0
    for sign in (-1.0, 1.0):
        part = part - pos(center, sign * support["hole_offset"], support["base_thickness"] / 2.0) * cylinder(
            support["hole_diameter"] / 2.0, hole_cutter
        )
    return single_solid(part, "pillow block")


def _shaft(model: dict[str, Any], cylinder, pos, rot):
    height = model["support"]["bore_axis_height"]
    part = None
    cursor = 0.0
    for segment in model["segments"]:
        length = segment["length"]
        piece = pos(cursor + length / 2.0, 0, height) * rot(0, 90, 0) * cylinder(
            segment["diameter"] / 2.0, length
        )
        part = piece if part is None else part + piece
        cursor += length
    return single_solid(part, "shaft")


def _paint(part, label: str, color: str):
    from build123d import Color

    part.label = label
    part.color = Color(color)
    return part


def _rect(modelspace, x: float, y: float, width: float, height: float, layer: str) -> None:
    modelspace.add_lwpolyline(
        [(x, y), (x + width, y), (x + width, y + height), (x, y + height)],
        close=True,
        dxfattribs={"layer": layer},
    )


def _shaft_profile(segments: list[dict[str, float]], axis_height: float, y_offset: float) -> list[tuple[float, float]]:
    bottom: list[tuple[float, float]] = []
    top: list[tuple[float, float]] = []
    cursor = 0.0
    for segment in segments:
        radius = segment["diameter"] / 2.0
        bottom.append((cursor, y_offset + axis_height - radius))
        top.append((cursor, y_offset + axis_height + radius))
        cursor += segment["length"]
        bottom.append((cursor, y_offset + axis_height - radius))
        top.append((cursor, y_offset + axis_height + radius))
    top.reverse()
    return bottom + top
