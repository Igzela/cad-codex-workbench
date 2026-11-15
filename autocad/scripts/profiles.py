"""DXF drawings for the non-enclosure families.

Layers are OUTLINE and HOLES only. Units are millimetres. WALL, PCB, and
STANDOFFS are not created.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import ezdxf

from cadquery.scripts.circular_plate import parse_circular_plate
from cadquery.scripts.inside_corner_bracket import parse_inside_corner_bracket
from cadquery.scripts.rectangular_plate import parse_rectangular_plate


def write_circular_plate_dxf(spec: dict[str, Any], output_path: Path) -> Path:
    plate = parse_circular_plate(spec)
    doc = _new_drawing()
    modelspace = doc.modelspace()
    modelspace.add_circle(
        (0.0, 0.0),
        plate["outside_diameter"] / 2.0,
        dxfattribs={"layer": "OUTLINE"},
    )
    if plate["bore"] is not None:
        modelspace.add_circle((0.0, 0.0), plate["bore"] / 2.0, dxfattribs={"layer": "HOLES"})
    for hole in plate["holes"]:
        modelspace.add_circle(hole["center"], hole["diameter"] / 2.0, dxfattribs={"layer": "HOLES"})
    return _save(doc, output_path)


def write_rectangular_plate_dxf(spec: dict[str, Any], output_path: Path) -> Path:
    plate = parse_rectangular_plate(spec)
    doc = _new_drawing()
    modelspace = doc.modelspace()
    modelspace.add_lwpolyline(
        _rounded_rectangle_points(plate["width"], plate["height"], plate["corner_radius"]),
        format="xyb",
        close=True,
        dxfattribs={"layer": "OUTLINE"},
    )
    for hole in plate["holes"]:
        modelspace.add_circle(hole["center"], hole["diameter"] / 2.0, dxfattribs={"layer": "HOLES"})
    return _save(doc, output_path)


def write_bracket_leg_dxf(spec: dict[str, Any], output_path: Path) -> Path:
    """Plan of the leg that lies in XY: length along X, width along Y."""
    bracket = parse_inside_corner_bracket(spec)
    doc = _new_drawing()
    modelspace = doc.modelspace()
    leg = bracket["leg_length"]
    width = bracket["width"]
    modelspace.add_lwpolyline(
        [(0.0, 0.0, 0.0), (leg, 0.0, 0.0), (leg, width, 0.0), (0.0, width, 0.0)],
        format="xyb",
        close=True,
        dxfattribs={"layer": "OUTLINE"},
    )
    radius = bracket["hole_diameter"] / 2.0
    for station in bracket["hole_stations"]:
        modelspace.add_circle((station, bracket["side_offset"]), radius, dxfattribs={"layer": "HOLES"})
    return _save(doc, output_path)


def _rounded_rectangle_points(width: float, height: float, radius: float) -> list[tuple[float, float, float]]:
    """One closed LWPOLYLINE. Corner bulges are quarter circles."""
    if radius == 0:
        return [(0.0, 0.0, 0.0), (width, 0.0, 0.0), (width, height, 0.0), (0.0, height, 0.0)]
    bulge = math.tan(math.pi / 8.0)
    return [
        (radius, 0.0, 0.0),
        (width - radius, 0.0, bulge),
        (width, radius, 0.0),
        (width, height - radius, bulge),
        (width - radius, height, 0.0),
        (radius, height, bulge),
        (0.0, height - radius, 0.0),
        (0.0, radius, bulge),
    ]


def _new_drawing() -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    doc.layers.add("OUTLINE")
    doc.layers.add("HOLES")
    return doc


def _save(doc: ezdxf.document.Drawing, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(output_path)
    return output_path
