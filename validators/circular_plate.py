"""Geometry checks for a circular plate. Expectations come from the spec fields."""

from __future__ import annotations

import math
from pathlib import Path

import ezdxf

from cadquery.scripts.circular_plate import expected_area_mm2, expected_volume_mm3, parse_circular_plate
from validators.common.dxf_rules import check_plain_drawing
from validators.common.geometry import dot, line_distance, nearest_axis_point, sub, unit
from validators.common.reporting import check_close, print_geometry_report
from validators.common.spec_loader import load_spec
from validators.common.step_faces import cylindrical_faces


LINEAR_TOL_MM = 0.05
DIAMETER_TOL_MM = 0.05
AREA_TOL_MM2 = 0.5
VOLUME_TOL_MM3 = 0.5
ANGLE_TOL_DEG = 0.05

TOLERANCES = [
    f"linear ±{LINEAR_TOL_MM:g} mm",
    f"diameter ±{DIAMETER_TOL_MM:g} mm",
    f"angle ±{ANGLE_TOL_DEG:g} deg",
    f"area ±{AREA_TOL_MM2:g} mm^2",
    f"volume ±{VOLUME_TOL_MM3:g} mm^3",
]


def validate_circular_plate_step(spec_path: Path, step_path: Path) -> list[str]:
    spec = load_spec(spec_path)
    plate = parse_circular_plate(spec)
    errors: list[str] = []
    checks = ["STEP file exists"]
    measured: list[str] = []
    if not step_path.exists():
        errors.append(f"STEP file does not exist: {step_path}")
        _report(spec_path, checks, errors, measured)
        return errors

    try:
        from build123d import GeomType, import_step
    except ImportError as exc:
        errors.append(f"build123d is not installed: {exc}")
        _report(spec_path, checks, errors, measured)
        return errors

    try:
        shape = import_step(step_path)
    except Exception as exc:  # noqa: BLE001 - report the parser failure
        errors.append(f"STEP could not be parsed: {exc}")
        _report(spec_path, checks, errors, measured)
        return errors

    checks.append("one valid solid")
    solids = list(shape.solids())
    if len(solids) != 1:
        errors.append(f"expected 1 solid, found {len(solids)}")
        _report(spec_path, checks, errors, measured)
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
    expected_size = sorted((plate["outside_diameter"], plate["outside_diameter"], plate["thickness"]))
    for index, (actual, expected) in enumerate(zip(size, expected_size, strict=True), start=1):
        check_close(errors, f"sorted bounding box side {index}", actual, expected, LINEAR_TOL_MM, "mm")
    measured.append("sorted bounding box " + " x ".join(f"{value:.4f}" for value in size) + " mm")

    cylinders = cylindrical_faces(solid)
    outside = [
        record
        for record in cylinders
        if abs(2.0 * record["radius"] - plate["outside_diameter"]) <= DIAMETER_TOL_MM
    ]
    checks.append("outside diameter")
    if not outside:
        errors.append(f"no cylinder of outside diameter {plate['outside_diameter']:.4f} mm")
        axis_direction = (0.0, 0.0, 1.0)
        axis_point = (0.0, 0.0, 0.0)
    else:
        axis_direction = unit(outside[0]["direction"])
        axis_point = nearest_axis_point(outside[0]["position"], axis_direction)
        measured.append(f"outside diameter {2.0 * outside[0]['radius']:.4f} mm")

    checks.append("thickness")
    offsets = _plane_offsets(solid, axis_direction, GeomType)
    if len(offsets) < 2:
        errors.append("could not find the two faces of the plate")
        thickness = None
    else:
        thickness = max(offsets) - min(offsets)
        check_close(errors, "thickness", thickness, plate["thickness"], LINEAR_TOL_MM, "mm")
        measured.append(f"thickness {thickness:.4f} mm")

    hole_records = [
        record
        for record in cylinders
        if abs(2.0 * record["radius"] - plate["outside_diameter"]) > DIAMETER_TOL_MM
    ]
    groups = _cluster(hole_records)
    bore_groups = []
    offset_groups = []
    for group in groups:
        distance = line_distance(axis_point, axis_direction, group["position"], group["direction"])
        group["radius_from_axis"] = distance
        if distance <= LINEAR_TOL_MM:
            bore_groups.append(group)
        else:
            offset_groups.append(group)

    if plate["bore"] is None:
        checks.append("no centre bore")
        if bore_groups:
            errors.append(f"spec has no bore, found {len(bore_groups)} coaxial hole(s)")
    else:
        checks.append("bore present")
        if len(bore_groups) != 1:
            errors.append(f"expected 1 centre bore, found {len(bore_groups)}")
        else:
            check_close(
                errors,
                "bore diameter",
                2.0 * bore_groups[0]["radius"],
                plate["bore"],
                DIAMETER_TOL_MM,
                "mm",
            )
            measured.append(f"bore diameter {2.0 * bore_groups[0]['radius']:.4f} mm")

    checks.append("hole count and diameters")
    if len(offset_groups) != len(plate["holes"]):
        errors.append(f"expected {len(plate['holes'])} holes off the axis, found {len(offset_groups)}")
    else:
        for index, (actual, expected) in enumerate(
            zip(
                sorted(2.0 * group["radius"] for group in offset_groups),
                sorted(hole["diameter"] for hole in plate["holes"]),
                strict=True,
            ),
            start=1,
        ):
            check_close(errors, f"hole {index} diameter", actual, expected, DIAMETER_TOL_MM, "mm")
        if offset_groups:
            measured.append(
                "hole diameters "
                + ", ".join(f"{2.0 * group['radius']:.4f}" for group in offset_groups)
                + " mm"
            )

    checks.append("radius from the axis")
    if len(offset_groups) == len(plate["holes"]):
        measured_radii = sorted(group["radius_from_axis"] for group in offset_groups)
        expected_radii = sorted(math.hypot(*hole["center"]) for hole in plate["holes"])
        for index, (actual, expected) in enumerate(zip(measured_radii, expected_radii, strict=True), start=1):
            check_close(errors, f"hole {index} radius from axis", actual, expected, LINEAR_TOL_MM, "mm")
        if measured_radii:
            measured.append("radius from axis " + ", ".join(f"{value:.4f}" for value in measured_radii) + " mm")

    if len(plate["holes"]) >= 2 and len(offset_groups) == len(plate["holes"]):
        checks.append("adjacent-hole angle")
        measured_gaps = _adjacent_degrees(
            [_angle_about(group["point"], axis_point, axis_direction) for group in offset_groups]
        )
        expected_gaps = _adjacent_degrees(
            [math.atan2(hole["center"][1], hole["center"][0]) for hole in plate["holes"]]
        )
        for index, (actual, expected) in enumerate(
            zip(sorted(measured_gaps), sorted(expected_gaps), strict=True), start=1
        ):
            check_close(errors, f"adjacent-hole angle {index}", actual, expected, ANGLE_TOL_DEG, "deg")
        measured.append(
            "adjacent-hole angles " + ", ".join(f"{value:.4f}" for value in sorted(measured_gaps)) + " deg"
        )

    checks.append("analytical area")
    checks.append("analytical volume")
    if thickness is not None:
        area = _face_area_at(solid, axis_direction, max(offsets), GeomType)
        check_close(errors, "net area", area, expected_area_mm2(spec), AREA_TOL_MM2, "mm^2")
        measured.append(f"net area {area:.4f} mm^2")
    volume = float(solid.volume)
    check_close(errors, "volume", volume, expected_volume_mm3(spec), VOLUME_TOL_MM3, "mm^3")
    measured.append(f"volume {volume:.4f} mm^3")

    _report(spec_path, checks, errors, measured)
    return errors


def validate_circular_plate_dxf(spec_path: Path, dxf_path: Path) -> list[str]:
    spec = load_spec(spec_path)
    plate = parse_circular_plate(spec)
    errors: list[str] = []
    checks = [
        "DXF file exists",
        "millimetre units",
        "no WALL, PCB, or STANDOFFS",
        "outside circle on OUTLINE",
        "holes on HOLES",
    ]
    measured: list[str] = []
    if not dxf_path.exists():
        errors.append(f"DXF file does not exist: {dxf_path}")
        _report(spec_path, checks, errors, measured, include_volume=False)
        return errors
    try:
        doc = ezdxf.readfile(dxf_path)
    except ezdxf.DXFError as exc:
        errors.append(f"DXF could not be parsed: {exc}")
        _report(spec_path, checks, errors, measured, include_volume=False)
        return errors

    check_plain_drawing(doc, errors)
    modelspace = doc.modelspace()
    unexpected = [entity.dxftype() for entity in modelspace if entity.dxftype() != "CIRCLE"]
    if unexpected:
        errors.append(f"expected only circles, found {sorted(set(unexpected))}")
    outline = [entity for entity in modelspace.query("CIRCLE") if entity.dxf.layer == "OUTLINE"]
    holes = [entity for entity in modelspace.query("CIRCLE") if entity.dxf.layer == "HOLES"]
    if len(outline) != 1:
        errors.append(f"expected 1 OUTLINE circle, found {len(outline)}")
        outline_radius = None
    else:
        center = outline[0].dxf.center
        outline_radius = float(outline[0].dxf.radius)
        check_close(errors, "outline center x", float(center.x), 0.0, LINEAR_TOL_MM, "mm")
        check_close(errors, "outline center y", float(center.y), 0.0, LINEAR_TOL_MM, "mm")
        check_close(
            errors,
            "outside diameter",
            2.0 * outline_radius,
            plate["outside_diameter"],
            DIAMETER_TOL_MM,
            "mm",
        )
        measured.append(f"outside diameter {2.0 * outline_radius:.4f} mm")

    bore_circles = []
    offset_circles = []
    for circle in holes:
        center = circle.dxf.center
        distance = math.hypot(float(center.x), float(center.y))
        record = {
            "diameter": 2.0 * float(circle.dxf.radius),
            "center": (float(center.x), float(center.y)),
            "radius_from_axis": distance,
        }
        if distance <= LINEAR_TOL_MM:
            bore_circles.append(record)
        else:
            offset_circles.append(record)

    if plate["bore"] is None:
        checks.append("no centre bore")
        if bore_circles:
            errors.append(f"spec has no bore, found {len(bore_circles)} centre circle(s) on HOLES")
    else:
        checks.append("bore present")
        if len(bore_circles) != 1:
            errors.append(f"expected 1 bore circle on HOLES, found {len(bore_circles)}")
        else:
            check_close(errors, "bore diameter", bore_circles[0]["diameter"], plate["bore"], DIAMETER_TOL_MM, "mm")
            measured.append(f"bore diameter {bore_circles[0]['diameter']:.4f} mm")

    checks.append("hole count and diameters")
    if len(offset_circles) != len(plate["holes"]):
        errors.append(f"expected {len(plate['holes'])} hole circles, found {len(offset_circles)}")
    else:
        for index, (actual, expected) in enumerate(
            zip(
                sorted(circle["diameter"] for circle in offset_circles),
                sorted(hole["diameter"] for hole in plate["holes"]),
                strict=True,
            ),
            start=1,
        ):
            check_close(errors, f"hole {index} diameter", actual, expected, DIAMETER_TOL_MM, "mm")

    checks.append("radius from the axis")
    if len(offset_circles) == len(plate["holes"]):
        for index, (actual, expected) in enumerate(
            zip(
                sorted(circle["radius_from_axis"] for circle in offset_circles),
                sorted(math.hypot(*hole["center"]) for hole in plate["holes"]),
                strict=True,
            ),
            start=1,
        ):
            check_close(errors, f"hole {index} radius from axis", actual, expected, LINEAR_TOL_MM, "mm")

    if len(plate["holes"]) >= 2 and len(offset_circles) == len(plate["holes"]):
        checks.append("adjacent-hole angle")
        measured_gaps = _adjacent_degrees(
            [math.atan2(circle["center"][1], circle["center"][0]) for circle in offset_circles]
        )
        expected_gaps = _adjacent_degrees(
            [math.atan2(hole["center"][1], hole["center"][0]) for hole in plate["holes"]]
        )
        for index, (actual, expected) in enumerate(
            zip(sorted(measured_gaps), sorted(expected_gaps), strict=True), start=1
        ):
            check_close(errors, f"adjacent-hole angle {index}", actual, expected, ANGLE_TOL_DEG, "deg")

    checks.append("analytical area")
    if outline_radius is not None:
        area = math.pi * outline_radius**2
        for circle in bore_circles + offset_circles:
            area -= math.pi * (circle["diameter"] / 2.0) ** 2
        check_close(errors, "net area", area, expected_area_mm2(spec), AREA_TOL_MM2, "mm^2")
        measured.append(f"net area {area:.4f} mm^2")

    _report(spec_path, checks, errors, measured, include_volume=False)
    return errors


def _cluster(records: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for record in records:
        point = nearest_axis_point(record["position"], record["direction"])
        match = None
        for group in groups:
            same_radius = abs(group["radius"] - record["radius"]) <= DIAMETER_TOL_MM / 2.0
            same_axis = (
                line_distance(group["position"], group["direction"], record["position"], record["direction"])
                <= LINEAR_TOL_MM
            )
            if same_radius and same_axis:
                match = group
                break
        if match is None:
            groups.append({**record, "point": point})
    return groups


def _plane_offsets(solid, direction, geom_type) -> list[float]:
    direction = unit(direction)
    offsets = []
    for face in solid.faces().filter_by(geom_type.PLANE):
        normal = face.normal_at()
        normal_vector = unit((float(normal.X), float(normal.Y), float(normal.Z)))
        if abs(abs(dot(normal_vector, direction)) - 1.0) > 1e-3:
            continue
        center = face.center()
        offsets.append(dot((float(center.X), float(center.Y), float(center.Z)), direction))
    return offsets


def _face_area_at(solid, direction, offset: float, geom_type) -> float:
    direction = unit(direction)
    area = 0.0
    for face in solid.faces().filter_by(geom_type.PLANE):
        normal = face.normal_at()
        normal_vector = unit((float(normal.X), float(normal.Y), float(normal.Z)))
        if abs(abs(dot(normal_vector, direction)) - 1.0) > 1e-3:
            continue
        center = face.center()
        face_offset = dot((float(center.X), float(center.Y), float(center.Z)), direction)
        if abs(face_offset - offset) <= LINEAR_TOL_MM:
            area += float(face.area)
    return area


def _angle_about(point, origin, direction) -> float:
    direction = unit(direction)
    reference = (1.0, 0.0, 0.0) if abs(direction[0]) < 0.9 else (0.0, 1.0, 0.0)
    x_axis = unit((
        direction[1] * reference[2] - direction[2] * reference[1],
        direction[2] * reference[0] - direction[0] * reference[2],
        direction[0] * reference[1] - direction[1] * reference[0],
    ))
    y_axis = (
        direction[1] * x_axis[2] - direction[2] * x_axis[1],
        direction[2] * x_axis[0] - direction[0] * x_axis[2],
        direction[0] * x_axis[1] - direction[1] * x_axis[0],
    )
    vector = sub(point, origin)
    return math.atan2(dot(vector, y_axis), dot(vector, x_axis))


def _adjacent_degrees(angles: list[float]) -> list[float]:
    if not angles:
        return []
    ordered = sorted(angles)
    ordered.append(ordered[0] + 2.0 * math.pi)
    return [(ordered[index + 1] - ordered[index]) * 180.0 / math.pi for index in range(len(ordered) - 1)]


def _report(spec_path, checks, errors, measured, include_volume: bool = True) -> None:
    tolerances = TOLERANCES if include_volume else [item for item in TOLERANCES if not item.startswith("volume")]
    print_geometry_report(spec_path, tolerances, checks, errors, measured)
