"""Author the contract fixtures with FreeCAD's headless Part API."""

import argparse
from pathlib import Path

from FreeCAD import Vector
from Part import makeBox, makeCylinder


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


def split_block():
    cutter = cylinder(3, 12, (10, 10, -2))
    left = box(10, 20, 8).cut(cutter)
    right = box(10, 20, 8, (10, 0, 0)).cut(cutter)
    return left.fuse(right)


def export_shaft_clearance(output, shaft_offset_mm):
    from FreeCAD import closeDocument, newDocument
    from Import import export

    bushing = box(20, 20, 8).cut(cylinder(5, 12, (10, 10, -2)))
    shaft = cylinder(4, 14, (10 + shaft_offset_mm, 10, -3))
    document = newDocument("ShaftClearance")
    try:
        parts = []
        for name, shape in (("Bushing", bushing), ("Shaft", shaft)):
            feature = document.addObject("Part::Feature", name)
            feature.Shape = shape
            parts.append(feature)
        document.recompute()
        export(parts, str(output))
    finally:
        closeDocument(document.Name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    models = {"clevis": clevis, "sensor_block": sensor_block, "split_block": split_block}
    parser.add_argument("model", choices=(*models, "shaft_clearance"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--move-mount", action="store_true", help="move the clevis mounting bore by 1 mm")
    parser.add_argument("--shaft-offset-mm", type=float)
    args = parser.parse_args()
    if args.move_mount and args.model != "clevis":
        parser.error("--move-mount applies to clevis")
    if args.shaft_offset_mm is not None and args.model != "shaft_clearance":
        parser.error("--shaft-offset-mm applies to shaft_clearance")
    if args.model == "shaft_clearance":
        export_shaft_clearance(args.output, args.shaft_offset_mm or 0)
    else:
        part = clevis(moved=True) if args.move_mount else models[args.model]()
        part.exportStep(str(args.output))


if __name__ == "__main__":
    main()
