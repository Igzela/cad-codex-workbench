"""Measure an assembly after its poses are applied.

Poses are explicit. This module does not solve mates. A pass is a geometry
check against the assembly spec, not a shop release.
"""

from __future__ import annotations

import math
from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadquery.scripts.assembly import FRAMES, parse_assembly, placement
from cadquery.scripts.circular_plate import parse_circular_plate
from cadquery.scripts.coaxial_shaft import parse_coaxial_shaft
from cadquery.scripts.inside_corner_bracket import parse_inside_corner_bracket
from cadquery.scripts.rectangular_plate import parse_rectangular_plate
from validators.common.geometry import Vec3, dot, line_distance, norm, scale, sub, unit
from validators.common.reporting import NOT_RUN, check_close, print_geometry_report
from validators.common.spec_loader import load_spec, part_family
from validators.common.step_faces import cylindrical_faces


SPEC_PATH = REPO_ROOT / "specs/assemblies/dn50_pn16_flange_closure.yaml"
STEP_PATH = REPO_ROOT / "outputs/dn50_pn16_flange_closure.step"

LINEAR_TOL_MM = 0.05
ANGLE_TOL_DEG = 0.05
VOLUME_BAND_MM3 = 0.5
BOX_SWELL_MM = 0.01

TOLERANCES = [
    f"linear ±{LINEAR_TOL_MM:g} mm",
    f"angle ±{ANGLE_TOL_DEG:g} deg",
    f"overlap volume band {VOLUME_BAND_MM3:g} mm^3",
    f"box swell {BOX_SWELL_MM:g} mm",
]

NOT_RUN_ASSEMBLY = (
    "constraint solver, remaining degrees of freedom, motion, thread helix, "
    "preload, tolerance stack-up, " + NOT_RUN
)


def validate_assembly(spec_path: Path = SPEC_PATH, step_path: Path = STEP_PATH) -> list[str]:
    """Measure the STEP compound against the assembly spec. Prints the report."""
    spec = load_spec(spec_path)
    if part_family(spec) != "assembly":
        raise ValueError(f"validate_assembly checks an assembly, spec family is {part_family(spec)!r}")
    parsed = parse_assembly(spec)
    errors: list[str] = []
    measured: list[str] = []
    ran: list[str] = []
    if not step_path.exists():
        errors.append(f"STEP file does not exist: {step_path}")
        _report(spec_path, ran, errors, measured)
        return errors
    try:
        from build123d import import_step
    except ImportError as exc:
        errors.append(f"build123d is not installed: {exc}")
        _report(spec_path, ran, errors, measured)
        return errors
    try:
        shape = import_step(step_path)
    except Exception as exc:  # noqa: BLE001 - report the parser failure
        errors.append(f"STEP could not be parsed: {exc}")
        _report(spec_path, ran, errors, measured)
        return errors

    ran.append("one grounded instance")
    measured.append(f"grounded datum {parsed['grounded']}")

    _check_fasteners(parsed, errors, measured, ran)
    _check_clearance_holes(parsed, errors, measured, ran)

    ran.append("instance count")
    solids = _instance_solids(shape)
    measured.append(f"instance count {len(solids)} solids, spec {len(parsed['parts'])}")
    if len(solids) != len(parsed["parts"]):
        errors.append(
            f"instance count: expected {len(parsed['parts'])} instances, found {len(solids)} solids. "
            "The count is the number of solids, not STEP product names."
        )
        _report(spec_path, ran, errors, measured)
        return errors
    for index, solid in enumerate(solids):
        if not solid.is_valid:
            errors.append(f"solid {index} is not valid")

    matched = _match_instances(parsed["parts"], solids, errors, measured, ran)
    if matched is None:
        _report(spec_path, ran, errors, measured)
        return errors

    frames = _measure_frames(matched, errors)
    _check_mates(parsed["mates"], frames, errors, measured, ran)
    _check_overlap(parsed, matched, errors, measured, ran)
    _check_gaps(parsed["clearances"], matched, errors, measured, ran)

    _report(spec_path, ran, errors, measured)
    return errors


def _instance_solids(shape) -> list:
    children = list(shape.children) if getattr(shape, "children", None) else []
    bodies = children if children else list(shape.solids())
    solids = []
    for body in bodies:
        found = list(body.solids())
        solids.append(found[0] if len(found) == 1 else body)
    return solids


def _match_instances(parts, solids, errors, measured, ran) -> list[dict] | None:
    ran.append("pose of each instance in the assembly frame")
    expected = []
    for part in parts:
        location = placement(part["pose"])
        point = _world_point(location, _local_center(part))
        expected.append((location, point))
    centers = [_bbox_center(solid) for solid in solids]
    pairs = []
    for part_index, (_location, point) in enumerate(expected):
        for solid_index, center in enumerate(centers):
            pairs.append((norm(sub(point, center)), part_index, solid_index))
    pairs.sort(key=lambda item: item[0])
    assigned: dict[int, tuple[int, float]] = {}
    used: set[int] = set()
    for distance, part_index, solid_index in pairs:
        if part_index in assigned or solid_index in used:
            continue
        assigned[part_index] = (solid_index, distance)
        used.add(solid_index)
    if len(assigned) != len(parts):
        errors.append("could not match every instance to a solid")
        return None
    matched = []
    for part_index, part in enumerate(parts):
        solid_index, distance = assigned[part_index]
        location, point = expected[part_index]
        check_close(errors, f"{part['name']} pose", distance, 0.0, LINEAR_TOL_MM, "mm")
        measured.append(
            f"{part['name']} pose error {distance:.4f} mm, "
            f"center ({point[0]:.4f}, {point[1]:.4f}, {point[2]:.4f}) mm"
        )
        matched.append(
            {
                "part": part,
                "solid": solids[solid_index],
                "location": location,
                "center": centers[solid_index],
            }
        )
    return matched


def _measure_frames(matched: list[dict], errors: list[str]) -> dict[tuple[str, str], dict]:
    frames: dict[tuple[str, str], dict] = {}
    for item in matched:
        part = item["part"]
        allowed = FRAMES[part["family"]]
        if not allowed:
            continue
        direction = _axis_direction(item["location"])
        if "positive_face" in allowed:
            face = _cap_face(item["solid"], direction)
            if face is None:
                errors.append(f"{part['name']} positive_face: no planar face along the posed +Z")
            else:
                frames[(part["name"], "positive_face")] = face
                angle = _angle_deg(face["normal"], direction)
                check_close(errors, f"{part['name']} positive face angle", angle, 0.0, ANGLE_TOL_DEG, "deg")
        if "negative_face" in allowed:
            face = _cap_face(item["solid"], scale(direction, -1.0))
            if face is None:
                errors.append(f"{part['name']} negative_face: no planar face along the posed -Z")
            else:
                frames[(part["name"], "negative_face")] = face
        if "axis" in allowed:
            radius = _axis_radius(part)
            axis = _cylinder_axis(item["solid"], radius)
            if axis is None:
                errors.append(
                    f"{part['name']} axis: no cylinder of radius {radius:.4f} mm on the solid"
                )
            else:
                frames[(part["name"], "axis")] = axis
    return frames


def _check_mates(mates, frames, errors, measured, ran) -> None:
    axis_mates = [mate for mate in mates if mate["kind"] == "coincident_axes"]
    gap_mates = [mate for mate in mates if mate["kind"] == "face_gap"]
    ran.append("coincident axes")
    if not axis_mates:
        measured.append("coincident axes: none declared")
    for mate in axis_mates:
        _check_axis_mate(mate, frames, errors, measured)
    ran.append("face gap")
    if not gap_mates:
        measured.append("face gap: none declared")
    for mate in gap_mates:
        _check_gap_mate(mate, frames, errors, measured)


def _check_axis_mate(mate, frames, errors, measured) -> None:
    left = frames.get(mate["a"])
    right = frames.get(mate["b"])
    label = f"{mate['a'][0]}.{mate['a'][1]} and {mate['b'][0]}.{mate['b'][1]}"
    if left is None or right is None:
        errors.append(f"coincident axes {label}: a named frame was not on the solid")
        return
    distance = line_distance(left["position"], left["direction"], right["position"], right["direction"])
    angle = _parallel_deg(left["direction"], right["direction"])
    check_close(errors, f"coincident axes {label} distance", distance, 0.0, LINEAR_TOL_MM, "mm")
    check_close(errors, f"coincident axes {label} angle", angle, 0.0, ANGLE_TOL_DEG, "deg")
    measured.append(f"coincident axes {label}: distance {distance:.4f} mm, angle {angle:.4f} deg")


def _check_gap_mate(mate, frames, errors, measured) -> None:
    left = frames.get(mate["a"])
    right = frames.get(mate["b"])
    label = f"{mate['a'][0]}.{mate['a'][1]} to {mate['b'][0]}.{mate['b'][1]}"
    if left is None or right is None:
        errors.append(f"face gap {label}: a named frame was not on the solid")
        return
    angle = _parallel_deg(left["normal"], right["normal"])
    check_close(errors, f"face gap {label} parallelism", angle, 0.0, ANGLE_TOL_DEG, "deg")
    signed = dot(sub(right["point"], left["point"]), left["normal"])
    check_close(errors, f"face gap {label}", signed, mate["gap"], LINEAR_TOL_MM, "mm")
    measured.append(f"face gap {label}: {signed:.4f} mm, stated {mate['gap']:.4f} mm")


def _check_overlap(parsed, matched, errors, measured, ran) -> None:
    ran.append("overlap volume where boxes meet")
    boxes = {item["part"]["name"]: item["solid"].bounding_box() for item in matched}
    solids = {item["part"]["name"]: item["solid"] for item in matched}
    names = [item["part"]["name"] for item in matched]
    considered = 0
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            pair = frozenset((left, right))
            if not _boxes_meet(boxes[left], boxes[right], BOX_SWELL_MM):
                measured.append(f"{left} and {right}: boxes do not meet, overlap was not measured")
                continue
            considered += 1
            if pair in parsed["contacts"]:
                measured.append(f"{left} and {right}: contact, overlap boolean was not run")
                continue
            volume = _common_volume(solids[left], solids[right])
            measured.append(f"{left} and {right}: common volume {volume:.4f} mm^3")
            if volume > VOLUME_BAND_MM3:
                errors.append(
                    f"overlap {left} and {right}: common volume {volume:.4f} mm^3 "
                    f"exceeds {VOLUME_BAND_MM3:g} mm^3"
                )
    if considered == 0:
        measured.append("no pair had boxes that meet")


def _check_gaps(clearances, matched, errors, measured, ran) -> None:
    ran.append("required gap where boxes meet")
    if not clearances:
        measured.append("required gap: none declared")
        return
    boxes = {item["part"]["name"]: item["solid"].bounding_box() for item in matched}
    solids = {item["part"]["name"]: item["solid"] for item in matched}
    for clearance in clearances:
        left = clearance["a"]
        right = clearance["b"]
        gap = clearance["gap"]
        # Swell by half the required gap: a pair already farther apart than the
        # gap is outside the boxes, and the distance call is not run.
        if not _boxes_meet(boxes[left], boxes[right], gap / 2.0):
            separation = _box_separation(boxes[left], boxes[right])
            measured.append(
                f"{left} and {right}: boxes are {separation:.4f} mm apart, "
                f"required gap {gap:.4f} mm, distance was not measured"
            )
            continue
        distance = float(solids[left].distance(solids[right]))
        measured.append(f"{left} and {right}: distance {distance:.4f} mm, required gap {gap:.4f} mm")
        if distance + LINEAR_TOL_MM < gap:
            errors.append(
                f"gap {left} and {right}: distance {distance:.4f} mm is below required {gap:.4f} mm, "
                f"tolerance {LINEAR_TOL_MM:.4f} mm"
            )


def _check_fasteners(parsed, errors, measured, ran) -> None:
    ran.append("fastener stack")
    fasteners = parsed["fasteners"]
    if not fasteners:
        measured.append(
            "fastener stack: not expressed. A hex bolt is not a placeable family. "
            "This assembly declares no plain-cylinder fastener, so grip was not compared "
            "with a bolt length."
        )
        return
    for stack in fasteners:
        grip = sum(member["thickness"] for member in stack["grip"])
        washers = sum(member["thickness"] for member in stack["washers"])
        nut = 0.0 if stack["nut"] is None else stack["nut"]["thickness"]
        required = grip + washers + nut
        length = stack["bolt_length"]
        nut_name = "none" if stack["nut"] is None else stack["nut"]["name"]
        measured.append(
            f"{stack['name']}: bolt {stack['bolt']} length {length:.4f} mm, "
            f"grip {grip:.4f} mm, washers {washers:.4f} mm, nut {nut_name} {nut:.4f} mm, "
            f"required {required:.4f} mm"
        )
        if length + LINEAR_TOL_MM < required:
            errors.append(
                f"{stack['name']} bolt length {length:.4f} mm is shorter than "
                f"grip {grip:.4f} + washers {washers:.4f} + nut {nut:.4f} = {required:.4f} mm, "
                f"tolerance {LINEAR_TOL_MM:.4f} mm"
            )


def _check_clearance_holes(parsed, errors, measured, ran) -> None:
    ran.append("marked clearance holes")
    holes = [hole for part in parsed["parts"] for hole in part["clearance_holes"]]
    if not holes:
        measured.append(
            "ISO 273: not applied. No hole is marked as a clearance hole, "
            "so diameters were left as written."
        )
        return
    for hole in holes:
        check_close(
            errors,
            f"{hole['part']} {hole['where']} {hole['nominal']} {hole['series']}",
            hole["diameter"],
            hole["iso_diameter"],
            LINEAR_TOL_MM,
            "mm",
        )
        measured.append(
            f"{hole['part']} {hole['where']}: specified {hole['diameter']:.4f} mm, "
            f"ISO 273 {hole['nominal']} {hole['series']} {hole['iso_diameter']:.4f} mm"
        )


def _local_center(part: dict) -> Vec3:
    family = part["family"]
    spec = part["spec"]
    if family == "circular_plate":
        return (0.0, 0.0, 0.0)
    if family == "rectangular_plate":
        plate = parse_rectangular_plate(spec)
        return (plate["width"] / 2.0, plate["height"] / 2.0, plate["thickness"] / 2.0)
    if family == "coaxial_shaft":
        shaft = parse_coaxial_shaft(spec)
        length = sum(segment["length"] for segment in shaft["segments"])
        return (0.0, 0.0, length / 2.0)
    if family == "enclosure":
        enclosure = spec["enclosure"]
        return (
            float(enclosure["outer_width"]) / 2.0,
            float(enclosure["outer_height"]) / 2.0,
            float(enclosure["outer_depth"]) / 2.0,
        )
    if family == "inside_corner_bracket":
        bracket = parse_inside_corner_bracket(spec)
        return (bracket["leg_length"] / 2.0, bracket["width"] / 2.0, bracket["leg_length"] / 2.0)
    raise ValueError(f"{part['name']} family {family!r} has no assembly-frame center")


def _axis_radius(part: dict) -> float:
    spec = part["spec"]
    if part["family"] == "circular_plate":
        return parse_circular_plate(spec)["outside_diameter"] / 2.0
    shaft = parse_coaxial_shaft(spec)
    return max(segment["diameter"] for segment in shaft["segments"]) / 2.0


def _cylinder_axis(solid, radius: float) -> dict | None:
    best = None
    best_error = None
    for face in cylindrical_faces(solid):
        error = abs(face["radius"] - radius)
        if error > LINEAR_TOL_MM:
            continue
        if best_error is None or error < best_error:
            best = {
                "position": face["position"],
                "direction": unit(face["direction"]),
            }
            best_error = error
    return best


def _cap_face(solid, outward: Vec3) -> dict | None:
    from build123d import GeomType

    target = unit(outward)
    best = None
    best_score = -2.0
    for face in solid.faces().filter_by(GeomType.PLANE):
        normal_at = face.normal_at()
        normal = unit((float(normal_at.X), float(normal_at.Y), float(normal_at.Z)))
        score = dot(normal, target)
        if score > best_score:
            center = face.center()
            best = {
                "normal": normal,
                "point": (float(center.X), float(center.Y), float(center.Z)),
            }
            best_score = score
    if best is None or best_score < math.cos(math.radians(1.0)):
        return None
    return best


def _world_point(location, point: Vec3) -> Vec3:
    from build123d import Vertex

    moved = location * Vertex(point[0], point[1], point[2])
    return (float(moved.X), float(moved.Y), float(moved.Z))


def _axis_direction(location) -> Vec3:
    direction = location.z_axis.direction
    return (float(direction.X), float(direction.Y), float(direction.Z))


def _bbox_center(solid) -> Vec3:
    bounds = solid.bounding_box()
    return (
        (bounds.min.X + bounds.max.X) / 2.0,
        (bounds.min.Y + bounds.max.Y) / 2.0,
        (bounds.min.Z + bounds.max.Z) / 2.0,
    )


def _boxes_meet(left, right, swell: float) -> bool:
    return not (
        left.max.X + swell < right.min.X - swell
        or right.max.X + swell < left.min.X - swell
        or left.max.Y + swell < right.min.Y - swell
        or right.max.Y + swell < left.min.Y - swell
        or left.max.Z + swell < right.min.Z - swell
        or right.max.Z + swell < left.min.Z - swell
    )


def _box_separation(left, right) -> float:
    dx = max(0.0, left.min.X - right.max.X, right.min.X - left.max.X)
    dy = max(0.0, left.min.Y - right.max.Y, right.min.Y - left.max.Y)
    dz = max(0.0, left.min.Z - right.max.Z, right.min.Z - left.max.Z)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _common_volume(left, right) -> float:
    common = left.intersect(right)
    if common is None:
        return 0.0
    solids = list(common.solids())
    if not solids:
        return 0.0
    return sum(float(solid.volume) for solid in solids)


def _angle_deg(left: Vec3, right: Vec3) -> float:
    cosine = max(-1.0, min(1.0, dot(unit(left), unit(right))))
    return math.degrees(math.acos(cosine))


def _parallel_deg(left: Vec3, right: Vec3) -> float:
    cosine = min(1.0, abs(dot(unit(left), unit(right))))
    return math.degrees(math.acos(cosine))


def _report(spec_path, checks, errors, measured) -> None:
    print_geometry_report(
        spec_path,
        TOLERANCES,
        checks,
        errors,
        measured,
        not_run=NOT_RUN_ASSEMBLY,
    )


if __name__ == "__main__":
    failures = validate_assembly()
    if failures:
        raise SystemExit(1)
