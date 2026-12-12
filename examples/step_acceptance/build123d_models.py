"""Standalone build123d models and controlled defects for the acceptance examples."""

import argparse
from pathlib import Path

from build123d import Compound, Plane, Solid, export_step
from build123d.topology import SkipClean

VARIANTS = ("nominal", "wrong-diameter", "wrong-position", "oversize", "missing", "ambiguous", "chamfered")


def box(dx, dy, dz, origin=(0, 0, 0)):
    return Solid.make_box(dx, dy, dz, Plane(origin=origin))


def cylinder(radius, length, origin, axis=(0, 0, 1)):
    return Solid.make_cylinder(radius, length, Plane(origin=origin, z_dir=axis))


def clevis(variant):
    part = box(61 if variant == "oversize" else 60, 36, 8)
    part += box(40, 8, 22, (10, 0, 8))
    part += box(40, 8, 22, (10, 28, 8))
    part -= cylinder(5, 38, (30, -1, 20), (0, 1, 0))
    if variant != "missing":
        radius = 2.5 if variant == "wrong-diameter" else 3
        part -= cylinder(radius, 10, (5, 19 if variant == "wrong-position" else 18, -1))
    if variant == "ambiguous":
        part -= cylinder(2, 10, (5, 24, -1))
    if variant == "chamfered":
        part -= Solid.make_cone(4.5, 3, 1.5, Plane(origin=(5, 18, 0)))
    return part


def sensor_block():
    part = box(44, 30, 20)
    part -= box(10, 8, 8, (0, 22, 12))
    part -= cylinder(3.5, 13, (20, -1, 10), (0, 1, 0))
    part -= cylinder(2.5, 22, (34, 19, -1))
    return part


def split_block(radius=3, *, bottom_z=-2):
    """Keep the face divisions where two separately drilled halves meet."""
    with SkipClean():
        cutter = cylinder(radius, 10 - bottom_z, (10, 10, bottom_z))
        left = box(10, 20, 8) - cutter
        right = box(10, 20, 8, (10, 0, 0)) - cutter
        return left.fuse(right)


def shaft_clearance(shaft_offset_mm=0):
    bushing = box(20, 20, 8) - cylinder(5, 12, (10, 10, -2))
    shaft = cylinder(4, 14, (10 + shaft_offset_mm, 10, -3))
    return Compound(children=[bushing, shaft])


def counterbore_block():
    body = box(20, 20, 10) - cylinder(3, 12, (10, 10, -1))
    return body - cylinder(5, 6, (10, 10, 6))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=("clevis", "sensor_block", "split_block", "split_blind_block", "shaft_clearance", "counterbore_block"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--variant", choices=VARIANTS, default="nominal")
    parser.add_argument("--shaft-offset-mm", type=float)
    args = parser.parse_args()
    if args.model != "clevis" and args.variant != "nominal":
        parser.error("defect variants are available for the clevis")
    if args.shaft_offset_mm is not None and args.model != "shaft_clearance":
        parser.error("--shaft-offset-mm applies to shaft_clearance")
    if args.model == "clevis":
        part = clevis(args.variant)
    elif args.model == "counterbore_block":
        part = counterbore_block()
    elif args.model == "sensor_block":
        part = sensor_block()
    elif args.model == "split_blind_block":
        part = split_block(bottom_z=3)
    elif args.model == "split_block":
        part = split_block()
    else:
        part = shaft_clearance(args.shaft_offset_mm or 0)
    if not export_step(part, args.output):
        raise RuntimeError("STEP export failed")


if __name__ == "__main__":
    main()
