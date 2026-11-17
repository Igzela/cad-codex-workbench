"""Dimension checks for an enclosure STEP file.

Tolerances are absolute. The builder is deterministic and the STEP round-trip
matches the analytical volume far inside these limits; the limits are the
acceptance band, not a claim about manufacturing tolerance.
"""

from __future__ import annotations

from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadquery.scripts.enclosure import expected_volume_mm3
from validators.common.reporting import ENCLOSURE_NOT_RUN, print_geometry_report
from validators.common.spec_loader import load_spec, part_family


SPEC_PATH = REPO_ROOT / "specs/examples/housing_v1.yaml"
STEP_PATH = REPO_ROOT / "outputs/housing_v1.step"

LINEAR_TOL_MM = 0.02
DIAMETER_TOL_MM = 0.02
VOLUME_TOL_MM3 = 0.5


def validate_step(spec_path: Path = SPEC_PATH, step_path: Path = STEP_PATH) -> list[str]:
    spec = load_spec(spec_path)
    family = part_family(spec)
    if family == "kerosene_cooler":
        from validators.kerosene_cooler import validate_cooler_step
        return validate_cooler_step(spec_path, step_path)
    if family == "circular_plate":
        from validators.circular_plate import validate_circular_plate_step

        return validate_circular_plate_step(spec_path, step_path)
    if family == "rectangular_plate":
        from validators.rectangular_plate import validate_rectangular_plate_step

        return validate_rectangular_plate_step(spec_path, step_path)
    if family == "coaxial_shaft":
        from validators.coaxial_shaft import validate_coaxial_shaft_step

        return validate_coaxial_shaft_step(spec_path, step_path)
    if family == "inside_corner_bracket":
        from validators.inside_corner_bracket import validate_bracket_step

        return validate_bracket_step(spec_path, step_path)
    if family == "assembly":
        from validators.assembly_checks import validate_assembly

        errors = list(validate_assembly(spec_path, step_path))
        if spec.get("part", {}).get("name") == "dn50_pn16_flange_closure":
            from validators.flange_joint import validate_flange_joint

            errors.extend(validate_flange_joint(spec_path, step_path))
        return errors
    if family == "shaft_in_pillow_blocks":
        from validators.shaft_in_pillow_blocks import validate_shaft_support_step

        return validate_shaft_support_step(spec_path, step_path)
    report = measure_step(spec_path, step_path)
    _print_enclosure_step(spec_path, report)
    return list(report["errors"])


def measure_step(spec_path: Path = SPEC_PATH, step_path: Path = STEP_PATH) -> dict:
    """Measure a STEP file and compare it with the spec. Always returns a report."""
    spec = load_spec(spec_path)
    errors: list[str] = []
    family = part_family(spec)
    if family != "enclosure":
        return {
            "errors": [f"measure_step checks an enclosure; spec family is {family!r}"],
            "spec": spec,
        }
    if not step_path.exists():
        return {"errors": [f"STEP file does not exist: {step_path}"], "spec": spec}

    try:
        from build123d import GeomType, import_step
    except ImportError as exc:
        return {"errors": [f"build123d is not installed: {exc}"], "spec": spec}

    try:
        shape = import_step(step_path)
    except Exception as exc:  # noqa: BLE001 - report the parser failure as a validation error
        return {"errors": [f"STEP could not be parsed: {exc}"], "spec": spec}

    solids = list(shape.solids())
    if len(solids) != 1:
        errors.append(f"Expected 1 solid, found {len(solids)}")
        return {"errors": errors, "spec": spec, "solid_count": len(solids)}
    solid = solids[0]
    if not solid.is_valid:
        errors.append("Imported solid is not valid")

    enclosure = spec["enclosure"]
    width = float(enclosure["outer_width"])
    height = float(enclosure["outer_height"])
    depth = float(enclosure["outer_depth"])
    wall = float(enclosure["wall_thickness"])
    corner_radius = float(enclosure["corner_radius"])

    bounds = solid.bounding_box()
    size = (bounds.max.X - bounds.min.X, bounds.max.Y - bounds.min.Y, bounds.max.Z - bounds.min.Z)
    bbox = {
        "min": [bounds.min.X, bounds.min.Y, bounds.min.Z],
        "max": [bounds.max.X, bounds.max.Y, bounds.max.Z],
        "size": [size[0], size[1], size[2]],
    }
    _expect_close(errors, "bounding box min x", bounds.min.X, 0.0, LINEAR_TOL_MM)
    _expect_close(errors, "bounding box min y", bounds.min.Y, 0.0, LINEAR_TOL_MM)
    _expect_close(errors, "bounding box min z", bounds.min.Z, 0.0, LINEAR_TOL_MM)
    _expect_close(errors, "bounding box size x", size[0], width, LINEAR_TOL_MM)
    _expect_close(errors, "bounding box size y", size[1], height, LINEAR_TOL_MM)
    _expect_close(errors, "bounding box size z", size[2], depth, LINEAR_TOL_MM)

    volume = float(solid.volume)
    expected = expected_volume_mm3(spec)
    if abs(volume - expected) > VOLUME_TOL_MM3:
        errors.append(
            f"Volume {volume:.6f} mm^3 differs from analytical {expected:.6f} mm^3 "
            f"by more than {VOLUME_TOL_MM3} mm^3"
        )

    cylinders = _cylinders(solid)
    used: set[int] = set()
    hole_reports = []
    for hole in spec["cable_gland_holes"]:
        hole_reports.append(_match_cable_hole(errors, cylinders, used, hole))

    standoffs = spec["pcb"]["standoffs"]
    boss_radius = float(standoffs["diameter"]) / 2.0
    pilot_radius = float(standoffs["hole_diameter"]) / 2.0
    boss_height = float(standoffs["height"])
    hole_depth = float(standoffs["hole_depth"])
    standoff_reports = []
    for index, position in enumerate(standoffs["positions"]):
        standoff_reports.append(
            _match_standoff(
                errors,
                solid,
                cylinders,
                used,
                index,
                float(position[0]),
                float(position[1]),
                boss_radius,
                pilot_radius,
                boss_height,
                hole_depth,
                wall,
            )
        )

    _match_fillets(errors, cylinders, used, corner_radius, "outer corner fillet")
    _match_fillets(errors, cylinders, used, corner_radius - wall, "inner corner fillet")
    walls = _wall_thickness(errors, solid, wall, depth, height)

    return {
        "errors": errors,
        "spec_path": str(spec_path),
        "step_path": str(step_path),
        "solid_count": 1,
        "is_valid": bool(solid.is_valid),
        "volume_mm3": volume,
        "expected_volume_mm3": expected,
        "bounding_box_mm": bbox,
        "wall_thickness_mm": walls,
        "cable_gland_holes": hole_reports,
        "standoffs": standoff_reports,
        "tolerances": {
            "linear_mm": LINEAR_TOL_MM,
            "diameter_mm": DIAMETER_TOL_MM,
            "volume_mm3": VOLUME_TOL_MM3,
        },
    }


def _cylinders(solid) -> list[dict]:
    from build123d import GeomType

    records = []
    for index, face in enumerate(solid.faces().filter_by(GeomType.CYLINDER)):
        axis = face.axis_of_rotation
        records.append(
            {
                "index": index,
                "radius": float(face.radius),
                "position": (float(axis.position.X), float(axis.position.Y), float(axis.position.Z)),
                "direction": (float(axis.direction.X), float(axis.direction.Y), float(axis.direction.Z)),
            }
        )
    return records


def _match_cable_hole(errors: list[str], cylinders: list[dict], used: set[int], hole: dict) -> dict:
    hole_id = str(hole["id"])
    radius = float(hole["diameter"]) / 2.0
    y = float(hole["center"][1])
    x = float(hole["center"][0])
    z = float(hole["z"])
    side = hole["side"]
    if side in {"left", "right"}:
        axis_name = "X"
        along = y
    else:
        axis_name = "Y"
        along = x
    match = _find_cylinder(
        cylinders,
        used,
        radius=radius,
        axis_name=axis_name,
        along_index=1 if axis_name == "X" else 0,
        along_value=along,
        z_value=z,
    )
    report = {
        "id": hole_id,
        "side": side,
        "diameter_mm": float(hole["diameter"]),
        "center_mm": [x, y, z],
        "found": match is not None,
    }
    if match is None:
        errors.append(
            f"Cable hole {hole_id}: no {axis_name}-axis cylinder of diameter "
            f"{hole['diameter']} mm at the spec center {[x, y, z]}"
        )
    else:
        report["measured_diameter_mm"] = match["radius"] * 2.0
        report["axis_point_mm"] = list(match["position"])
    return report


def _match_standoff(
    errors,
    solid,
    cylinders,
    used,
    index,
    x,
    y,
    boss_radius,
    pilot_radius,
    boss_height,
    hole_depth,
    wall,
) -> dict:
    boss = _find_cylinder(
        cylinders,
        used,
        radius=boss_radius,
        axis_name="Z",
        along_index=0,
        along_value=x,
        y_value=y,
    )
    pilot = _find_cylinder(
        cylinders,
        used,
        radius=pilot_radius,
        axis_name="Z",
        along_index=0,
        along_value=x,
        y_value=y,
    )
    label = f"standoff {index} at ({x:.3f}, {y:.3f})"
    if boss is None:
        errors.append(f"{label}: no vertical cylinder of diameter {boss_radius * 2.0:.3f} mm")
    if pilot is None:
        errors.append(f"{label}: no pilot cylinder of diameter {pilot_radius * 2.0:.3f} mm")

    top_z = _planar_z_near(solid, x, y, wall + boss_height, positive=True)
    pilot_z = _planar_z_near(solid, x, y, wall + boss_height - hole_depth, positive=True)
    if top_z is None:
        errors.append(f"{label}: no top face at z={wall + boss_height:.3f} mm")
    else:
        _expect_close(errors, f"{label} height", top_z - wall, boss_height, LINEAR_TOL_MM)
    if pilot_z is None:
        errors.append(
            f"{label}: no pilot bottom at z={wall + boss_height - hole_depth:.3f} mm"
        )
    else:
        measured_depth = (wall + boss_height) - pilot_z if top_z is not None else None
        if measured_depth is not None:
            _expect_close(errors, f"{label} hole_depth", measured_depth, hole_depth, LINEAR_TOL_MM)

    return {
        "index": index,
        "position_mm": [x, y],
        "diameter_mm": boss_radius * 2.0,
        "hole_diameter_mm": pilot_radius * 2.0,
        "top_z_mm": top_z,
        "pilot_bottom_z_mm": pilot_z,
        "boss_found": boss is not None,
        "pilot_found": pilot is not None,
    }


def _match_fillets(errors, cylinders, used, radius: float, label: str) -> None:
    found = 0
    for record in cylinders:
        if record["index"] in used:
            continue
        if abs(record["direction"][2]) < 0.99:
            continue
        if abs(record["radius"] - radius) > DIAMETER_TOL_MM / 2.0:
            continue
        used.add(record["index"])
        found += 1
    if found != 4:
        errors.append(f"Expected 4 {label} cylinders of radius {radius:.3f} mm, found {found}")


def _find_cylinder(
    cylinders,
    used,
    radius: float,
    axis_name: str,
    along_index: int,
    along_value: float,
    z_value: float | None = None,
    y_value: float | None = None,
) -> dict | None:
    axis_index = {"X": 0, "Y": 1, "Z": 2}[axis_name]
    best = None
    best_error = None
    for record in cylinders:
        if record["index"] in used:
            continue
        if abs(record["direction"][axis_index]) < 0.99:
            continue
        if abs(record["radius"] - radius) > DIAMETER_TOL_MM / 2.0:
            continue
        position = record["position"]
        error = abs(position[along_index] - along_value)
        if z_value is not None:
            error = max(error, abs(position[2] - z_value))
        if y_value is not None:
            error = max(error, abs(position[1] - y_value))
        if error > LINEAR_TOL_MM:
            continue
        if best_error is None or error < best_error:
            best = record
            best_error = error
    if best is not None:
        used.add(best["index"])
    return best


def _planar_z_near(solid, x: float, y: float, z: float, positive: bool) -> float | None:
    from build123d import GeomType

    best = None
    best_error = None
    for face in solid.faces().filter_by(GeomType.PLANE):
        normal = face.normal_at()
        if abs(abs(normal.Z) - 1.0) > 1e-3:
            continue
        if positive and normal.Z < 0.5:
            continue
        center = face.center()
        if abs(center.X - x) > 1.0 or abs(center.Y - y) > 1.0:
            continue
        error = abs(center.Z - z)
        if error > LINEAR_TOL_MM:
            continue
        if best_error is None or error < best_error:
            best = float(center.Z)
            best_error = error
    return best


def _wall_thickness(errors: list[str], solid, wall: float, depth: float, height: float) -> dict:
    from build123d import GeomType

    x_planes = []
    y_planes = []
    z_planes = []
    for face in solid.faces().filter_by(GeomType.PLANE):
        if face.area < 50.0:
            continue
        normal = face.normal_at()
        center = face.center()
        if abs(abs(normal.X) - 1.0) < 1e-3:
            x_planes.append(float(center.X))
        elif abs(abs(normal.Y) - 1.0) < 1e-3:
            y_planes.append(float(center.Y))
        elif abs(abs(normal.Z) - 1.0) < 1e-3:
            z_planes.append(float(center.Z))

    def span(values: list[float], low_target: float, high_target: float, label: str) -> float | None:
        if not values:
            errors.append(f"No planar faces found for {label}")
            return None
        low = min(values)
        high_candidates = [value for value in values if value > low + 0.5]
        if not high_candidates:
            errors.append(f"Could not find an inner face for {label}")
            return None
        high = min(high_candidates)
        thickness = high - low
        _expect_close(errors, f"{label} low face", low, low_target, LINEAR_TOL_MM)
        _expect_close(errors, f"{label} high face", high, high_target, LINEAR_TOL_MM)
        _expect_close(errors, label, thickness, wall, LINEAR_TOL_MM)
        return thickness

    left = span(x_planes, 0.0, wall, "left wall thickness")
    right_values = [-value for value in x_planes]
    # Reuse span on the mirrored coordinates so the outer face is the minimum.
    right = span(right_values, -max(x_planes), -(max(x_planes) - wall), "right wall thickness") if x_planes else None
    if x_planes and right is not None:
        # span() compared the mirrored targets. Report the positive thickness.
        right = abs(right)

    floor = None
    if z_planes:
        bottom = min(z_planes)
        inner = [value for value in z_planes if wall * 0.5 < value < depth - 0.5]
        if not inner:
            errors.append("Could not find the inner floor face")
        else:
            floor_z = min(inner)
            floor = floor_z - bottom
            _expect_close(errors, "outer bottom z", bottom, 0.0, LINEAR_TOL_MM)
            _expect_close(errors, "inner floor z", floor_z, wall, LINEAR_TOL_MM)
            _expect_close(errors, "floor thickness", floor, wall, LINEAR_TOL_MM)
    else:
        errors.append("No planar faces found for floor thickness")

    front_outer = _nearest_face(errors, y_planes, 0.0, "front outer y")
    front_inner = _nearest_face(errors, y_planes, wall, "front inner y")
    back_inner = _nearest_face(errors, y_planes, height - wall, "back inner y")
    back_outer = _nearest_face(errors, y_planes, height, "back outer y")
    front = None
    if front_outer is not None and front_inner is not None:
        front = front_inner - front_outer
        _expect_close(errors, "front wall thickness", front, wall, LINEAR_TOL_MM)
    back = None
    if back_outer is not None and back_inner is not None:
        back = back_outer - back_inner
        _expect_close(errors, "back wall thickness", back, wall, LINEAR_TOL_MM)

    return {
        "left_mm": left,
        "right_mm": right,
        "front_mm": front,
        "back_mm": back,
        "floor_mm": floor,
    }


def _nearest_face(errors: list[str], values: list[float], target: float, label: str) -> float | None:
    if not values:
        errors.append(f"No planar faces found for {label}")
        return None
    measured = min(values, key=lambda value: abs(value - target))
    _expect_close(errors, label, measured, target, LINEAR_TOL_MM)
    return measured


def _print_enclosure_step(spec_path: Path, report: dict) -> None:
    tolerances = [
        f"linear ±{LINEAR_TOL_MM:g} mm",
        f"diameter ±{DIAMETER_TOL_MM:g} mm",
        f"volume ±{VOLUME_TOL_MM3:g} mm^3",
    ]
    checks = ["STEP file exists"]
    if "volume_mm3" in report or report.get("solid_count") == 1:
        checks.extend(
            [
                "one valid solid",
                "bounding box at the origin",
                "analytical volume",
                "cable-hole cylinders",
                "standoff bosses and pilots",
                "outer and inner corner fillets",
                "left, right, and floor thickness",
                "front and back faces",
            ]
        )
    measured: list[str] = []
    if "volume_mm3" in report:
        measured.append(f"volume {report['volume_mm3']:.4f} mm^3")
    bbox = report.get("bounding_box_mm")
    if bbox and "size" in bbox:
        measured.append("bounding box " + " x ".join(f"{float(value):.4f}" for value in bbox["size"]) + " mm")
    walls = report.get("wall_thickness_mm") or {}
    for key, label in (
        ("left_mm", "left"),
        ("right_mm", "right"),
        ("front_mm", "front"),
        ("back_mm", "back"),
        ("floor_mm", "floor"),
    ):
        value = walls.get(key)
        if isinstance(value, (int, float)):
            measured.append(f"{label} wall {value:.4f} mm")
    print_geometry_report(
        spec_path,
        tolerances,
        checks,
        [str(error) for error in report.get("errors", [])],
        measured,
        not_run=ENCLOSURE_NOT_RUN,
    )


def _expect_close(errors: list[str], label: str, actual: float, expected: float, tolerance: float) -> None:
    if abs(actual - expected) > tolerance:
        errors.append(
            f"{label}: expected {expected:.4f} mm, measured {actual:.4f} mm, "
            f"tolerance {tolerance:.4f} mm"
        )


if __name__ == "__main__":
    if validate_step():
        raise SystemExit(1)
