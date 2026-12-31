"""Generate a tube bundle, then check the actual STEP before publishing it."""

import argparse
from copy import deepcopy
import csv
import json
from math import acos, hypot, isfinite, pi, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory

from validators.common.step_faces import cylindrical_faces
from .layout import SAMPLE, audit, cut_height, read_spec, sites


def build(p, rows):
    from build123d import Compound, Location, Plane, Solid

    audit(p, rows)
    parts = []

    def cylinder(r, h, x=0, y=0, z=0):
        return Solid.make_cylinder(r, h, Plane(origin=(x, y, z)))

    def place(master, name, x, y, z):
        instance = deepcopy(master).moved(Location((x, y, z)))
        instance.label = name
        parts.append(instance)

    def plate(kind, side=0):
        radius = p[kind + "_od"] / 2
        h = p[kind + "_thickness"]
        body = cylinder(radius, h)
        if side:
            lo = cut_height(p) if side == 1 else -radius - 1
            hi = radius + 1 if side == 1 else -cut_height(p)
            block = Solid.make_box(2 * radius + 2, hi - lo, h + 2,
                                   Plane(origin=(-radius - 1, lo, -1)))
            body = body.cut(block)
        tools = [
            cylinder(p[kind + "_hole"] / 2, h + 2, x, y, -1)
            for _, _, x, y in rows if not side or side * y < cut_height(p)
        ]
        return body.cut(*tools)

    length = p["length"]
    r = p["od"] / 2
    tube = cylinder(r, length).cut(cylinder(r - p["wall"], length + 2, z=-1))
    for key, _, x, y in rows:
        place(tube, "tube_" + key, x, y, 0)
    sheet = plate("sheet")
    place(sheet, "sheet_front", 0, 0, 0)
    place(sheet, "sheet_rear", 0, 0, length - p["sheet_thickness"])
    masters = {}
    first = (length - (p["baffles"] - 1) * p["spacing"] - p["baffle_thickness"]) / 2
    for k in range(p["baffles"]):
        side = 1 if k % 2 == 0 else -1
        if side not in masters:
            masters[side] = plate("baffle", side)
        place(masters[side], f"baffle_{k:02}", 0, 0, first + k * p["spacing"])
    return Compound(label="four_pass_candidate", children=parts)


def verify(p, rows, shape):
    """Product identity, axial extents, analytical volumes and one-to-one cylinder matching."""
    audit(p, rows)
    children = list(shape.children)
    actual = {s.label: s for s in children}
    expected = {"sheet_front", "sheet_rear"}
    expected.update("tube_" + item[0] for item in rows)
    expected.update(f"baffle_{k:02}" for k in range(p["baffles"]))
    if set(actual) != expected or len(children) != len(expected):
        raise ValueError("STEP product set")
    tol = 0.02

    def inspect(name, low, height, volume, cylinders):
        body = actual[name]
        if len(body.solids()) != 1 or not body.is_valid:
            raise ValueError(f"{name}: invalid solid")
        if not isfinite(body.volume) or abs(body.volume - volume) > max(0.5, volume * 1e-7):
            raise ValueError(f"{name}: volume")
        faces = cylindrical_faces(body)
        if len(faces) != len(cylinders):
            raise ValueError(f"{name}: cylinder count")
        for x, y, radius in cylinders:
            for i, f in enumerate(faces):
                a, b, _ = f["position"]
                z0, z1 = f["z_span"]
                dx, dy, dz = f["direction"]
                if (hypot(dx, dy) < 1e-8 and abs(abs(dz) - 1) < 1e-8
                        and hypot(a - x, b - y) <= tol
                        and abs(f["radius"] - radius) <= tol
                        and abs(z0 - low) <= tol and abs(z1 - low - height) <= tol):
                    faces.pop(i)
                    break
            else:
                raise ValueError(f"{name}: missing cylinder at {x:g},{y:g} r={radius:g}")

    length = p["length"]
    ro = p["od"] / 2
    ri = ro - p["wall"]
    for key, _, x, y in rows:
        inspect("tube_" + key, 0, length, pi * length * (ro**2 - ri**2),
                [(x, y, ro), (x, y, ri)])
    t = p["sheet_thickness"]
    r = p["sheet_od"] / 2
    hole = p["sheet_hole"] / 2
    for name, z in (("sheet_front", 0), ("sheet_rear", length - t)):
        inspect(name, z, t, pi * t * (r**2 - len(rows) * hole**2),
                [(0, 0, r)] + [(x, y, hole) for _, _, x, y in rows])
    r = p["baffle_od"] / 2
    h = p["baffle_thickness"]
    hole = p["baffle_hole"] / 2
    line = r * (1 - 2 * p["cut_fraction"])
    area = pi * r**2 - (r**2 * acos(line / r) - line * sqrt(r**2 - line**2))
    for k in range(p["baffles"]):
        name = f"baffle_{k:02}"
        mid = length / 2 + (k - (p["baffles"] - 1) / 2) * p["spacing"]
        upper = k % 2 == 0
        bound = actual[name].bounding_box()
        if not (abs(bound.min.Y - (-r if upper else -line)) <= tol
                and abs(bound.max.Y - (line if upper else r)) <= tol):
            raise ValueError(f"{name}: cut orientation")
        holes = [(x, y, hole) for _, _, x, y in rows
                 if (y if upper else -y) + hole <= line]
        # The circular rim can be split by the cylindrical surface seam.
        rims = [f for f in cylindrical_faces(actual[name]) if abs(f["radius"] - r) <= tol]
        if not rims:
            raise ValueError(f"{name}: no rim")
        inspect(name, mid - h / 2, h, h * (area - len(holes) * pi * hole**2),
                [(0, 0, r)] * len(rims) + holes)
    return {"products": len(children), "tube_count": len(rows), "tolerance_mm": tol}


def generate(p, destination):
    from build123d import Unit, export_step, import_step

    rows = sites(p)
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    with TemporaryDirectory(dir=target.parent) as temp:
        out = Path(temp) / "bundle"
        out.mkdir()
        step = out / "candidate.step"
        export_step(build(p, rows), step, unit=Unit.MM, timestamp="2026-12-31T00:00:00")
        report = verify(p, rows, import_step(step))
        with (out / "candidate.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(("site", "pass", "x_mm", "y_mm"))
            writer.writerows(rows)
        (out / "check.json").write_text(
            json.dumps({"scope": "candidate only", "spec": p, **report}, indent=2) + "\n",
            encoding="utf-8",
        )
        out.rename(target)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, default=SAMPLE)
    parser.add_argument("--out", type=Path, default=Path("outputs/bem_four_pass"))
    args = parser.parse_args()
    print(generate(read_spec(args.spec), args.out))
