"""Independent acceptance of flat-bottom bores in a pocketed plate."""
import hashlib
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

from build123d import GeomType, Vector
from OCP.BRepAdaptor import BRepAdaptor_Surface

from step_acceptance import plate, pocket
from step_acceptance.cli import write_report
from step_acceptance.plate import AXIS_SINE, MM, Mismatch, require
from step_acceptance.verify import StepGeometry


def overlaps(recess, u, v, diameter):
    """Nominal disk-to-pocket intersection, including partial coverage."""
    radius = diameter / 2
    if recess["kind"] == "rectangle":
        a, b, c, d = recess["bounds"]
        return math.hypot(max(a-u, 0, u-c), max(b-v, 0, v-d)) <= radius
    distance = math.hypot(u, v)
    if distance - radius > recess["outer"]:
        return False
    if distance + radius >= recess["inner"]:
        return True
    reach = recess["half_width"] + radius
    arm = u if recess["branch"] == "+x" else -u
    return abs(u) <= reach or (arm > 0 and abs(v) <= reach)


def parse(data):
    blind = data.pop("blind")
    if set(blind) != {"side", "depth", "holes"} or blind["side"] not in ("top", "bottom"):
        raise ValueError("invalid blind fields or side")
    depth = plate.number(blind["depth"])
    if not isinstance(blind["holes"], list) or not blind["holes"]:
        raise ValueError("expected nonempty blind hole array")
    spec, recess, area = pocket.parse(data)
    origin, x, z, profile, height, through, volume = spec
    # Joint projection check enforces edge containment and disjoint bore disks.
    plate.parse({**data, "holes": data["holes"] + blind["holes"]})
    if not 0 < depth < height:
        raise ValueError("invalid blind depth")
    for hole in blind["holes"]:
        if overlaps(recess, *hole) and (blind["side"] == recess["side"]
                                      or depth + recess["depth"] >= height):
            raise ValueError("blind hole intersects pocket")
    removed = depth * math.fsum(math.pi * (d / 2)**2 for _, _, d in blind["holes"])
    net = volume - removed
    if not math.isfinite(net) or net <= area * recess["depth"]:
        raise ValueError("invalid residual material")
    return ((origin, x, z, profile, height, through, net), recess, area), blind


def measure(model, contract, report):
    base_contract, blind = contract
    spec, recess, _ = base_contract
    origin, x, z, _, height, _, _ = spec
    y = z.cross(x)
    side = int(blind["side"] == "top")
    direction = 2 * side - 1
    depth = blind["depth"]
    expected = blind["holes"]

    def local(point):
        delta = point - origin
        return delta.dot(x), delta.dot(y), delta.dot(z)

    report["integrity"] = model.validity
    require(model.validity["status"] == "PASS" and len(model.solids) == 1,
            "blind: expected a single valid solid without free topology")
    solid = model.solids[0]
    faces = list(solid.faces())
    mouths, disks, opposite = {}, {}, []
    for face in faces:
        if face.geom_type != GeomType.PLANE or face.normal_at().cross(z).length > AXIS_SINE:
            continue
        level = local(face.position_at(0.5, 0.5))[2]
        if face.normal_at().dot(z) * direction < 0:
            if abs(level - (1-side)*height) <= MM:
                opposite.append(level)
            continue
        if abs(level - side*height) <= MM:
            for wire in face.inner_wires():
                edges = wire.edges()
                if len(edges) == 1 and edges[0].geom_type == GeomType.CIRCLE and edges[0].is_closed:
                    mouths[edges[0]] = level
        elif abs(level - (side*height - direction*depth)) <= MM:
            edges = face.edges()
            if len(edges) == 1 and edges[0].geom_type == GeomType.CIRCLE and edges[0].is_closed:
                disks[edges[0]] = (face, level)
    require(len(disks) == len(expected) and opposite, "blind: wrong disk count, side or bottom elevation")
    consumed, rows = set(), {}
    for wall in faces:
        if wall.geom_type != GeomType.CYLINDER:
            continue
        edges = set(wall.edges())
        feet = edges.intersection(disks)
        if not feet:
            continue
        openings = edges.intersection(mouths)
        require(len(feet) == len(openings) == 1 and len(edges) == 3,
                "blind: cylinder must share one end opening and one disk with a single seam")
        foot, opening = feet.pop(), openings.pop()
        floor, bottom = disks[foot]
        top = mouths[opening]
        require(floor not in consumed, "blind: duplicated disk")
        cylinder = BRepAdaptor_Surface(wall.wrapped).Cylinder()
        axis = Vector(*cylinder.Axis().Direction().Coord())
        require(axis.cross(z).length <= AXIS_SINE, "blind: tilted wall")
        base = Vector(*cylinder.Location().Coord())
        u, v, h = local(opening.arc_center)
        a, b, k = local(foot.arc_center)
        matches = [i for i, (p, q, _) in enumerate(expected) if math.hypot(u-p, v-q) <= MM]
        require(len(matches) == 1 and matches[0] not in rows, "blind: misplaced or ambiguous opening")
        index = matches[0]
        p, q, d = expected[index]
        positions = [(u, v), (a, b)]
        for value in (top, bottom):
            center = base + axis * ((value - local(base)[2]) / axis.dot(z))
            positions.append(local(center)[:2])
        pos_err = max(math.dist(pos, (p, q)) for pos in positions)
        diameters = [2 * r for r in (opening.radius, cylinder.Radius(), foot.radius)]
        dia_err = max(abs(diam - d) for diam in diameters)
        measured_depth = direction * (top - bottom)
        require(max(pos_err, dia_err, abs(measured_depth - depth), abs(h-top), abs(k-bottom),
                    abs(direction*(h-k) - depth)) <= MM,
                f"blind: position, diameter or depth mismatch at {index}")
        rows[index] = dict(index=index, side=blind["side"], opening_mm=[u, v, h],
                           bottom_mm=[a, b, k], diameter_mm=diameters[1],
                           bottom_diameter_mm=diameters[2], depth_mm=measured_depth,
                           position_error_mm=pos_err, diameter_error_mm=dia_err)
        consumed.update((wall, floor))
    require(len(rows) == len(expected), "blind: missing or disconnected bore")
    report.update(blind_count=len(rows), blind_holes=[rows[i] for i in range(len(rows))])
    # Delegate the remaining face inventory only. Integrity, shell closure and
    # signed volume are all those of the original, unmodified STEP solid.
    remaining_faces = [f for f in faces if f not in consumed]
    inventory = SimpleNamespace(faces=lambda: remaining_faces, shells=solid.shells)
    view = SimpleNamespace(validity=model.validity, volumes=model.volumes, solids=[inventory])
    pocket.measure(view, base_contract, report)

    slot_side = int(recess["side"] == "top")
    floor_z = slot_side*height - (2*slot_side-1)*recess["depth"]
    floor, = [f for f in remaining_faces if f.geom_type == GeomType.PLANE
              and f.normal_at().cross(z).length <= AXIS_SINE
              and f.normal_at().dot(z)*(2*slot_side-1) > 0
              and abs(local(f.position_at(0.5, 0.5))[2] - floor_z) <= MM]
    actual_z = local(floor.position_at(0.5, 0.5))[2]
    for i, row in rows.items():
        u, v, k = row["bottom_mm"]
        projected = origin + x*u + y*v + z*actual_z
        # Distance to the trimmed face includes its islands and the full
        # outline, so an edge-only overlap also reduces the minimum web.
        covered = floor.distance_to(projected) <= row["bottom_diameter_mm"]/2
        require(covered == overlaps(recess, *expected[i]) and not (covered and side == slot_side),
                f"blind: unexpected pocket overlap at {i}")
        web = direction*(k-actual_z) if covered else min(direction*(k-value) for value in opposite)
        nominal = height-depth-(recess["depth"] if covered else 0)
        row.update(remaining_mm=web, overlaps_pocket=covered)
        require(web > 0 and abs(web - nominal) <= MM, f"blind: wrong residual thickness at {i}")
    spacing = max((abs(math.dist(rows[i]["opening_mm"][:2], rows[j]["opening_mm"][:2])
                       - math.dist(expected[i][:2], expected[j][:2]))
                   for i in rows for j in range(i)), default=0.0)
    report.update(max_blind_spacing_error_mm=spacing,
                  min_blind_remaining_mm=min(r["remaining_mm"] for r in rows.values()))
    require(spacing <= MM, "blind: spacing outside tolerance")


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
