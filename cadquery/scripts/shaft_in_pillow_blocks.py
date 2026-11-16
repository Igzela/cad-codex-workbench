"""Shaft carried by two pillow blocks on one machine base.

The long end of the shaft is at X = 0 and the axis runs along +X at the bore
height. Y crosses the bases. Z is up from the pillow-block bottoms. Each block
is one solid: a base, a web, and a tangent boss, with a through bore and two
mounting holes. A 1 mm chamfer is cut on each shaft end. The published pillow
block has no bearing seat, so the bore is a plain diameter larger than the
journals. One flat plate sits under both blocks. Each mounting hole carries
one plain cylinder through that plate and the block, and one plain-cylinder
nut with a plain bore. Four clearance holes in the plate, outside both
pillow-block footprints, each carry a plain-cylinder bolt and nut so the plate
can be fastened to a bench. One plain-cylinder hub sits on the long end
that sticks out of a block. The published HTD groove, the flanges, and a
keyway are not cut. No thread helix is cut, and no bearing is added.
"""

from __future__ import annotations

import math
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
    parsed["hole_clearance"] = _marked_hole(support, parsed["hole_diameter"], "support")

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
    machine_base = _machine_base(block.get("machine_base"), parsed, placements)
    fasteners = _fastener_spec(block.get("fasteners"), parsed, machine_base)
    bench = _bench_spec(block.get("bench"), parsed, placements, machine_base)
    pulley = _pulley_spec(block.get("pulley"), segments, parsed, placements, chamfer)
    return {
        "segments": segments,
        "chamfer": chamfer,
        "support": parsed,
        "placements": placements,
        "machine_base": machine_base,
        "fasteners": fasteners,
        "bench": bench,
        "pulley": pulley,
    }


def build_shaft_in_pillow_blocks(spec: dict[str, Any]):
    """Return the blocks, the shaft, the pulley, the base, and the fasteners."""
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
    pulley = _paint(_pulley(model, Cylinder, Pos, Rot), "pulley", "#3f6f8f")
    base = _paint(_base_plate(model, Box, Cylinder, Pos), "machine-base", "#2f5d8c")
    fasteners = _shanks(model, Cylinder, Pos)
    nuts = _nuts(model, Cylinder, Pos)
    bench_bolts = _bench_shanks(model, Cylinder, Pos)
    bench_nuts = _bench_nuts(model, Cylinder, Pos)
    return Compound(
        children=[*supports, shaft, pulley, base, *fasteners, *nuts, *bench_bolts, *bench_nuts],
        label="shaft-in-pillow-blocks",
    )


def write_shaft_in_pillow_blocks_dxf(spec: dict[str, Any], output_path: Path) -> Path:
    """Plan, side elevation, and one end view. Layers are OUTLINE and HOLES."""
    model = parse_shaft_in_pillow_blocks(spec)
    support = model["support"]
    fasteners = model["fasteners"]
    machine_base = model["machine_base"]
    bench = model["bench"]
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    doc.layers.add("OUTLINE")
    doc.layers.add("HOLES")
    modelspace = doc.modelspace()
    x_center = (min(model["placements"]) + max(model["placements"])) / 2.0
    _rect(
        modelspace,
        x_center - machine_base["length"] / 2.0,
        -machine_base["width"] / 2.0,
        machine_base["length"],
        machine_base["width"],
        "OUTLINE",
    )
    _rect(
        modelspace,
        x_center - machine_base["length"] / 2.0,
        _SIDE_Y - machine_base["thickness"],
        machine_base["length"],
        machine_base["thickness"],
        "OUTLINE",
    )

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
            modelspace.add_circle(
                (center, sign * support["hole_offset"]),
                fasteners["nut_diameter"] / 2.0,
                dxfattribs={"layer": "OUTLINE"},
            )
            modelspace.add_circle(
                (center, sign * support["hole_offset"]),
                fasteners["nut_bore"] / 2.0,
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
            _SIDE_Y - machine_base["thickness"],
            fasteners["shank_diameter"],
            fasteners["length"],
            "OUTLINE",
        )
        _rect(
            modelspace,
            center - fasteners["nut_diameter"] / 2.0,
            _SIDE_Y + support["base_thickness"],
            fasteners["nut_diameter"],
            fasteners["nut_thickness"],
            "OUTLINE",
        )

    for x_pos, y_pos in bench["positions"]:
        modelspace.add_circle(
            (x_pos, y_pos),
            bench["hole_diameter"] / 2.0,
            dxfattribs={"layer": "HOLES"},
        )
        modelspace.add_circle(
            (x_pos, y_pos),
            bench["shank_diameter"] / 2.0,
            dxfattribs={"layer": "HOLES"},
        )
        modelspace.add_circle(
            (x_pos, y_pos),
            bench["nut_diameter"] / 2.0,
            dxfattribs={"layer": "OUTLINE"},
        )
        modelspace.add_circle(
            (x_pos, y_pos),
            bench["nut_bore"] / 2.0,
            dxfattribs={"layer": "HOLES"},
        )
        _rect(
            modelspace,
            x_pos - bench["shank_diameter"] / 2.0,
            _SIDE_Y - machine_base["thickness"],
            bench["shank_diameter"],
            bench["length"],
            "OUTLINE",
        )
        _rect(
            modelspace,
            x_pos - bench["nut_diameter"] / 2.0,
            _SIDE_Y,
            bench["nut_diameter"],
            bench["nut_thickness"],
            "OUTLINE",
        )
        end_x = _END_X + y_pos + support["base_length"] / 2.0
        _rect(
            modelspace,
            end_x - bench["shank_diameter"] / 2.0,
            -machine_base["thickness"],
            bench["shank_diameter"],
            bench["length"],
            "OUTLINE",
        )
        _rect(
            modelspace,
            end_x - bench["nut_diameter"] / 2.0,
            0.0,
            bench["nut_diameter"],
            bench["nut_thickness"],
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

    pulley = model["pulley"]
    hub_x = pulley["inboard"] - pulley["hub_length"]
    _rect(
        modelspace,
        hub_x,
        -pulley["hub_diameter"] / 2.0,
        pulley["hub_length"],
        pulley["hub_diameter"],
        "OUTLINE",
    )
    _rect(
        modelspace,
        hub_x,
        _SIDE_Y + support["bore_axis_height"] - pulley["hub_diameter"] / 2.0,
        pulley["hub_length"],
        pulley["hub_diameter"],
        "OUTLINE",
    )

    modelspace.add_lwpolyline(
        _shaft_profile(model["segments"], support["bore_axis_height"], _SIDE_Y, model["chamfer"]),
        close=True,
        dxfattribs={"layer": "OUTLINE"},
    )

    _rect(modelspace, _END_X, 0.0, support["base_length"], support["base_thickness"], "OUTLINE")
    _rect(
        modelspace,
        _END_X,
        -machine_base["thickness"],
        support["base_length"],
        machine_base["thickness"],
        "OUTLINE",
    )
    web_x = _END_X + (support["base_length"] - support["web_width"]) / 2.0
    _rect(modelspace, web_x, 0.0, support["web_width"], support["bore_axis_height"], "OUTLINE")
    boss_center = (_END_X + support["base_length"] / 2.0, support["bore_axis_height"])
    modelspace.add_arc(boss_center, support["boss_radius"], 0.0, 180.0, dxfattribs={"layer": "OUTLINE"})
    modelspace.add_circle(
        boss_center,
        support["bore_diameter"] / 2.0,
        dxfattribs={"layer": "HOLES"},
    )
    modelspace.add_circle(
        boss_center,
        model["pulley"]["hub_diameter"] / 2.0,
        dxfattribs={"layer": "OUTLINE"},
    )
    modelspace.add_circle(
        boss_center,
        model["pulley"]["bore"] / 2.0,
        dxfattribs={"layer": "HOLES"},
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(output_path)
    return output_path


def _marked_hole(owner: dict[str, Any], hole_diameter: float, label: str) -> dict[str, Any] | None:
    """ISO 273 applies only when the hole is marked. The shaft bore is not."""
    raw = owner.get("hole_clearance")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"{label}.hole_clearance must be a mapping")
    nominal = raw.get("nominal")
    series = raw.get("series")
    if not isinstance(nominal, str) or not nominal:
        raise ValueError(f"{label}.hole_clearance.nominal must be a string such as 'M8'")
    if not isinstance(series, str) or not series:
        raise ValueError(f"{label}.hole_clearance.series must be fine, medium, or coarse")
    expected = clearance_diameter_mm(nominal, series)
    if abs(hole_diameter - expected) > 1e-9:
        raise ValueError(
            f"{label} hole is marked {nominal} {series}. "
            f"ISO 273 gives {expected:.4f} mm and the spec diameter is {hole_diameter:.4f} mm. "
            "ISO 273 is not applied to an unmarked hole, and it is not applied to the bore."
        )
    return {"nominal": nominal, "series": series, "diameter": expected}


def _machine_base(raw: Any, support: dict[str, float], placements: list[float]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("shaft_in_pillow_blocks.machine_base must be a mapping")
    label = "machine_base"
    length = require_positive(require_number(raw, "length", label), "machine_base.length")
    width = require_positive(require_number(raw, "width", label), "machine_base.width")
    thickness = require_positive(require_number(raw, "thickness", label), "machine_base.thickness")
    hole_diameter = require_positive(
        require_number(raw, "hole_diameter", label), "machine_base.hole_diameter"
    )
    span = (max(placements) + support["base_width"] / 2.0) - (min(placements) - support["base_width"] / 2.0)
    if abs(length - span) > 1e-9:
        raise ValueError(
            f"machine base length {length:.4f} mm does not span both pillow blocks "
            f"({span:.4f} mm). The base sets the support spacing."
        )
    if abs(width - support["base_length"]) > 1e-9:
        raise ValueError(
            f"machine base width {width:.4f} mm does not cover the pillow-block bases "
            f"({support['base_length']:.4f} mm)"
        )
    if abs(hole_diameter - support["hole_diameter"]) > 1e-9:
        raise ValueError(
            "machine base holes must match the pillow-block mounting holes so one shank "
            "passes through both"
        )
    hole_reach = support["hole_offset"] + hole_diameter / 2.0
    if hole_reach >= width / 2.0:
        raise ValueError("machine-base hole does not fit in the plate")
    return {
        "length": length,
        "width": width,
        "thickness": thickness,
        "hole_diameter": hole_diameter,
        "hole_clearance": _marked_hole(raw, hole_diameter, label),
    }


def _fastener_spec(raw: Any, support: dict[str, float], machine_base: dict[str, Any]) -> dict[str, float]:
    if not isinstance(raw, dict):
        raise ValueError("shaft_in_pillow_blocks.fasteners must be a mapping")
    if raw.get("helix") or raw.get("thread") or raw.get("bearing"):
        raise ValueError(
            "fasteners set a helix, a thread, or a bearing. A fastener solid is a plain "
            "cylinder. A thread helix is not cut, and a bearing is not added."
        )
    kind = raw.get("kind", "through")
    if kind != "through":
        raise ValueError(
            f"fastener kind {kind!r} cannot be built. A thread helix is not cut. "
            "The shank is one plain cylinder through the machine base and the pillow block."
        )
    shank = require_positive(require_number(raw, "shank_diameter", "fasteners"), "fasteners.shank_diameter")
    length = require_positive(require_number(raw, "length", "fasteners"), "fasteners.length")
    nut_diameter = require_positive(require_number(raw, "nut_diameter", "fasteners"), "fasteners.nut_diameter")
    nut_thickness = require_positive(require_number(raw, "nut_thickness", "fasteners"), "fasteners.nut_thickness")
    nut_bore = require_positive(require_number(raw, "nut_bore", "fasteners"), "fasteners.nut_bore")
    if shank >= support["hole_diameter"]:
        raise ValueError("fastener shank must be smaller than the mounting hole")
    if nut_bore <= shank:
        raise ValueError(
            f"nut bore {nut_bore:.4f} mm is not larger than the shank {shank:.4f} mm. "
            "A thread helix is not cut. The nut is a plain cylinder with a plain bore."
        )
    if nut_bore >= support["hole_diameter"]:
        raise ValueError("nut bore must be smaller than the mounting hole so the nut sits on the face")
    if nut_diameter <= support["hole_diameter"]:
        raise ValueError("nut must be larger than the mounting hole")
    edge = support["base_length"] / 2.0 - support["hole_offset"]
    if nut_diameter / 2.0 > edge + 1e-9:
        raise ValueError("nut does not fit on the pillow-block base")
    web_gap = support["hole_offset"] - support["web_width"] / 2.0
    if nut_diameter / 2.0 > web_gap + 1e-9:
        raise ValueError("nut intersects the pillow-block web")
    grip = machine_base["thickness"] + support["base_thickness"]
    required = grip + nut_thickness
    if length + 1e-9 < required:
        raise ValueError(
            f"fastener length {length:.4f} mm is shorter than the grip {grip:.4f} mm "
            f"plus the nut {nut_thickness:.4f} mm. "
            "The grip is the machine base plus one pillow-block base."
        )
    return {
        "shank_diameter": shank,
        "length": length,
        "nut_diameter": nut_diameter,
        "nut_thickness": nut_thickness,
        "nut_bore": nut_bore,
    }


def _bench_spec(
    raw: Any,
    support: dict[str, float],
    placements: list[float],
    machine_base: dict[str, Any],
) -> dict[str, Any]:
    """Four clearance holes in the plate, outside both pillow-block footprints."""
    if not isinstance(raw, dict):
        raise ValueError("shaft_in_pillow_blocks.bench must be a mapping")
    if raw.get("helix") or raw.get("thread") or raw.get("bearing"):
        raise ValueError(
            "bench fasteners set a helix, a thread, or a bearing. A fastener solid is a plain "
            "cylinder. A thread helix is not cut, and a bearing is not added."
        )
    if "hole_clearance" not in raw:
        raise ValueError(
            "bench holes must be marked as clearance. ISO 273 is applied only to a marked hole."
        )
    label = "bench"
    hole_diameter = require_positive(require_number(raw, "hole_diameter", label), "bench.hole_diameter")
    along = require_positive(
        require_number(raw, "along_from_gap_center", label), "bench.along_from_gap_center"
    )
    across = require_positive(
        require_number(raw, "across_from_center", label), "bench.across_from_center"
    )
    shank = require_positive(require_number(raw, "shank_diameter", label), "bench.shank_diameter")
    length = require_positive(require_number(raw, "length", label), "bench.length")
    nut_diameter = require_positive(require_number(raw, "nut_diameter", label), "bench.nut_diameter")
    nut_thickness = require_positive(require_number(raw, "nut_thickness", label), "bench.nut_thickness")
    nut_bore = require_positive(require_number(raw, "nut_bore", label), "bench.nut_bore")
    marked = _marked_hole(raw, hole_diameter, label)
    if shank >= hole_diameter:
        raise ValueError("bench shank must be smaller than the clearance hole")
    if nut_bore <= shank:
        raise ValueError(
            f"bench nut bore {nut_bore:.4f} mm is not larger than the shank {shank:.4f} mm. "
            "A thread helix is not cut. The nut is a plain cylinder with a plain bore."
        )
    if nut_bore >= hole_diameter:
        raise ValueError("bench nut bore must be smaller than the clearance hole so the nut sits on the plate")
    if nut_diameter <= hole_diameter:
        raise ValueError("bench nut must be larger than the clearance hole")
    stack = machine_base["thickness"] + nut_thickness
    if length <= stack + 1e-9:
        raise ValueError(
            f"bench shank length {length:.4f} mm is not longer than the plate "
            f"{machine_base['thickness']:.4f} mm plus the nut {nut_thickness:.4f} mm. "
            "The bench bolt passes through the plate only."
        )
    x_mid = (min(placements) + max(placements)) / 2.0
    x_half = machine_base["length"] / 2.0
    y_half = machine_base["width"] / 2.0
    positions = [
        (x_mid + x_sign * along, y_sign * across) for x_sign in (-1.0, 1.0) for y_sign in (-1.0, 1.0)
    ]
    hole_radius = hole_diameter / 2.0
    nut_radius = nut_diameter / 2.0
    footprints = [
        (
            center - support["base_width"] / 2.0,
            -support["base_length"] / 2.0,
            center + support["base_width"] / 2.0,
            support["base_length"] / 2.0,
        )
        for center in placements
    ]
    mount_holes = [
        (center, sign * support["hole_offset"]) for center in placements for sign in (-1.0, 1.0)
    ]
    plate = (x_mid - x_half, -y_half, x_mid + x_half, y_half)
    for x_pos, y_pos in positions:
        if not _disk_inside(x_pos, y_pos, hole_radius, plate):
            raise ValueError("bench hole does not fit in the machine base")
        if not _disk_inside(x_pos, y_pos, nut_radius, plate):
            raise ValueError("bench nut does not fit on the machine base")
        for footprint in footprints:
            if not _disk_outside(x_pos, y_pos, hole_radius, footprint):
                raise ValueError(
                    f"bench hole at ({x_pos:.4f}, {y_pos:.4f}) is not outside the pillow-block footprints"
                )
            if not _disk_outside(x_pos, y_pos, nut_radius, footprint):
                raise ValueError("bench nut intersects a pillow-block footprint")
        for mount_x, mount_y in mount_holes:
            separation = math.hypot(x_pos - mount_x, y_pos - mount_y)
            if separation <= hole_radius + support["hole_diameter"] / 2.0 + 1e-9:
                raise ValueError("bench hole intersects a block mounting hole")
    for index, (x_pos, y_pos) in enumerate(positions):
        for other_x, other_y in positions[index + 1 :]:
            if math.hypot(x_pos - other_x, y_pos - other_y) <= hole_diameter + 1e-9:
                raise ValueError("bench holes intersect each other")
    return {
        "hole_diameter": hole_diameter,
        "hole_clearance": marked,
        "positions": positions,
        "shank_diameter": shank,
        "length": length,
        "nut_diameter": nut_diameter,
        "nut_thickness": nut_thickness,
        "nut_bore": nut_bore,
    }


def _pulley_spec(
    raw: Any,
    segments: list[dict[str, float]],
    support: dict[str, float],
    placements: list[float],
    chamfer: float,
) -> dict[str, float]:
    """Plain hub on the long end. The groove, the flanges, and a keyway are not cut."""
    if not isinstance(raw, dict):
        raise ValueError("shaft_in_pillow_blocks.pulley must be a mapping")
    if raw.get("helix") or raw.get("thread") or raw.get("bearing") or raw.get("keyway"):
        raise ValueError(
            "pulley sets a helix, a thread, a bearing, or a keyway. The hub is a plain "
            "cylinder. A thread helix is not cut, and a bearing is not added."
        )
    label = "pulley"
    bore = require_positive(require_number(raw, "bore", label), "pulley.bore")
    hub_diameter = require_positive(require_number(raw, "hub_diameter", label), "pulley.hub_diameter")
    hub_length = require_positive(require_number(raw, "hub_length", label), "pulley.hub_length")
    clear = require_number(raw, "clear_of_block", label)
    journal = segments[0]["diameter"]
    if bore + 1e-9 < journal:
        raise ValueError(
            f"pulley bore {bore:.4f} mm is smaller than the shaft end {journal:.4f} mm. "
            "The bore does not fit the protruding shaft."
        )
    if hub_diameter <= bore:
        raise ValueError("pulley hub must be larger than the bore")
    if clear < 0.0:
        raise ValueError("pulley enters the pillow block")
    outer = min(placements) - support["base_width"] / 2.0
    inboard = outer - clear
    if inboard <= chamfer:
        raise ValueError("pulley does not sit on the protruding shaft end")
    return {
        "bore": bore,
        "hub_diameter": hub_diameter,
        "hub_length": hub_length,
        "clear_of_block": clear,
        "inboard": inboard,
    }


def _disk_inside(
    x_pos: float, y_pos: float, radius: float, rect: tuple[float, float, float, float]
) -> bool:
    xmin, ymin, xmax, ymax = rect
    return xmin + radius <= x_pos <= xmax - radius and ymin + radius <= y_pos <= ymax - radius


def _disk_outside(
    x_pos: float, y_pos: float, radius: float, rect: tuple[float, float, float, float]
) -> bool:
    xmin, ymin, xmax, ymax = rect
    nearest_x = min(max(x_pos, xmin), xmax)
    nearest_y = min(max(y_pos, ymin), ymax)
    return math.hypot(x_pos - nearest_x, y_pos - nearest_y) > radius + 1e-9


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


def _base_plate(model: dict[str, Any], box, cylinder, pos):
    support = model["support"]
    machine_base = model["machine_base"]
    x_center = (min(model["placements"]) + max(model["placements"])) / 2.0
    part = pos(x_center, 0, -machine_base["thickness"] / 2.0) * box(
        machine_base["length"], machine_base["width"], machine_base["thickness"]
    )
    cutter = machine_base["thickness"] + 4.0
    for center in model["placements"]:
        for sign in (-1.0, 1.0):
            part = part - pos(
                center, sign * support["hole_offset"], -machine_base["thickness"] / 2.0
            ) * cylinder(machine_base["hole_diameter"] / 2.0, cutter)
    bench = model["bench"]
    for x_pos, y_pos in bench["positions"]:
        part = part - pos(x_pos, y_pos, -machine_base["thickness"] / 2.0) * cylinder(
            bench["hole_diameter"] / 2.0, cutter
        )
    return single_solid(part, "machine base")


def _shanks(model: dict[str, Any], cylinder, pos) -> list:
    support = model["support"]
    fasteners = model["fasteners"]
    machine_base = model["machine_base"]
    solids = []
    index = 1
    z_center = -machine_base["thickness"] + fasteners["length"] / 2.0
    for center in model["placements"]:
        for sign in (-1.0, 1.0):
            solid = pos(center, sign * support["hole_offset"], z_center) * cylinder(
                fasteners["shank_diameter"] / 2.0, fasteners["length"]
            )
            solids.append(_paint(single_solid(solid, "fastener"), f"fastener-{index}", "#243140"))
            index += 1
    return solids


def _nuts(model: dict[str, Any], cylinder, pos) -> list:
    support = model["support"]
    fasteners = model["fasteners"]
    solids = []
    index = 1
    z_center = support["base_thickness"] + fasteners["nut_thickness"] / 2.0
    cutter = fasteners["nut_thickness"] + 4.0
    for center in model["placements"]:
        for sign in (-1.0, 1.0):
            place = pos(center, sign * support["hole_offset"], z_center)
            body = place * cylinder(fasteners["nut_diameter"] / 2.0, fasteners["nut_thickness"])
            bore = place * cylinder(fasteners["nut_bore"] / 2.0, cutter)
            solids.append(_paint(single_solid(body - bore, "nut"), f"nut-{index}", "#d08a2a"))
            index += 1
    return solids


def _bench_shanks(model: dict[str, Any], cylinder, pos) -> list:
    bench = model["bench"]
    machine_base = model["machine_base"]
    solids = []
    z_center = -machine_base["thickness"] + bench["length"] / 2.0
    for index, (x_pos, y_pos) in enumerate(bench["positions"], start=1):
        solid = pos(x_pos, y_pos, z_center) * cylinder(bench["shank_diameter"] / 2.0, bench["length"])
        solids.append(_paint(single_solid(solid, "bench-fastener"), f"bench-fastener-{index}", "#243140"))
    return solids


def _bench_nuts(model: dict[str, Any], cylinder, pos) -> list:
    bench = model["bench"]
    solids = []
    z_center = bench["nut_thickness"] / 2.0
    cutter = bench["nut_thickness"] + 4.0
    for index, (x_pos, y_pos) in enumerate(bench["positions"], start=1):
        place = pos(x_pos, y_pos, z_center)
        body = place * cylinder(bench["nut_diameter"] / 2.0, bench["nut_thickness"])
        bore = place * cylinder(bench["nut_bore"] / 2.0, cutter)
        solids.append(_paint(single_solid(body - bore, "bench-nut"), f"bench-nut-{index}", "#d08a2a"))
    return solids


def _pulley(model: dict[str, Any], cylinder, pos, rot):
    pulley = model["pulley"]
    height = model["support"]["bore_axis_height"]
    length = pulley["hub_length"]
    center_x = pulley["inboard"] - length / 2.0
    place = pos(center_x, 0, height) * rot(0, 90, 0)
    body = place * cylinder(pulley["hub_diameter"] / 2.0, length)
    bore = place * cylinder(pulley["bore"] / 2.0, length + 4.0)
    return single_solid(body - bore, "pulley")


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
