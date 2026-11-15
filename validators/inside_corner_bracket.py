"""Geometry checks for the 90 degree inside-corner bracket."""

from __future__ import annotations

from pathlib import Path

import ezdxf

from cadquery.scripts.inside_corner_bracket import expected_volume_mm3, parse_inside_corner_bracket
from validators.common.dxf_rules import check_plain_drawing
from validators.common.geometry import nearest_axis_point, norm, sub, unit
from validators.common.reporting import check_close, print_geometry_report
from validators.common.spec_loader import load_spec
from validators.common.step_faces import cylindrical_faces


LINEAR_TOL_MM = 0.05
DIAMETER_TOL_MM = 0.05
VOLUME_TOL_MM3 = 0.5

TOLERANCES = [
    f"linear ±{LINEAR_TOL_MM:g} mm",
    f"diameter ±{DIAMETER_TOL_MM:g} mm",
    f"volume ±{VOLUME_TOL_MM3:g} mm^3",
]
DXF_TOLERANCES = [
    f"linear ±{LINEAR_TOL_MM:g} mm",
    f"diameter ±{DIAMETER_TOL_MM:g} mm",
]


def validate_bracket_step(spec_path: Path, step_path: Path) -> list[str]:
    spec = load_spec(spec_path)
    bracket = parse_inside_corner_bracket(spec)
    errors: list[str] = []
    checks = ["STEP file exists"]
    measured: list[str] = []
    if not step_path.exists():
        errors.append(f"STEP file does not exist: {step_path}")
        print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
        return errors
    try:
        from build123d import GeomType, import_step
    except ImportError as exc:
        errors.append(f"build123d is not installed: {exc}")
        print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
        return errors
    try:
        shape = import_step(step_path)
    except Exception as exc:  # noqa: BLE001 - report the parser failure
        errors.append(f"STEP could not be parsed: {exc}")
        print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
        return errors

    checks.append("one valid solid")
    solids = list(shape.solids())
    if len(solids) != 1:
        errors.append(f"expected 1 solid, found {len(solids)}")
        print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
        return errors
    solid = solids[0]
    if not solid.is_valid:
        errors.append("imported solid is not valid")

    checks.append("sorted bounding box")
    bounds = solid.bounding_box()
    size = sorted(
        (
            bounds.max.X - bounds.min.X,
            bounds.max.Y - bounds.min.Y,
            bounds.max.Z - bounds.min.Z,
        )
    )
    expected_size = sorted((bracket["leg_length"], bracket["leg_length"], bracket["width"]))
    for index, (actual, expected) in enumerate(zip(size, expected_size, strict=True), start=1):
        check_close(errors, f"sorted bounding box side {index}", actual, expected, LINEAR_TOL_MM, "mm")
    measured.append("sorted bounding box " + " x ".join(f"{value:.4f}" for value in size) + " mm")

    checks.append("thickness")
    x_thickness = _closest_separation(_offsets(solid, 0, GeomType))
    z_thickness = _closest_separation(_offsets(solid, 2, GeomType))
    if x_thickness is None:
        errors.append("vertical leg thickness was not found on the X faces")
    else:
        check_close(errors, "vertical leg thickness", x_thickness, bracket["thickness"], LINEAR_TOL_MM, "mm")
    if z_thickness is None:
        errors.append("horizontal leg thickness was not found on the Z faces")
    else:
        check_close(errors, "horizontal leg thickness", z_thickness, bracket["thickness"], LINEAR_TOL_MM, "mm")
    if x_thickness is not None and z_thickness is not None:
        measured.append(f"thickness {x_thickness:.4f} mm and {z_thickness:.4f} mm")

    checks.append("four hole diameters")
    checks.append("pitch and end distance")
    checks.append("side offset")
    holes = _hole_groups(cylindrical_faces(solid))
    if len(holes) != 4:
        errors.append(f"expected 4 holes, found {len(holes)}")
    else:
        for index, hole in enumerate(holes, start=1):
            check_close(errors, f"hole {index} diameter", hole["diameter"], bracket["hole_diameter"], DIAMETER_TOL_MM, "mm")
        horizontal = [hole for hole in holes if abs(hole["direction"][2]) >= 0.99]
        vertical = [hole for hole in holes if abs(hole["direction"][0]) >= 0.99]
        if len(horizontal) != 2 or len(vertical) != 2:
            errors.append(f"expected 2 holes on each leg, found {len(horizontal)} and {len(vertical)}")
        else:
            _check_leg(
                errors,
                sorted(hole["point"][0] for hole in horizontal),
                bracket,
                "horizontal leg",
            )
            _check_leg(
                errors,
                sorted(hole["point"][2] for hole in vertical),
                bracket,
                "vertical leg",
            )
            for hole in holes:
                check_close(errors, "hole side offset", hole["point"][1], bracket["side_offset"], LINEAR_TOL_MM, "mm")
            measured.append(
                "hole stations "
                + ", ".join(f"{station:.4f}" for station in sorted(hole["point"][0] for hole in horizontal))
                + " mm"
            )

    checks.append("analytical volume")
    volume = float(solid.volume)
    check_close(errors, "volume", volume, expected_volume_mm3(spec), VOLUME_TOL_MM3, "mm^3")
    measured.append(f"volume {volume:.4f} mm^3")
    print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
    return errors


def validate_bracket_dxf(spec_path: Path, dxf_path: Path) -> list[str]:
    """DXF of one leg: the leg in the XY plane."""
    spec = load_spec(spec_path)
    bracket = parse_inside_corner_bracket(spec)
    errors: list[str] = []
    checks = [
        "DXF file exists",
        "millimetre units",
        "no WALL, PCB, or STANDOFFS",
        "one closed leg outline",
        "bounding box",
        "two hole diameters",
        "pitch and end distance",
        "side offset",
    ]
    measured: list[str] = []
    if not dxf_path.exists():
        errors.append(f"DXF file does not exist: {dxf_path}")
        print_geometry_report(spec_path, DXF_TOLERANCES, checks, errors, measured)
        return errors
    try:
        doc = ezdxf.readfile(dxf_path)
    except ezdxf.DXFError as exc:
        errors.append(f"DXF could not be parsed: {exc}")
        print_geometry_report(spec_path, DXF_TOLERANCES, checks, errors, measured)
        return errors

    check_plain_drawing(doc, errors)
    modelspace = doc.modelspace()
    unexpected = sorted({entity.dxftype() for entity in modelspace if entity.dxftype() not in {"LWPOLYLINE", "CIRCLE"}})
    if unexpected:
        errors.append(f"expected a leg outline and hole circles, found {unexpected}")
    polylines = [entity for entity in modelspace if entity.dxftype() == "LWPOLYLINE"]
    if len(polylines) != 1 or polylines[0].dxf.layer != "OUTLINE" or not polylines[0].closed:
        errors.append(f"expected 1 closed OUTLINE LWPOLYLINE, found {len(polylines)}")
    else:
        points = [(float(point[0]), float(point[1])) for point in polylines[0].get_points("xy")]
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        check_close(errors, "leg outline width", max(xs) - min(xs), bracket["leg_length"], LINEAR_TOL_MM, "mm")
        check_close(errors, "leg outline height", max(ys) - min(ys), bracket["width"], LINEAR_TOL_MM, "mm")
        measured.append(f"leg outline {max(xs) - min(xs):.4f} x {max(ys) - min(ys):.4f} mm")

    circles = [entity for entity in modelspace.query("CIRCLE") if entity.dxf.layer == "HOLES"]
    if len(circles) != 2:
        errors.append(f"expected 2 holes on the leg drawing, found {len(circles)}")
    else:
        for index, circle in enumerate(circles, start=1):
            check_close(
                errors,
                f"hole {index} diameter",
                2.0 * float(circle.dxf.radius),
                bracket["hole_diameter"],
                DIAMETER_TOL_MM,
                "mm",
            )
        stations = sorted(float(circle.dxf.center.x) for circle in circles)
        _check_leg(errors, stations, bracket, "leg drawing")
        for circle in circles:
            check_close(
                errors,
                "hole side offset",
                float(circle.dxf.center.y),
                bracket["side_offset"],
                LINEAR_TOL_MM,
                "mm",
            )
        measured.append("hole stations " + ", ".join(f"{station:.4f}" for station in stations) + " mm")

    print_geometry_report(spec_path, DXF_TOLERANCES, checks, errors, measured)
    return errors


def _offsets(solid, axis_index: int, geom_type) -> list[float]:
    offsets = []
    for face in solid.faces().filter_by(geom_type.PLANE):
        normal = face.normal_at()
        components = (abs(float(normal.X)), abs(float(normal.Y)), abs(float(normal.Z)))
        if components[axis_index] < 0.99:
            continue
        center = face.center()
        point = (float(center.X), float(center.Y), float(center.Z))
        offsets.append(point[axis_index])
    return offsets


def _closest_separation(offsets: list[float]) -> float | None:
    """Smallest gap between distinct parallel faces."""
    gaps = [
        abs(first - second)
        for index, first in enumerate(offsets)
        for second in offsets[index + 1 :]
        if abs(first - second) > 1e-6
    ]
    if not gaps:
        return None
    return min(gaps)


def _hole_groups(records: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for record in records:
        direction = unit(record["direction"])
        point = nearest_axis_point(record["position"], direction)
        hole = {"diameter": 2.0 * record["radius"], "point": point, "direction": direction}
        match = None
        for group in groups:
            if abs(group["diameter"] - hole["diameter"]) > DIAMETER_TOL_MM:
                continue
            if norm(sub(group["point"], hole["point"])) <= LINEAR_TOL_MM:
                match = group
                break
        if match is None:
            groups.append(hole)
    return groups


def _check_leg(errors: list[str], stations: list[float], bracket: dict, label: str) -> None:
    if len(stations) != 2:
        errors.append(f"{label}: expected 2 holes, found {len(stations)}")
        return
    near, far = stations
    check_close(errors, f"{label} pitch", far - near, bracket["pitch"], LINEAR_TOL_MM, "mm")
    check_close(errors, f"{label} end distance", near, bracket["end_distance"], LINEAR_TOL_MM, "mm")
    check_close(
        errors,
        f"{label} far end distance",
        bracket["leg_length"] - far,
        bracket["end_distance"],
        LINEAR_TOL_MM,
        "mm",
    )
