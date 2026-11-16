"""Geometry checks for a rounded rectangular plate profile."""

from __future__ import annotations

import math
from pathlib import Path

import ezdxf

from cadquery.scripts.rectangular_plate import expected_area_mm2, expected_volume_mm3, parse_rectangular_plate
from validators.common.dxf_rules import check_plain_drawing
from validators.common.geometry import bulge_radius, polyline_area
from validators.common.reporting import check_close, print_geometry_report
from validators.common.spec_loader import load_spec
from validators.common.step_faces import cylindrical_faces


LINEAR_TOL_MM = 0.05
DIAMETER_TOL_MM = 0.05
AREA_TOL_MM2 = 1.0
VOLUME_TOL_MM3 = 0.5

TOLERANCES = [
    f"linear ±{LINEAR_TOL_MM:g} mm",
    f"diameter ±{DIAMETER_TOL_MM:g} mm",
    f"area ±{AREA_TOL_MM2:g} mm^2",
]


def validate_rectangular_plate_dxf(spec_path: Path, dxf_path: Path) -> list[str]:
    spec = load_spec(spec_path)
    plate = parse_rectangular_plate(spec)
    errors: list[str] = []
    checks = [
        "DXF file exists",
        "millimetre units",
        "no WALL, PCB, or STANDOFFS",
        "one closed LWPOLYLINE with bulges on OUTLINE",
        "bounding box",
        "corner radius",
        "hole centres and diameters",
        "net area",
    ]
    measured: list[str] = []
    if not dxf_path.exists():
        errors.append(f"DXF file does not exist: {dxf_path}")
        print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
        return errors
    try:
        doc = ezdxf.readfile(dxf_path)
    except ezdxf.DXFError as exc:
        errors.append(f"DXF could not be parsed: {exc}")
        print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
        return errors

    check_plain_drawing(doc, errors)
    modelspace = doc.modelspace()
    unexpected = sorted({entity.dxftype() for entity in modelspace if entity.dxftype() not in {"LWPOLYLINE", "CIRCLE"}})
    if unexpected:
        errors.append(f"expected an outline polyline and hole circles, found {unexpected}")
    if list(modelspace.query("ARC")):
        errors.append("corner arcs must be bulges on the outline LWPOLYLINE, not separate ARC entities")
    polylines = [entity for entity in modelspace if entity.dxftype() == "LWPOLYLINE"]
    if len(polylines) != 1 or polylines[0].dxf.layer != "OUTLINE" or not polylines[0].closed:
        errors.append(f"expected 1 closed OUTLINE LWPOLYLINE, found {len(polylines)}")
        print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
        return errors

    points = [(float(point[0]), float(point[1]), float(point[2])) for point in polylines[0].get_points("xyb")]
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    check_close(errors, "outline min x", min(xs), 0.0, LINEAR_TOL_MM, "mm")
    check_close(errors, "outline min y", min(ys), 0.0, LINEAR_TOL_MM, "mm")
    check_close(errors, "outline width", max(xs) - min(xs), plate["width"], LINEAR_TOL_MM, "mm")
    check_close(errors, "outline height", max(ys) - min(ys), plate["height"], LINEAR_TOL_MM, "mm")
    measured.append(f"bounding box {max(xs) - min(xs):.4f} x {max(ys) - min(ys):.4f} mm")

    radii = []
    for index, point in enumerate(points):
        if abs(point[2]) <= 1e-9:
            continue
        nxt = points[(index + 1) % len(points)]
        radii.append(bulge_radius((point[0], point[1]), (nxt[0], nxt[1]), point[2]))
    if plate["corner_radius"] == 0:
        if radii:
            errors.append(f"expected sharp corners, found {len(radii)} bulges")
    else:
        if len(radii) != 4:
            errors.append(f"expected 4 corner bulges, found {len(radii)}")
        for index, radius in enumerate(radii, start=1):
            check_close(errors, f"corner radius {index}", radius, plate["corner_radius"], LINEAR_TOL_MM, "mm")
        if radii:
            measured.append("corner radius " + ", ".join(f"{radius:.4f}" for radius in radii) + " mm")

    circles = [entity for entity in modelspace.query("CIRCLE") if entity.dxf.layer == "HOLES"]
    if len(circles) != len(plate["holes"]):
        errors.append(f"expected {len(plate['holes'])} HOLES circles, found {len(circles)}")
    else:
        remaining = list(circles)
        for index, hole in enumerate(plate["holes"], start=1):
            target_x, target_y = hole["center"]
            match = min(
                remaining,
                key=lambda entity: math.hypot(float(entity.dxf.center.x) - target_x, float(entity.dxf.center.y) - target_y),
            )
            remaining.remove(match)
            center = match.dxf.center
            check_close(errors, f"hole {index} center x", float(center.x), target_x, LINEAR_TOL_MM, "mm")
            check_close(errors, f"hole {index} center y", float(center.y), target_y, LINEAR_TOL_MM, "mm")
            check_close(
                errors,
                f"hole {index} diameter",
                2.0 * float(match.dxf.radius),
                hole["diameter"],
                DIAMETER_TOL_MM,
                "mm",
            )
        measured.append(f"holes {len(circles)}")

    area = abs(polyline_area(points))
    for circle in circles:
        area -= math.pi * float(circle.dxf.radius) ** 2
    check_close(errors, "net area", area, expected_area_mm2(spec), AREA_TOL_MM2, "mm^2")
    measured.append(f"net area {area:.4f} mm^2")
    print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
    return errors


def validate_rectangular_plate_step(spec_path: Path, step_path: Path) -> list[str]:
    spec = load_spec(spec_path)
    plate = parse_rectangular_plate(spec)
    errors: list[str] = []
    tolerances = TOLERANCES + [f"volume ±{VOLUME_TOL_MM3:g} mm^3"]
    checks = ["STEP file exists"]
    measured: list[str] = []
    if plate["thickness"] is None:
        errors.append("rectangular_plate has no thickness; this spec is DXF only, not STEP")
        print_geometry_report(spec_path, tolerances, checks, errors, measured)
        return errors
    if not step_path.exists():
        errors.append(f"STEP file does not exist: {step_path}")
        print_geometry_report(spec_path, tolerances, checks, errors, measured)
        return errors
    try:
        from build123d import import_step
    except ImportError as exc:
        errors.append(f"build123d is not installed: {exc}")
        print_geometry_report(spec_path, tolerances, checks, errors, measured)
        return errors
    try:
        shape = import_step(step_path)
    except Exception as exc:  # noqa: BLE001 - report the parser failure
        errors.append(f"STEP could not be parsed: {exc}")
        print_geometry_report(spec_path, tolerances, checks, errors, measured)
        return errors

    checks.extend(["one valid solid", "sorted bounding box", "analytical volume"])
    solids = list(shape.solids())
    if len(solids) != 1:
        errors.append(f"expected 1 solid, found {len(solids)}")
        print_geometry_report(spec_path, tolerances, checks, errors, measured)
        return errors
    solid = solids[0]
    if not solid.is_valid:
        errors.append("imported solid is not valid")
    bounds = solid.bounding_box()
    size = sorted(
        (
            bounds.max.X - bounds.min.X,
            bounds.max.Y - bounds.min.Y,
            bounds.max.Z - bounds.min.Z,
        )
    )
    expected = sorted((plate["width"], plate["height"], plate["thickness"]))
    for index, (actual, target) in enumerate(zip(size, expected, strict=True), start=1):
        check_close(errors, f"sorted bounding box side {index}", actual, target, LINEAR_TOL_MM, "mm")
    volume = float(solid.volume)
    check_close(errors, "volume", volume, expected_volume_mm3(spec), VOLUME_TOL_MM3, "mm^3")
    measured.append("sorted bounding box " + " x ".join(f"{value:.4f}" for value in size) + " mm")
    measured.append(f"volume {volume:.4f} mm^3")
    checks.extend(["Z-axis hole cylinders", "vertical corner fillets"])
    _check_plate_cylinders(errors, measured, solid, plate)
    print_geometry_report(spec_path, tolerances, checks, errors, measured)
    return errors


def _check_plate_cylinders(errors: list[str], measured: list[str], solid, plate: dict) -> None:
    """Z-axis holes and the four corner fillets, in the lower-left plan frame."""
    records = _z_cylinders(solid)
    used: set[int] = set()
    for index, hole in enumerate(plate["holes"], start=1):
        center_x, center_y = hole["center"]
        match = _take_cylinder(records, used, center_x, center_y, hole["diameter"] / 2.0, DIAMETER_TOL_MM / 2.0)
        if match is None:
            errors.append(
                f"hole {index}: no Z-axis cylinder of diameter {hole['diameter']:.4f} mm "
                f"at ({center_x:.4f}, {center_y:.4f})"
            )
            continue
        check_close(errors, f"hole {index} center x", match["x"], center_x, LINEAR_TOL_MM, "mm")
        check_close(errors, f"hole {index} center y", match["y"], center_y, LINEAR_TOL_MM, "mm")
        check_close(errors, f"hole {index} diameter", match["radius"] * 2.0, hole["diameter"], DIAMETER_TOL_MM, "mm")
    measured.append(f"hole cylinders {len(plate['holes'])}")

    radius = plate["corner_radius"]
    if radius == 0:
        measured.append("corner fillets 0")
    else:
        corners = (
            (radius, radius),
            (plate["width"] - radius, radius),
            (plate["width"] - radius, plate["height"] - radius),
            (radius, plate["height"] - radius),
        )
        for index, (center_x, center_y) in enumerate(corners, start=1):
            match = _take_cylinder(records, used, center_x, center_y, radius, LINEAR_TOL_MM)
            if match is None:
                errors.append(
                    f"corner fillet {index}: no vertical cylinder of radius {radius:.4f} mm "
                    f"at ({center_x:.4f}, {center_y:.4f})"
                )
                continue
            check_close(errors, f"corner fillet {index} center x", match["x"], center_x, LINEAR_TOL_MM, "mm")
            check_close(errors, f"corner fillet {index} center y", match["y"], center_y, LINEAR_TOL_MM, "mm")
            check_close(errors, f"corner fillet {index} radius", match["radius"], radius, LINEAR_TOL_MM, "mm")
        measured.append(f"corner fillets {len(corners)}")

    for index, record in enumerate(records):
        if index in used:
            continue
        errors.append(
            f"unexpected Z-axis cylinder of diameter {record['radius'] * 2.0:.4f} mm "
            f"at ({record['x']:.4f}, {record['y']:.4f})"
        )


def _z_cylinders(solid) -> list[dict[str, float]]:
    found: list[dict[str, float]] = []
    for face in cylindrical_faces(solid):
        if abs(face["direction"][2]) < 0.99:
            continue
        x = float(face["position"][0])
        y = float(face["position"][1])
        radius = float(face["radius"])
        if any(
            max(abs(item["x"] - x), abs(item["y"] - y)) <= LINEAR_TOL_MM
            and abs(item["radius"] - radius) <= LINEAR_TOL_MM
            for item in found
        ):
            continue
        found.append({"x": x, "y": y, "radius": radius})
    return found


def _take_cylinder(
    records: list[dict[str, float]],
    used: set[int],
    x: float,
    y: float,
    radius: float,
    radius_tolerance: float,
) -> dict[str, float] | None:
    best_index = None
    best_error = None
    for index, record in enumerate(records):
        if index in used:
            continue
        center_error = max(abs(record["x"] - x), abs(record["y"] - y))
        radius_error = abs(record["radius"] - radius)
        if center_error > LINEAR_TOL_MM or radius_error > radius_tolerance:
            continue
        error = max(center_error, radius_error)
        if best_error is None or error < best_error:
            best_index = index
            best_error = error
    if best_index is None:
        return None
    used.add(best_index)
    return records[best_index]
