from pathlib import Path
import math
import sys

import ezdxf


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from autocad.scripts.profiles import (
    write_bracket_leg_dxf,
    write_circular_plate_dxf,
    write_rectangular_plate_dxf,
)
from validators.common.spec_loader import load_spec, part_family


SPEC_PATH = REPO_ROOT / "specs/examples/housing_v1.yaml"
OUTPUT_PATH = REPO_ROOT / "outputs/housing_v1.dxf"


def add_rounded_rectangle(modelspace, width: float, height: float, radius: float, layer: str) -> None:
    """One closed LWPOLYLINE. Corner bulges are quarter circles."""
    radius = min(radius, width / 2, height / 2)
    if radius <= 0:
        points = [(0.0, 0.0, 0.0), (width, 0.0, 0.0), (width, height, 0.0), (0.0, height, 0.0)]
    else:
        bulge = math.tan(math.pi / 8.0)
        points = [
            (radius, 0.0, 0.0),
            (width - radius, 0.0, bulge),
            (width, radius, 0.0),
            (width, height - radius, bulge),
            (width - radius, height, 0.0),
            (radius, height, bulge),
            (0.0, height - radius, 0.0),
            (0.0, radius, bulge),
        ]
    modelspace.add_lwpolyline(points, format="xyb", close=True, dxfattribs={"layer": layer})


def generate_dxf(spec_path: Path = SPEC_PATH, output_path: Path = OUTPUT_PATH) -> Path:
    spec = load_spec(spec_path)
    family = part_family(spec)
    if family == "kerosene_cooler":
        from autocad.scripts.cooler_drawing import write_cooler_dxf
        return write_cooler_dxf(spec, output_path)
    if family == "circular_plate":
        return write_circular_plate_dxf(spec, output_path)
    if family == "rectangular_plate":
        return write_rectangular_plate_dxf(spec, output_path)
    if family == "inside_corner_bracket":
        return write_bracket_leg_dxf(spec, output_path)
    if family == "shaft_in_pillow_blocks":
        from cadquery.scripts.shaft_in_pillow_blocks import write_shaft_in_pillow_blocks_dxf

        return write_shaft_in_pillow_blocks_dxf(spec, output_path)
    if family != "enclosure":
        raise ValueError(f"part family {family!r} has no DXF output")
    return _write_enclosure_dxf(spec, output_path)


def _write_enclosure_dxf(spec: dict, output_path: Path) -> Path:
    enclosure = spec["enclosure"]
    pcb = spec["pcb"]

    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM

    for layer in ["OUTLINE", "WALL", "HOLES", "PCB", "STANDOFFS"]:
        doc.layers.add(layer)

    msp = doc.modelspace()
    width = float(enclosure["outer_width"])
    height = float(enclosure["outer_height"])
    wall = float(enclosure["wall_thickness"])
    corner_radius = float(enclosure["corner_radius"])

    add_rounded_rectangle(msp, width, height, corner_radius, "OUTLINE")
    add_rounded_rectangle(msp, width - 2 * wall, height - 2 * wall, corner_radius - wall, "WALL")

    # Move the inner wall loop inside the outer origin after creating it around (0, 0).
    for entity in list(msp):
        if entity.dxf.layer != "WALL":
            continue
        entity.translate(wall, wall, 0)

    for hole in spec["cable_gland_holes"]:
        center = tuple(float(value) for value in hole["center"])
        radius = float(hole["diameter"]) / 2
        msp.add_circle(center, radius, dxfattribs={"layer": "HOLES"})

    pcb_origin = tuple(float(value) for value in pcb["origin"])
    pcb_width, pcb_height = (float(value) for value in pcb["size"])
    pcb_points = [
        pcb_origin,
        (pcb_origin[0] + pcb_width, pcb_origin[1]),
        (pcb_origin[0] + pcb_width, pcb_origin[1] + pcb_height),
        (pcb_origin[0], pcb_origin[1] + pcb_height),
    ]
    msp.add_lwpolyline(pcb_points, close=True, dxfattribs={"layer": "PCB"})

    standoffs = pcb["standoffs"]
    standoff_radius = float(standoffs["diameter"]) / 2
    pilot_radius = float(standoffs["hole_diameter"]) / 2
    for position in standoffs["positions"]:
        center = tuple(float(value) for value in position)
        msp.add_circle(center, standoff_radius, dxfattribs={"layer": "STANDOFFS"})
        msp.add_circle(center, pilot_radius, dxfattribs={"layer": "HOLES"})

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(output_path)
    return output_path


if __name__ == "__main__":
    generated = generate_dxf()
    print(f"Generated {generated.relative_to(REPO_ROOT)}")
