"""Independent construction of the alignment stop in each authoring environment."""
import argparse
from pathlib import Path


def build(path, x, bottom):
    from build123d import Solid, Plane, export_step
    part = Solid.make_box(60, 24, 12)
    part -= Solid.make_cylinder(3, 14, Plane(origin=(12, 12, -1)))
    part -= Solid.make_cylinder(5, 5, Plane(origin=(12, 12, 8)))
    part -= Solid.make_cylinder(3, 9, Plane(origin=(x, 12, -1 if bottom else 4)))
    if not export_step(part, path):
        raise RuntimeError("STEP export failed")


def cq_model(path, x, bottom):
    import cadquery as cq
    part = cq.Workplane("XY").box(60, 24, 12, centered=False)
    part = part.faces(">Z").workplane().pushPoints([(12, 12)]).cboreHole(6, 10, 4)
    pocket = cq.Workplane("XY", origin=(x, 12, 0 if bottom else 12)).circle(3).extrude(8 if bottom else -8)
    cq.exporters.export(part.cut(pocket), str(path))


def freecad(path, x, bottom):
    from FreeCAD import Vector
    import Part
    part = Part.makeBox(60, 24, 12)
    pilot = Part.makeCylinder(3, 12, Vector(12, 12, 0))
    recess = Part.makeCylinder(5, 4, Vector(12, 12, 12), Vector(0, 0, -1))
    socket = Part.makeCylinder(3, 8, Vector(x, 12, 0 if bottom else 4))
    part.cut(pilot.fuse(recess)).cut(socket).removeSplitter().exportStep(str(path))


if __name__ == "__main__":
    models = {"build123d": build, "cadquery": cq_model, "freecad": freecad}
    parser = argparse.ArgumentParser()
    parser.add_argument("backend", choices=models)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=False)
    for label, x, reverse in (("nominal", 48, False), ("shift", 48.15, False), ("reverse", 48, True)):
        models[args.backend](args.destination / (label + ".step"), x, reverse)
