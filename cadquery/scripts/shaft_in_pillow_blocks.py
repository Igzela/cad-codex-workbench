"""Shaft carried by two pillow blocks.

The long end of the shaft is at X = 0 and the axis runs along +X at the bore
height. Y crosses the bases. Z is up from the base bottoms. Each block is one
solid: a base, a web, and a tangent boss, with a through bore and two mounting
holes. A 1 mm chamfer is cut on each shaft end. The published pillow block has
no bearing seat, so the bore is a plain diameter larger than the journals.
Each mounting hole carries one plain cylinder, long enough for the base.
No thread helix is cut.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import ezdxf

from cadquery.scripts.solids import single_solid
from validators.common.fields import require_mapping, require_number, require_positive
from validators.common.iso273 import clearance_diameter_mm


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
    chamfer = require_positive(require_number(shaft, "end_chamfer", "shaft"), "shaft.end_chamfer")
    for index in (0, 2):
        radius = segments[index]["diameter"] / 2.0
        if chamfer >= radius or chamfer >= segments[index]["length"]:
            raise ValueError("shaft end chamfer does not fit the end segment")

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
    for index in (0, 2):
        journal = segments[index]["diameter"]
        if parsed["bore_diameter"] <= journal:
            raise ValueError(
                f"bore {parsed['bore_diameter']:.4f} mm is not larger than journal {journal:.4f} mm. "
                "A zero-clearance line fit is not used. The published pillow block has no bearing seat, "
                "so the bore is a plain clearance over the journals."
            )
    if parsed["bore_diameter"] >= segments[1]["diameter"]:
        raise ValueError("bore must stay smaller than the land so the shoulders can locate the shaft")
    hole_reach = parsed["hole_offset"] + parsed["hole_diameter"] / 2.0
    if hole_reach >= parsed["base_length"] / 2.0:
        raise ValueError("mounting hole does not fit in the pillow-block base")
    if parsed["web_width"] / 2.0 + parsed["hole_diameter"] / 2.0 > parsed["hole_offset"]:
        raise ValueError("mounting hole intersects the pillow-block web")
    parsed["hole_clearance"] = _hole_clearance(support, parsed["hole_diameter"])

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
    fasteners = _fastener_spec(block.get("fasteners"), parsed)
    return {
        "segments": segments,
        "chamfer": chamfer,
        "support": parsed,
        "placements": placements,
        "fasteners": fasteners,
    }


def build_shaft_in_pillow_blocks(spec: dict[str, Any]):
    """Return a compound of two pillow blocks, the shaft, and four plain shanks."""
    model = parse_shaft_in_pillow_blocks(spec)
    from build123d import Box, Compound, Cylinder, Pos, Rot

    supports = [
        _paint(
            _support(model["support"], center, Box, Cylinder, Pos, Rot),
            f"pillow-block-{index}",
            "#8d939b",
        )
        for index, center in enumerate(model["placements"], start=1)
    ]
    shaft = _paint(_shaft(model, Cylinder, Pos, Rot), "shaft", "#b08d57")
    fasteners = _shanks(model, Cylinder, Pos)
    return Compound(children=[*supports, shaft, *fasteners], label="shaft-in-pillow-blocks")


def write_shaft_in_pillow_blocks_dxf(spec: dict[str, Any], output_path: Path) -> Path:
    """Plan, side elevation, and one end view. Layers are OUTLINE and HOLES."""
    model = parse_shaft_in_pillow_blocks(spec)
    support = model["support"]
    fasteners = model["fasteners"]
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
            modelspace.add_circle(
                (center, sign * support["hole_offset"]),
                fasteners["shank_diameter"] / 2.0,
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
        _rect(
            modelspace,
            center - fasteners["shank_diameter"] / 2.0,
            _SIDE_Y,
            fasteners["shank_diameter"],
            fasteners["length"],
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
        _shaft_profile(model["segments"], support["bore_axis_height"], _SIDE_Y, model["chamfer"]),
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


def _hole_clearance(support: dict[str, Any], hole_diameter: float) -> dict[str, Any] | None:
    """ISO 273 applies only when the mounting hole is marked. The bore is not."""
    raw = support.get("hole_clearance")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("support.hole_clearance must be a mapping")
    nominal = raw.get("nominal")
    series = raw.get("series")
    if not isinstance(nominal, str) or not nominal:
        raise ValueError("support.hole_clearance.nominal must be a string such as 'M8'")
    if not isinstance(series, str) or not series:
        raise ValueError("support.hole_clearance.series must be fine, medium, or coarse")
    expected = clearance_diameter_mm(nominal, series)
    if abs(hole_diameter - expected) > 1e-9:
        raise ValueError(
            f"mounting hole is marked {nominal} {series}. "
            f"ISO 273 gives {expected:.4f} mm and the spec diameter is {hole_diameter:.4f} mm. "
            "ISO 273 is not applied to an unmarked hole, and it is not applied to the bore."
        )
    return {"nominal": nominal, "series": series, "diameter": expected}


def _fastener_spec(raw: Any, support: dict[str, float]) -> dict[str, float]:
    if not isinstance(raw, dict):
        raise ValueError("shaft_in_pillow_blocks.fasteners must be a mapping")
    if raw.get("helix") or raw.get("thread"):
        raise ValueError(
            "fasteners set a helix or a thread. A fastener solid is a plain cylinder. "
            "A thread helix is not cut."
        )
    kind = raw.get("kind", "through")
    if kind != "through":
        raise ValueError(
            f"fastener kind {kind!r} cannot be built. A thread helix is not cut. "
            "The shank is one plain cylinder through the base."
        )
    shank = require_positive(require_number(raw, "shank_diameter", "fasteners"), "fasteners.shank_diameter")
    length = require_positive(require_number(raw, "length", "fasteners"), "fasteners.length")
    if shank >= support["hole_diameter"]:
        raise ValueError("fastener shank must be smaller than the mounting hole")
    grip = support["base_thickness"]
    if length + 1e-9 < grip:
        raise ValueError(
            f"fastener length {length:.4f} mm is shorter than the grip {grip:.4f} mm. "
            "The grip is the pillow-block base. No washer and no nut are in this stack."
        )
    return {"shank_diameter": shank, "length": length}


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
    part = single_solid(part, "shaft")
    ends = (
        (0.0, model["segments"][0]["diameter"] / 2.0),
        (cursor, model["segments"][-1]["diameter"] / 2.0),
    )
    edges = _end_circles(part, ends)
    if len(edges) != 2:
        raise RuntimeError(f"expected 2 shaft end edges to chamfer, found {len(edges)}")
    from build123d import chamfer

    return single_solid(chamfer(edges, length=model["chamfer"]), "shaft")


def _shanks(model: dict[str, Any], cylinder, pos) -> list:
    support = model["support"]
    fasteners = model["fasteners"]
    solids = []
    index = 1
    for center in model["placements"]:
        for sign in (-1.0, 1.0):
            solid = pos(center, sign * support["hole_offset"], fasteners["length"] / 2.0) * cylinder(
                fasteners["shank_diameter"] / 2.0, fasteners["length"]
            )
            solids.append(_paint(single_solid(solid, "fastener"), f"fastener-{index}", "#243140"))
            index += 1
    return solids


def _end_circles(part, ends: tuple[tuple[float, float], tuple[float, float]]):
    from build123d import GeomType

    found = []
    for edge in part.edges():
        if edge.geom_type != GeomType.CIRCLE:
            continue
        center = edge.arc_center
        station = float(center.X)
        radius = float(edge.radius)
        for target_station, target_radius in ends:
            if abs(station - target_station) <= 1e-6 and abs(radius - target_radius) <= 1e-6:
                found.append(edge)
                break
    return found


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


def _shaft_profile(
    segments: list[dict[str, float]],
    axis_height: float,
    y_offset: float,
    chamfer: float,
) -> list[tuple[float, float]]:
    radii = [segment["diameter"] / 2.0 for segment in segments]
    lengths = [segment["length"] for segment in segments]
    center = y_offset + axis_height
    bottom: list[tuple[float, float]] = [
        (0.0, center - (radii[0] - chamfer)),
        (chamfer, center - radii[0]),
    ]
    cursor = 0.0
    for index, (radius, length) in enumerate(zip(radii, lengths)):
        cursor += length
        if index == len(segments) - 1:
            bottom.append((cursor - chamfer, center - radius))
            bottom.append((cursor, center - (radius - chamfer)))
        else:
            bottom.append((cursor, center - radius))
            bottom.append((cursor, center - radii[index + 1]))
    top = [(x, 2.0 * center - y) for x, y in reversed(bottom)]
    return bottom + top
