"""Author the contract fixtures with FreeCAD's headless Part API."""

import argparse
import math
from pathlib import Path

from FreeCAD import Vector
from Part import makeBox, makeCone, makeCylinder


def box(dx, dy, dz, origin=(0, 0, 0)):
    return makeBox(dx, dy, dz, Vector(*origin))


def cylinder(radius, length, origin, axis=(0, 0, 1)):
    return makeCylinder(radius, length, Vector(*origin), Vector(*axis))


def clevis(moved=False):
    base = box(60, 36, 8)
    base = base.fuse(box(40, 8, 22, (10, 0, 8)))
    base = base.fuse(box(40, 8, 22, (10, 28, 8)))
    base = base.cut(cylinder(5, 38, (30, -1, 20), (0, 1, 0)))
    mounting_y = 19 if moved else 18
    return base.cut(cylinder(3, 10, (5, mounting_y, -1))).removeSplitter()


def sensor_block():
    body = box(44, 30, 20)
    body = body.cut(box(10, 8, 8, (0, 22, 12)))
    body = body.cut(cylinder(3.5, 13, (20, -1, 10), (0, 1, 0)))
    return body.cut(cylinder(2.5, 22, (34, 19, -1))).removeSplitter()


def split_block(bottom_z=-2):
    cutter = cylinder(3, 10 - bottom_z, (10, 10, bottom_z))
    left = box(10, 20, 8).cut(cutter)
    right = box(10, 20, 8, (10, 0, 0)).cut(cutter)
    return left.fuse(right)


def drilled_socket():
    start = (10, 9, 6)
    tip_depth = 3 / math.tan(math.radians(59))
    drill = cylinder(3, 7, start).fuse(makeCone(3, 0, tip_depth, Vector(*start), Vector(0, 0, -1)))
    return box(24, 20, 12).cut(drill)


def export_shaft_clearance(output, shaft_offset_mm):
    bushing = box(20, 20, 8).cut(cylinder(5, 12, (10, 10, -2)))
    shaft = cylinder(4, 14, (10 + shaft_offset_mm, 10, -3))
    export_pair(output, "ShaftClearance", (("Bushing", bushing), ("Shaft", shaft)))


def export_split_seat(output, lift_mm):
    from Part import Face, makePolygon

    points = [Vector(x, 0, z) for x, z in [
        (0, 5), (2, 5), (2, 7), (8, 7), (8, 5 + lift_mm), (10, 5 + lift_mm),
        (10, 10), (0, 10), (0, 5),
    ]]
    bridge = Face(makePolygon(points)).extrude(Vector(0, 10, 0))
    export_pair(output, "SplitSeat", (("Base", box(10, 10, 5)), ("Bridge", bridge)))


def export_pair(output, title, members):
    from FreeCAD import closeDocument, newDocument
    from Import import export

    document = newDocument(title)
    try:
        parts = []
        for name, shape in members:
            feature = document.addObject("Part::Feature", name)
            feature.Shape = shape
            parts.append(feature)
        document.recompute()
        export(parts, str(output))
    finally:
        closeDocument(document.Name)


def counterbore_block():
    body = box(20, 20, 10).cut(cylinder(3, 12, (10, 10, -1)))
    return body.cut(cylinder(5, 6, (10, 10, 6)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    models = {
        "counterbore_block": counterbore_block, "clevis": clevis, "sensor_block": sensor_block, "split_block": split_block,
        "split_blind_block": lambda: split_block(3), "drilled_socket": drilled_socket,
    }


    parser.add_argument("model", choices=(*models, "shaft_clearance", "split_seat"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--move-mount", action="store_true", help="move the clevis mounting bore by 1 mm")
    parser.add_argument("--shaft-offset-mm", type=float)
    parser.add_argument("--lift-mm", type=float, help="lift the right foot of split_seat")
    args = parser.parse_args()
    if args.lift_mm is not None and args.model != "split_seat":
        parser.error("--lift-mm applies to split_seat")
    if args.move_mount and args.model != "clevis":
        parser.error("--move-mount applies to clevis")
    if args.shaft_offset_mm is not None and args.model != "shaft_clearance":
        parser.error("--shaft-offset-mm applies to shaft_clearance")
    if args.model == "split_seat":
        export_split_seat(args.output, args.lift_mm or 0)
    elif args.model == "shaft_clearance":
        export_shaft_clearance(args.output, args.shaft_offset_mm or 0)
    else:
        part = clevis(moved=True) if args.move_mount else models[args.model]()
        part.exportStep(str(args.output))


if __name__ == "__main__":
    main()
