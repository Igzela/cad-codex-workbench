"""Independent STEP acceptance for a centered plate with circular through holes.

Local +Z runs from the bottom datum to thickness. The supported exchange
representation has one cylinder and two unsplit circular rims per hole.
"""
import hashlib
import json
import math
from pathlib import Path
import sys

from build123d import GeomType, Vector
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface

from step_acceptance.cli import write_report
from step_acceptance.verify import StepGeometry

MM = 0.01
MM3 = 0.5
AXIS_SINE = 1e-7


class Mismatch(ValueError):
    """A measured feature fails the frozen plate contract."""


def require(ok, reason):
    if not ok:
        raise Mismatch(reason)


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("expected a finite number")
    return value


def triple(row):
    if not isinstance(row, list) or len(row) != 3:
        raise ValueError("expected three coordinates")
    return tuple(map(number, row))


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate contract field")
    return result


def parse(data):
    if set(data) != {"units", "frame", "profile", "thickness", "holes"} or data["units"] != "mm":
        raise ValueError("invalid plate contract or units")
    frame = data["frame"]
    if set(frame) != {"origin", "x", "z"}:
        raise ValueError("invalid frame")
    origin, x, z = (Vector(*triple(frame[k])) for k in ("origin", "x", "z"))
    if max(abs(x.length - 1), abs(z.length - 1), abs(x.dot(z))) > 1e-9:
        raise ValueError("expected orthonormal frame")
    profile = data["profile"]
    if set(profile) == {"diameter"}:
        area = math.pi * (number(profile["diameter"]) / 2) ** 2
    elif set(profile) == {"width", "height"}:
        area = number(profile["width"]) * number(profile["height"])
    else:
        raise ValueError("unsupported profile")
    height = number(data["thickness"])
    if not isinstance(data["holes"], list):
        raise ValueError("expected a hole list")
    holes = [triple(h) for h in data["holes"]]
    if min(height, *profile.values(), *(d for _, _, d in holes)) <= 0:
        raise ValueError("nonpositive dimension")
    for i, (u, v, d) in enumerate(holes):
        if "diameter" in profile:
            margin = profile["diameter"] / 2 - math.hypot(u, v)
        else:
            margin = min(profile["width"] / 2 - abs(u), profile["height"] / 2 - abs(v))
        if margin <= d / 2:
            raise ValueError(f"hole {i} touches or crosses the profile")
        for j, (a, b, other) in enumerate(holes[:i]):
            if math.hypot(a - u, b - v) <= (other + d) / 2:
                raise ValueError(f"holes {i} and {j} touch or overlap")
    volume = height * (area - math.fsum(math.pi * (d / 2) ** 2 for _, _, d in holes))
    if not math.isfinite(volume) or volume <= 0:
        raise ValueError("invalid nominal volume")
    return origin, x, z, profile, height, holes, volume


def rim(wire):
    edges = wire.edges()
    require(len(edges) == 1 and edges[0].geom_type == GeomType.CIRCLE
            and edges[0].is_closed, "expected one complete circular rim")
    return edges[0]


def measure(model, spec, report):
    origin, x, z, profile, height, holes, volume = spec
    y = z.cross(x)

    def local(point):
        delta = point - origin
        return delta.dot(x), delta.dot(y), delta.dot(z)

    report["integrity"] = model.validity
    require(model.validity["status"] == "PASS" and len(model.solids) == 1,
            "expected one valid solid without free topology")
    solid = model.solids[0]
    shells = solid.shells()
    require(len(shells) == 1 and BRep_Tool.IsClosed_s(shells[0].wrapped),
            "expected one closed shell")
    report.update(volume_mm3=model.volumes[0], expected_volume_mm3=volume)
    circular = "diameter" in profile
    caps, cylinders, sides = [], [], []
    for face in solid.faces():
        if face.geom_type == GeomType.CYLINDER:
            cylinders.append(face)
        elif face.geom_type == GeomType.PLANE:
            if face.normal_at().cross(z).length <= AXIS_SINE:
                caps.append(face)
            else:
                sides.append(face)
        else:
            raise Mismatch("unexpected non-planar, non-cylindrical face")
    require(len(caps) == 2, f"expected two end planes, found {len(caps)}")
    require(len(sides) == (0 if circular else 4), "unexpected number of side planes")
    require(all(len(f.edges()) == 4 and all(e.geom_type == GeomType.LINE for e in f.edges())
                for f in sides), "expected four straight edges per side")
    caps.sort(key=lambda f: f.normal_at().dot(z))
    end_rims, outer, levels = [], [], []
    for index, face in enumerate(caps):
        require(face.normal_at().dot(z) * (2 * index - 1) > 0, "wrong end orientation")
        wire = face.outer_wire()
        if circular:
            edge = rim(wire)
            outer.append(edge)
            u, v, level = local(edge.arc_center)
            require(math.hypot(u, v) <= MM and abs(2 * edge.radius - profile["diameter"]) <= MM,
                    "wrong plate center or outer diameter")
        else:
            edges = wire.edges()
            require(len(edges) == 4 and all(e.geom_type == GeomType.LINE for e in edges),
                    "expected rectangular outer loop")
            corners = [local(Vector(vertex)) for vertex in wire.vertices()]
            level = corners[0][2]
            w, h = profile["width"], profile["height"]
            for a in (-w / 2, w / 2):
                for b in (-h / 2, h / 2):
                    require(sum(math.dist((a, b, level), p) <= MM for p in corners) == 1,
                            f"missing rectangle corner {(a, b)}")
            for axis, size in enumerate((w, h)):
                coords = [p[axis] for p in corners]
                require(abs(max(coords) - min(coords) - size) <= MM, "wrong rectangle size")
        require(abs(level - index * height) <= MM, f"wrong end plane at {level} mm")
        levels.append(level)
        openings = {rim(w) for w in face.inner_wires()}
        require(len(openings) == len(holes), f"end {index}: found {len(openings)} holes, expected {len(holes)}")
        end_rims.append(openings)
    report["thickness_mm"] = levels[1] - levels[0]
    require(abs(report["thickness_mm"] - height) <= MM, "wrong plate thickness")

    # Each through wall must own the actual edge on both end planes. Two
    # coaxial blind pockets cannot satisfy this adjacency condition.
    matched = set()
    deviations = []
    for face in cylinders:
        cylinder = BRepAdaptor_Surface(face.wrapped).Cylinder()
        axis = Vector(*cylinder.Axis().Direction().Coord())
        require(axis.cross(z).length <= AXIS_SINE, "tilted cylinder")
        base = Vector(*cylinder.Location().Coord())
        wall_centers = [local(base + axis * ((level - (base - origin).dot(z)) / axis.dot(z)))
                        for level in levels]
        edges = set(face.edges())
        if outer and all(e in edges for e in outer):
            require(abs(2 * cylinder.Radius() - profile["diameter"]) <= MM
                    and all(math.hypot(p, q) <= MM for p, q, _ in wall_centers),
                    "wrong outer wall diameter or center")
            outer.clear()
            continue
        pair = [edges & rims for rims in end_rims]
        require(all(len(s) == 1 for s in pair), "cylinder does not join both end openings")
        bottom, top = (s.pop() for s in pair)
        u, v, _ = local(bottom.arc_center)
        diameter = cylinder.Radius() * 2
        candidates = [i for i, (a, b, _) in enumerate(holes) if math.hypot(a - u, b - v) <= MM]
        require(len(candidates) == 1 and candidates[0] not in matched,
                f"missing, reused or ambiguous hole at {(u, v)}")
        i = candidates[0]
        a, b, d = holes[i]
        measured = wall_centers + [local(e.arc_center) for e in (bottom, top)]
        position = max(math.hypot(p - a, q - b) for p, q, _ in measured)
        size = max(abs(value - d) for value in (diameter, 2 * bottom.radius, 2 * top.radius))
        require(position <= MM and size <= MM,
                f"hole {i}: position error {position} mm, diameter error {size} mm")
        matched.add(i)
        deviations.append((position, size))
        end_rims[0].remove(bottom)
        end_rims[1].remove(top)
    require(not outer and not any(end_rims) and len(matched) == len(holes), "unmatched openings")
    report.update(holes_measured=len(matched),
                  max_position_error_mm=max((p for p, _ in deviations), default=0),
                  max_diameter_error_mm=max((d for _, d in deviations), default=0))
    require(abs(model.volumes[0] - volume) <= MM3, "volume differs by more than 0.5 mm^3")


def verify(contract: Path, artifact: Path) -> dict:
    report = {}
    try:
        raw, content = contract.read_bytes(), artifact.read_bytes()
        report.update(contract_sha256=hashlib.sha256(raw).hexdigest(),
                      artifact_sha256=hashlib.sha256(content).hexdigest())
        spec = parse(json.loads(raw, object_pairs_hook=unique_fields))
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
