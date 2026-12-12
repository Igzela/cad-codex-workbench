"""Build the acceptance examples with CadQuery 2.7.0 in its own environment."""

import argparse
from pathlib import Path

import cadquery as cq


def clevis():
    base = cq.Workplane("XY").box(60, 36, 8, centered=False)
    for y in (0, 28):
        ear = cq.Workplane("XY", origin=(10, y, 8)).box(40, 8, 22, centered=False)
        base = base.union(ear)
    # XZ's normal is -Y. Drill both ears from behind the clevis.
    base = base.cut(cq.Workplane("XZ", origin=(30, 37, 20)).circle(5).extrude(38))
    return base.cut(cq.Workplane("XY", origin=(5, 18, -1)).circle(3).extrude(10))


def sensor_block():
    body = cq.Workplane("XY").box(44, 30, 20, centered=False)
    relief = cq.Workplane("XY", origin=(0, 22, 12)).box(10, 8, 8, centered=False)
    body = body.cut(relief)
    body = body.cut(cq.Workplane("XZ", origin=(20, 12, 10)).circle(3.5).extrude(13))
    return body.cut(cq.Workplane("XY", origin=(34, 19, -1)).circle(2.5).extrude(22))


def split_block():
    cutter = cq.Workplane("XY", origin=(10, 10, -2)).circle(3).extrude(12)
    left = cq.Workplane("XY").box(10, 20, 8, centered=False).cut(cutter, clean=False)
    right = cq.Workplane("XY", origin=(10, 0, 0)).box(10, 20, 8, centered=False).cut(cutter, clean=False)
    return left.union(right, clean=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    models = {"clevis": clevis, "sensor_block": sensor_block, "split_block": split_block}
    parser.add_argument("model", choices=models)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    cq.exporters.export(models[args.model](), str(args.output), "STEP")


if __name__ == "__main__":
    main()
