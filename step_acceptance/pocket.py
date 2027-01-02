"""Measure a blind rectangular or ring-and-tee recess directly in an exchanged STEP."""
import hashlib
import json
import math
from pathlib import Path
import sys

from build123d import GeomType, Vector
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface

from step_acceptance import plate
from step_acceptance.cli import write_report
from step_acceptance.plate import AXIS_SINE, MM, MM3, Mismatch, number, require
from step_acceptance.verify import StepGeometry


def parse(data):
    pocket = data.pop("pocket")
    spec = plate.parse(data)
    _, _, _, profile, height, holes, volume = spec
    depth = number(pocket["depth"])
    if pocket["side"] not in ("bottom", "top") or not 0 < depth < height:
        raise ValueError("invalid blind pocket side or depth")
    fields = set(pocket) - {"kind", "side", "depth"}
    if pocket["kind"] == "rectangle" and fields == {"bounds"}:
        a, b, c, d = map(number, pocket["bounds"])
        u, v = max(abs(a), abs(c)), max(abs(b), abs(d))
        inside = (math.hypot(u, v) < profile["diameter"] / 2 if "diameter" in profile
                  else u < profile["width"] / 2 and v < profile["height"] / 2)
        if not (a < c and b < d and inside):
            raise ValueError("invalid rectangle bounds")
        for u, v, dia in holes:
            if math.hypot(max(a - u, 0, u - c), max(b - v, 0, v - d)) <= dia / 2:
                raise ValueError("hole intersects rectangle")
        area = (c - a) * (d - b)
    elif pocket["kind"] == "ring_tee" and fields == {"inner", "outer", "half_width", "branch"}:
        r, outer, w = (number(pocket[k]) for k in ("inner", "outer", "half_width"))
        if not (0 < math.sqrt(2) * w < r < outer < min(profile.values()) / 2
                and pocket["branch"] in ("+x", "-x")):
            raise ValueError("invalid ring or branch")
        sign = 1 if pocket["branch"] == "+x" else -1
        for u, v, dia in holes:
            radius = math.hypot(u, v)
            if radius - dia / 2 > outer:
                continue
            if radius + dia / 2 >= r or abs(u) <= w + dia / 2 or (
                    sign * u > 0 and abs(v) <= w + dia / 2):
                raise ValueError("hole intersects ring or tee")
        # Integrate one half strip inside the inner disk. The two Y halves
        # overlap the X arm by one w-by-w square each.
        half = w * math.sqrt(r*r - w*w) + r*r * math.asin(w / r)
        area = math.pi * (outer**2 - r**2) + 3 * half - 2 * w*w
    else:
        raise ValueError("unsupported pocket contract")
    if not math.isfinite(volume - area * depth) or volume <= area * depth:
        raise ValueError("invalid residual volume")
    return spec, pocket, area


def rectangle(a, b, c, d):
    corners = [(a, b), (a, d), (c, d), (c, b)]
    return list(zip(corners, corners[1:] + corners[:1]))


def boundary(edges, pocket, xy):
    """Check a full boundary, including the two possible branches in local XY."""
    lines, arcs = [], []
    if pocket["kind"] == "rectangle":
        lines = rectangle(*pocket["bounds"])
    else:
        r, w = pocket["inner"], pocket["half_width"]
        s = 1 if pocket["branch"] == "+x" else -1
        q = math.sqrt(r*r - w*w)
        lines.append(((-s*w, -q), (-s*w, q)))
        for t in (1, -1):
            lines.extend([((s*w, t*w), (s*w, t*q)), ((s*w, t*w), (s*q, t*w))])
        # Arc intervals in reflected coordinates: the arm always points right.
        a = math.asin(w / r)
        arcs = [(pocket["outer"], 0, 2 * math.pi), (r, a, math.pi/2 - a),
                (r, math.pi/2 + a, 3*math.pi/2 - a), (r, 3*math.pi/2 + a, 2*math.pi - a)]
    intervals = [[] for _ in arcs]
    for edge in edges:
        start, end = xy(edge.position_at(0)), xy(edge.position_at(1))
        if edge.geom_type == GeomType.LINE:
            matches = [i for i, (u, v) in enumerate(lines)
                       if min(max(math.dist(start, u), math.dist(end, v)),
                              max(math.dist(start, v), math.dist(end, u))) <= MM]
            require(len(matches) == 1, "pocket: unexpected straight boundary or branch")
            lines.pop(matches[0])
        else:
            require(arcs and edge.geom_type == GeomType.CIRCLE
                    and math.hypot(*xy(edge.arc_center)) <= MM, "pocket: unexpected curve")
            # Unwrap around the midpoint so a periodic seam need not be a vertex.
            x, y = xy(edge.position_at(0.5))
            mid = math.atan2(y, s*x) % math.tau
            half = edge.length / (2 * edge.radius)
            choices = [i for i, (radius, a, b) in enumerate(arcs)
                       if abs(edge.radius - radius) <= MM and a <= mid <= b]
            require(len(choices) == 1, "pocket: incorrect arc location or radius")
            i = choices[0]
            lo, hi = mid - half, mid + half
            if i == 0 and edge.is_closed:
                require(abs(edge.length - math.tau * edge.radius) <= MM, "pocket: incomplete outer rim")
                intervals[i].append((0, math.tau))
            elif i == 0 and lo < 0:
                intervals[i].extend([(0, hi), (lo + math.tau, math.tau)])
            elif i == 0 and hi > math.tau:
                intervals[i].extend([(0, hi - math.tau), (lo, math.tau)])
            else:
                intervals[i].append((lo, hi))
    require(not lines, "pocket: incomplete straight boundary")
    for (radius, cursor, stop), spans in zip(arcs, intervals):
        for first, last in sorted(spans):
            require(abs(cursor - first) * radius <= MM, f"pocket: arc gap or overlap {cursor} to {first}")
            cursor = last
        require(abs(cursor - stop) * radius <= MM, "pocket: incomplete arc")


def measure(model, contract, report):
    spec, pocket, area = contract
    origin, x, z, profile, height, holes, volume = spec
    y = z.cross(x)
    side = int(pocket["side"] == "top")
    direction = 2 * side - 1
    depth = pocket["depth"]
    floor_z = side * height - direction * depth

    def xy(point):
        delta = point - origin
        return delta.dot(x), delta.dot(y)

    def level(point):
        return (point - origin).dot(z)

    report["integrity"] = model.validity
    require(model.validity["status"] == "PASS" and len(model.solids) == 1,
            "profile: expected a single valid solid and no free topology")
    solid = model.solids[0]
    shells = solid.shells()
    require(len(shells) == 1 and BRep_Tool.IsClosed_s(shells[0].wrapped),
            "profile: expected one closed shell")
    report.update(volume_mm3=model.volumes[0], expected_volume_mm3=volume - area * depth)
    caps = [set(), set()]
    floors, walls = [], []
    levels = [[], []]
    for face in solid.faces():
        if face.geom_type == GeomType.PLANE and face.normal_at().cross(z).length <= AXIS_SINE:
            h = level(face.position_at(0.5, 0.5))
            orientation = face.normal_at().dot(z)
            if abs(h - floor_z) <= MM and orientation * direction > 0:
                floors.append((face, h))
            else:
                index = int(orientation > 0)
                require(abs(h - index * height) <= MM, f"pocket: unexpected end plane at {h}")
                levels[index].append(h)
                caps[index].update(face.edges())
        else:
            walls.append(face)
    require(len(floors) == 1 and all(levels), "pocket: missing or split floor or end")
    floor, h = floors[0]
    require(len(floor.inner_wires()) == (3 if pocket["kind"] == "ring_tee" else 0),
            "pocket: wrong floor island count")
    report.update(depth_mm=abs(h - levels[side][0]), remaining_mm=abs(h - levels[1-side][0]),
                  thickness_mm=levels[1][0] - levels[0][0], floor_area_mm2=floor.area)
    require(all(abs(abs(top - bottom) - height) <= MM for top in levels[1] for bottom in levels[0])
            and all(abs(abs(h - value) - depth) <= MM for value in levels[side])
            and all(abs(abs(h - value) - (height-depth)) <= MM for value in levels[1-side]),
            "pocket: thickness, depth or remaining material mismatch")
    floor_edges = set(floor.edges())
    boundary(floor_edges, pocket, xy)
    mouth, external, matched = set(), [[], []], set()
    positions, sizes = [], []
    for wall in walls:
        edges = set(wall.edges())
        feet = edges & floor_edges
        ends = [edges & cap for cap in caps]
        if wall.geom_type == GeomType.CYLINDER:
            cyl = BRepAdaptor_Surface(wall.wrapped).Cylinder()
            axis = Vector(*cyl.Axis().Direction().Coord())
            base = Vector(*cyl.Location().Coord())
            require(axis.cross(z).length <= AXIS_SINE, "pocket: tilted cylinder")
            centers = [xy(base + axis * ((value - level(base)) / axis.dot(z))) for value in (0, height)]
            require(all(e.geom_type == GeomType.CIRCLE for e in feet | ends[0] | ends[1]),
                    "pocket: noncircular cylinder rim")
        else:
            require(wall.geom_type == GeomType.PLANE and abs(wall.normal_at().dot(z)) <= AXIS_SINE
                    and all(e.geom_type == GeomType.LINE for e in edges), "pocket: unexpected wall")
        if feet:
            require(ends[side] and not ends[1-side], "pocket: wall does not reach specified end")
            floor_edges -= feet
            mouth.update(ends[side])
            if wall.geom_type == GeomType.CYLINDER:
                require(all(math.hypot(*p) <= MM for p in centers)
                        and all(abs(e.radius - cyl.Radius()) <= MM for e in feet | ends[side]),
                        "pocket: incorrect cylindrical wall")
            continue
        require(all(len(end) == 1 for end in ends), "hole: wall must meet both end rims")
        rims = [end.pop() for end in ends]
        if wall.geom_type == GeomType.PLANE:
            require("width" in profile and len(edges) == 4, "profile: unexpected plane")
            for i, edge in enumerate(rims):
                external[i].append(edge)
            continue
        require(all(e.is_closed for e in rims), "hole: interrupted circular rim")
        points = centers + [xy(e.arc_center) for e in rims]
        diameters = [2*cyl.Radius()] + [2*e.radius for e in rims]
        if "diameter" in profile and all(abs(d - profile["diameter"]) <= MM for d in diameters):
            require(all(math.hypot(*p) <= MM for p in points), "profile: outer wall offset")
            for i, edge in enumerate(rims):
                external[i].append(edge)
            continue
        choices = [i for i, (a, b, _) in enumerate(holes) if math.dist(points[0], (a, b)) <= MM]
        require(len(choices) == 1 and choices[0] not in matched, f"hole: ambiguous or misplaced {points[0]}")
        i = choices[0]
        a, b, d = holes[i]
        positions.append(max(math.dist(p, (a, b)) for p in points))
        sizes.append(max(abs(value - d) for value in diameters))
        require(max(positions[-1], sizes[-1]) <= MM, f"hole: position or diameter mismatch at {i}")
        matched.add(i)
    require(not floor_edges, "pocket: incomplete floor walls")
    boundary(mouth, pocket, xy)
    if "width" in profile:
        u, v = profile["width"] / 2, profile["height"] / 2
        for edges in external:
            boundary(edges, {"kind": "rectangle", "bounds": [-u, -v, u, v]}, xy)
    else:
        require(all(len(edges) == 1 for edges in external), "profile: missing external cylinder")
    report.update(holes_measured=len(matched), max_position_error_mm=max(positions, default=0),
                  max_diameter_error_mm=max(sizes, default=0))
    require(len(matched) == len(holes), "hole: missing through opening")
    require(abs(model.volumes[0] - report["expected_volume_mm3"]) <= MM3, "volume: residual exceeds 0.5 mm3")


def verify(contract: Path, artifact: Path) -> dict:
    report = {}
    try:
        raw, content = contract.read_bytes(), artifact.read_bytes()
        report.update(contract_sha256=hashlib.sha256(raw).hexdigest(),
                      artifact_sha256=hashlib.sha256(content).hexdigest())
        spec = parse(json.loads(raw, object_pairs_hook=plate.unique_fields))
        measure(StepGeometry(content), spec, report)
        report["status"] = "PASS"
    except Mismatch as exc:
        report.update(status="FAIL", reason=str(exc))
    except Exception as exc:
        report.update(status="EXECUTION_ERROR", reason=str(exc))
    return report


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(json.dumps({"status": "EXECUTION_ERROR", "reason": "expected CONTRACT.json ARTIFACT.step"}))
        sys.exit(2)
    sys.exit(write_report(verify, *map(Path, sys.argv[1:])))
