"""Oracle for the DN 50 PN 16 flange closure.

The expected numbers are the published joint, written here. They are not
read from the YAML. A pass is a measurement match, not a production release.

Published geometry, millimetres:

- EN 1092-1 Type 05 blank flange, DN 50, PN 16: D 165, thickness C4 18,
  bolt circle K 125, four holes L 18, no bore.
- EN 1092-1 Type 01 plate flange, DN 50, PN 16: D 165, thickness C1 19,
  bore B1 61.5, the same bolt circle. The raised face is not part of this
  flat closure.
- EN 1514-1 full-face gasket, DN 50, PN 16: outside 165, inside 61, bolt
  circle 125, four holes 18, thickness 2.
"""

from __future__ import annotations

import math
from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadquery.scripts.circular_plate import expected_volume_mm3
from validators.common.geometry import unit
from validators.common.reporting import check_close, print_geometry_report
from validators.common.spec_loader import load_spec
from validators.common.step_faces import cylindrical_faces


SPEC_PATH = REPO_ROOT / "specs/assemblies/dn50_pn16_flange_closure.yaml"
STEP_PATH = REPO_ROOT / "outputs/dn50_pn16_flange_closure.step"

# Published targets. Keep these independent of the rebuild YAML.
PART_COUNT = 3
OUTSIDE_DIAMETER_MM = 165.0
BLANK_THICKNESS_MM = 18.0
GASKET_THICKNESS_MM = 2.0
PLATE_THICKNESS_MM = 19.0
STACK_MM = BLANK_THICKNESS_MM + GASKET_THICKNESS_MM + PLATE_THICKNESS_MM
BOLT_CIRCLE_DIAMETER_MM = 125.0
BOLT_RADIUS_MM = BOLT_CIRCLE_DIAMETER_MM / 2.0
HOLE_DIAMETER_MM = 18.0
HOLE_COUNT = 4
GASKET_BORE_MM = 61.0
PLATE_BORE_MM = 61.5
RIGHT_ANGLE_DEG = 90.0

LINEAR_TOL_MM = 0.05
DIAMETER_TOL_MM = 0.05
ANGLE_TOL_DEG = 0.05
VOLUME_TOL_MM3 = 0.5

TOLERANCES = [
    f"linear ±{LINEAR_TOL_MM:g} mm",
    f"diameter ±{DIAMETER_TOL_MM:g} mm",
    f"angle ±{ANGLE_TOL_DEG:g} deg",
    f"volume ±{VOLUME_TOL_MM3:g} mm^3 per solid",
]

CHECKS = [
    "three valid solids",
    "sorted envelope",
    "stack height",
    "gasket between the flanges and faces touching",
    "four bolt holes on the published circle in each solid",
    "bolt holes aligned through the stack",
    "adjacent bolt holes a right angle apart",
    "gasket bore and plate bore",
    "blank flange has no centre bore",
    "analytical volume of each solid",
]


def validate_flange_joint(spec_path: Path = SPEC_PATH, step_path: Path = STEP_PATH) -> list[str]:
    """Measure the STEP file against the published closure. Prints the report."""
    spec = load_spec(spec_path)
    errors: list[str] = []
    measured: list[str] = []
    ran: list[str] = []
    name = spec.get("part", {}).get("name")
    if name != "dn50_pn16_flange_closure":
        errors.append(
            f"this oracle checks dn50_pn16_flange_closure, spec name is {name!r}"
        )
        _report(spec_path, ran, errors, measured)
        return errors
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

    ran.append(CHECKS[0])
    solids = list(shape.solids())
    measured.append(f"solid count {len(solids)}")
    if len(solids) != PART_COUNT:
        errors.append(f"expected {PART_COUNT} solids, found {len(solids)}")
        _report(spec_path, ran, errors, measured)
        return errors
    for index, solid in enumerate(solids):
        if not solid.is_valid:
            errors.append(f"solid {index} is not valid")

    ran.append(CHECKS[1])
    bounds = shape.bounding_box()
    size = (
        bounds.max.X - bounds.min.X,
        bounds.max.Y - bounds.min.Y,
        bounds.max.Z - bounds.min.Z,
    )
    sorted_size = tuple(sorted(size))
    expected_envelope = tuple(sorted((OUTSIDE_DIAMETER_MM, OUTSIDE_DIAMETER_MM, STACK_MM)))
    for index, (actual, expected) in enumerate(zip(sorted_size, expected_envelope, strict=True), start=1):
        check_close(errors, f"sorted envelope side {index}", actual, expected, LINEAR_TOL_MM, "mm")
    measured.append("sorted envelope " + " x ".join(f"{value:.4f}" for value in sorted_size) + " mm")

    ran.append(CHECKS[2])
    check_close(errors, "stack height", size[2], STACK_MM, LINEAR_TOL_MM, "mm")
    measured.append(f"stack height {size[2]:.4f} mm")

    roles = _roles(solids, errors)
    if roles is None:
        _report(spec_path, ran, errors, measured)
        return errors

    ran.append(CHECKS[3])
    _check_stack_order(errors, measured, roles)

    for role in ("blank", "gasket", "plate"):
        ran_label = CHECKS[4] if role == "blank" else None
        if ran_label and ran_label not in ran:
            ran.append(ran_label)
        holes = _bolt_holes(roles[role]["solid"], roles[role]["center"])
        roles[role]["holes"] = holes
        if len(holes) != HOLE_COUNT:
            errors.append(f"{role}: expected {HOLE_COUNT} bolt holes of diameter {HOLE_DIAMETER_MM:.3f} mm, found {len(holes)}")
        for hole_index, hole in enumerate(holes):
            check_close(
                errors,
                f"{role} bolt hole {hole_index} diameter",
                hole["diameter"],
                HOLE_DIAMETER_MM,
                DIAMETER_TOL_MM,
                "mm",
            )
            check_close(
                errors,
                f"{role} bolt hole {hole_index} radius from axis",
                hole["radius"],
                BOLT_RADIUS_MM,
                LINEAR_TOL_MM,
                "mm",
            )
        measured.append(f"{role} bolt holes {len(holes)}")

    ran.append(CHECKS[5])
    _check_alignment(errors, measured, roles)

    ran.append(CHECKS[6])
    angles = _adjacent_degrees([hole["angle"] for hole in roles["blank"]["holes"]])
    if len(angles) != HOLE_COUNT:
        errors.append(f"blank flange: expected {HOLE_COUNT} bolt-hole angles, found {len(angles)}")
    for index, angle in enumerate(angles):
        check_close(errors, f"blank bolt spacing {index}", angle, RIGHT_ANGLE_DEG, ANGLE_TOL_DEG, "deg")
    if angles:
        measured.append("blank adjacent bolt angles " + ", ".join(f"{angle:.4f}" for angle in angles) + " deg")

    ran.append(CHECKS[7])
    _check_bore(errors, measured, roles["gasket"], GASKET_BORE_MM, "gasket bore")
    _check_bore(errors, measured, roles["plate"], PLATE_BORE_MM, "plate bore")
    gasket_bore = roles["gasket"].get("bore")
    plate_bore = roles["plate"].get("bore")
    if gasket_bore is not None and plate_bore is not None:
        offset = math.hypot(
            gasket_bore["axis"][0] - plate_bore["axis"][0],
            gasket_bore["axis"][1] - plate_bore["axis"][1],
        )
        check_close(errors, "gasket and plate bore alignment", offset, 0.0, LINEAR_TOL_MM, "mm")
        measured.append(f"bore axis offset {offset:.4f} mm")

    ran.append(CHECKS[8])
    blank_bores = _axial_cylinders(roles["blank"]["solid"], roles["blank"]["center"], minimum_diameter=30.0)
    if blank_bores:
        errors.append(f"blank flange: expected no centre bore, found {len(blank_bores)} axial cylinder(s)")
    measured.append(f"blank axial bores {len(blank_bores)}")

    ran.append(CHECKS[9])
    _check_volume(errors, measured, roles["blank"], None, BLANK_THICKNESS_MM, "blank flange")
    _check_volume(errors, measured, roles["gasket"], GASKET_BORE_MM, GASKET_THICKNESS_MM, "gasket")
    _check_volume(errors, measured, roles["plate"], PLATE_BORE_MM, PLATE_THICKNESS_MM, "plate flange")

    _report(spec_path, ran, errors, measured)
    return errors


def _roles(solids, errors: list[str]) -> dict[str, dict] | None:
    by_thickness = {
        BLANK_THICKNESS_MM: "blank",
        GASKET_THICKNESS_MM: "gasket",
        PLATE_THICKNESS_MM: "plate",
    }
    roles: dict[str, dict] = {}
    for solid in solids:
        bounds = solid.bounding_box()
        thickness = bounds.max.Z - bounds.min.Z
        role = None
        for expected, name in by_thickness.items():
            if abs(thickness - expected) <= LINEAR_TOL_MM:
                role = name
                break
        if role is None:
            errors.append(f"solid thickness {thickness:.4f} mm is not 18, 2, or 19 mm")
            continue
        if role in roles:
            errors.append(f"more than one solid matches the {role}")
            continue
        center = (
            (bounds.min.X + bounds.max.X) / 2.0,
            (bounds.min.Y + bounds.max.Y) / 2.0,
            (bounds.min.Z + bounds.max.Z) / 2.0,
        )
        roles[role] = {
            "solid": solid,
            "bounds": bounds,
            "thickness": thickness,
            "center": center,
        }
    if len(roles) != PART_COUNT:
        return None
    return roles


def _check_stack_order(errors: list[str], measured: list[str], roles: dict[str, dict]) -> None:
    ordered = sorted(roles.values(), key=lambda role: role["bounds"].min.Z)
    middle = ordered[1]
    if abs(middle["thickness"] - GASKET_THICKNESS_MM) > LINEAR_TOL_MM:
        errors.append(
            f"the middle solid is {middle['thickness']:.4f} mm thick; the gasket belongs between the flanges"
        )
    for index, (left, right) in enumerate(zip(ordered, ordered[1:])):
        gap = right["bounds"].min.Z - left["bounds"].max.Z
        check_close(errors, f"face gap {index}", gap, 0.0, LINEAR_TOL_MM, "mm")
        measured.append(f"face gap {index} {gap:.4f} mm")
    for name in ("blank", "gasket", "plate"):
        bounds = roles[name]["bounds"]
        measured.append(
            f"{name} z {bounds.min.Z:.4f} to {bounds.max.Z:.4f} mm, thickness {roles[name]['thickness']:.4f} mm"
        )


def _bolt_holes(solid, center: tuple[float, float, float]) -> list[dict]:
    holes = []
    for face in cylindrical_faces(solid):
        direction = unit(face["direction"])
        if abs(direction[2]) < 0.99:
            continue
        diameter = face["radius"] * 2.0
        if abs(diameter - HOLE_DIAMETER_MM) > DIAMETER_TOL_MM:
            continue
        axis_x = face["position"][0]
        axis_y = face["position"][1]
        radius = math.hypot(axis_x - center[0], axis_y - center[1])
        angle = math.atan2(axis_y - center[1], axis_x - center[0])
        holes.append({"diameter": diameter, "radius": radius, "angle": angle, "xy": (axis_x, axis_y)})
    return holes


def _check_alignment(errors: list[str], measured: list[str], roles: dict[str, dict]) -> None:
    reference = roles["blank"]["holes"]
    worst = 0.0
    for name in ("gasket", "plate"):
        others = roles[name]["holes"]
        used: set[int] = set()
        for hole_index, hole in enumerate(reference):
            best = None
            best_error = None
            for other_index, other in enumerate(others):
                if other_index in used:
                    continue
                error = math.hypot(hole["xy"][0] - other["xy"][0], hole["xy"][1] - other["xy"][1])
                if best_error is None or error < best_error:
                    best = other_index
                    best_error = error
            if best is None or best_error is None:
                errors.append(f"{name}: no bolt hole to align with blank hole {hole_index}")
                continue
            used.add(best)
            worst = max(worst, best_error)
            check_close(
                errors,
                f"{name} bolt hole {hole_index} alignment",
                best_error,
                0.0,
                LINEAR_TOL_MM,
                "mm",
            )
    measured.append(f"worst bolt-hole alignment {worst:.4f} mm")


def _check_bore(errors: list[str], measured: list[str], role: dict, diameter: float, label: str) -> None:
    found = _axial_cylinders(role["solid"], role["center"], minimum_diameter=30.0)
    matches = [face for face in found if abs(face["diameter"] - diameter) <= DIAMETER_TOL_MM]
    if len(matches) != 1:
        errors.append(f"{label}: expected 1 cylinder of diameter {diameter:.3f} mm, found {len(matches)}")
        return
    bore = matches[0]
    role["bore"] = bore
    check_close(errors, f"{label} diameter", bore["diameter"], diameter, DIAMETER_TOL_MM, "mm")
    offset = math.hypot(bore["axis"][0] - role["center"][0], bore["axis"][1] - role["center"][1])
    check_close(errors, f"{label} on the joint axis", offset, 0.0, LINEAR_TOL_MM, "mm")
    measured.append(f"{label} diameter {bore['diameter']:.4f} mm")


def _axial_cylinders(solid, center: tuple[float, float, float], minimum_diameter: float) -> list[dict]:
    found = []
    for face in cylindrical_faces(solid):
        direction = unit(face["direction"])
        if abs(direction[2]) < 0.99:
            continue
        diameter = face["radius"] * 2.0
        if diameter < minimum_diameter or abs(diameter - OUTSIDE_DIAMETER_MM) <= DIAMETER_TOL_MM:
            continue
        axis = (face["position"][0], face["position"][1])
        if math.hypot(axis[0] - center[0], axis[1] - center[1]) > LINEAR_TOL_MM:
            continue
        found.append({"diameter": diameter, "axis": axis})
    return found


def _check_volume(
    errors: list[str],
    measured: list[str],
    role: dict,
    bore: float | None,
    thickness: float,
    label: str,
) -> None:
    plate = {
        "circular_plate": {
            "outside_diameter": OUTSIDE_DIAMETER_MM,
            "thickness": thickness,
            "bolt_circle": {
                "diameter": BOLT_CIRCLE_DIAMETER_MM,
                "hole_diameter": HOLE_DIAMETER_MM,
                "count": HOLE_COUNT,
            },
        }
    }
    if bore is not None:
        plate["circular_plate"]["bore"] = bore
    expected = expected_volume_mm3(plate)
    actual = float(role["solid"].volume)
    check_close(errors, f"{label} volume", actual, expected, VOLUME_TOL_MM3, "mm^3")
    measured.append(f"{label} volume {actual:.4f} mm^3, oracle {expected:.4f} mm^3")


def _adjacent_degrees(angles: list[float]) -> list[float]:
    if not angles:
        return []
    ordered = sorted(angles)
    ordered.append(ordered[0] + 2.0 * math.pi)
    return [(ordered[index + 1] - ordered[index]) * 180.0 / math.pi for index in range(len(ordered) - 1)]


def _report(spec_path, checks, errors, measured) -> None:
    print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)


if __name__ == "__main__":
    failures = validate_flange_joint()
    if failures:
        raise SystemExit(1)
