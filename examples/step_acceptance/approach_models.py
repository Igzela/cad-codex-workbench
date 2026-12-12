"""Export cover variants in a separate CadQuery or headless FreeCAD environment."""

import argparse
from pathlib import Path


def cadquery_model(radius, path):
    import cadquery as cq

    base = cq.Workplane("XY").box(20, 20, 10, centered=False)
    socket = base.faces(">Z").workplane(centerOption="CenterOfMass").hole(6, 6)
    rib = cq.Workplane("XY", origin=(0, 0, 10)).box(3, 20, 10, centered=False)
    plate = cq.Workplane("XY", origin=(0, 0, 20)).box(20, 20, 3, centered=False)
    cover = plate.faces(">Z").workplane(centerOption="CenterOfMass").hole(2 * radius)
    cq.exporters.export(socket.union(rib).union(cover), str(path))


def freecad_model(radius, path):
    from FreeCAD import Vector
    from Part import makeBox, makeCylinder

    socket = makeBox(20, 20, 10).cut(makeCylinder(3, 8, Vector(10, 10, 4)))
    rib = makeBox(3, 20, 10, Vector(0, 0, 10))
    cover = makeBox(20, 20, 3, Vector(0, 0, 20)).cut(makeCylinder(radius, 5, Vector(10, 10, 19)))
    socket.fuse(rib).fuse(cover).removeSplitter().exportStep(str(path))


if __name__ == "__main__":
    exporters = {"cadquery": cadquery_model, "freecad": freecad_model}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=exporters)
    parser.add_argument("output", type=Path, help="fresh directory for three STEP exports")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    for diameter in (2, 5, 10):
        exporters[args.backend](diameter / 2, args.output / f"{args.backend}_cover_{diameter}.step")
