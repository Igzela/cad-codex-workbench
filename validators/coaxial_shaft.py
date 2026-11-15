"""Geometry checks for a coaxial shaft. Expectations come from the segment list."""

from __future__ import annotations

from pathlib import Path

from cadquery.scripts.coaxial_shaft import expected_volume_mm3, parse_coaxial_shaft
from validators.common.geometry import (
    closest_point_on_first,
    dot,
    line_distance,
    nearest_axis_point,
    scale,
    unit,
)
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


def validate_coaxial_shaft_step(spec_path: Path, step_path: Path) -> list[str]:
    spec = load_spec(spec_path)
    shaft = parse_coaxial_shaft(spec)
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
    max_diameter = max(segment["diameter"] for segment in shaft["segments"])
    total_length = sum(segment["length"] for segment in shaft["segments"])
    expected_size = sorted((max_diameter, max_diameter, total_length))
    for index, (actual, expected) in enumerate(zip(size, expected_size, strict=True), start=1):
        check_close(errors, f"sorted bounding box side {index}", actual, expected, LINEAR_TOL_MM, "mm")
    measured.append("sorted bounding box " + " x ".join(f"{value:.4f}" for value in size) + " mm")

    checks.append("no conical face")
    cones = list(solid.faces().filter_by(GeomType.CONE))
    if cones:
        errors.append(f"found {len(cones)} conical faces; this shaft has no chamfer")

    axial, crossed = _split_cylinders(cylindrical_faces(solid))
    checks.append("segment diameters and lengths")
    segments = _group_axial(axial)
    if len(segments) != len(shaft["segments"]):
        errors.append(f"expected {len(shaft['segments'])} diameters, found {len(segments)}")
    else:
        for index, (measured_segment, spec_segment) in enumerate(zip(segments, shaft["segments"], strict=True), start=1):
            check_close(
                errors,
                f"segment {index} diameter",
                measured_segment["diameter"],
                spec_segment["diameter"],
                DIAMETER_TOL_MM,
                "mm",
            )
            check_close(
                errors,
                f"segment {index} length",
                measured_segment["length"],
                spec_segment["length"],
                LINEAR_TOL_MM,
                "mm",
            )
        measured.append(
            "segments "
            + ", ".join(
                f"Ø{segment['diameter']:.4f} x {segment['length']:.4f}" for segment in segments
            )
            + " mm from the free end"
        )

    if shaft["cross_hole"] is None:
        checks.append("no cross hole")
        if crossed:
            errors.append(f"spec has no cross hole, found {len(crossed)} non-axial cylinder(s)")
    else:
        checks.append("cross-hole axis")
        groups = _cluster(crossed)
        if len(groups) != 1:
            errors.append(f"expected 1 cross hole, found {len(groups)}")
        elif not axial:
            errors.append("could not find the shaft axis")
        else:
            hole = groups[0]
            check_close(
                errors,
                "cross-hole diameter",
                hole["diameter"],
                shaft["cross_hole"]["diameter"],
                DIAMETER_TOL_MM,
                "mm",
            )
            shaft_direction = unit(axial[0]["direction"])
            if shaft_direction[2] < 0:
                shaft_direction = scale(shaft_direction, -1.0)
            shaft_origin = nearest_axis_point(axial[0]["position"], shaft_direction)
            closest = closest_point_on_first(
                shaft_origin, shaft_direction, hole["position"], hole["direction"]
            )
            free_end = _min_projection(bounds, shaft_direction)
            distance = dot(closest, shaft_direction) - free_end
            radial = line_distance(shaft_origin, shaft_direction, hole["position"], hole["direction"])
            alignment = abs(dot(unit(hole["direction"]), shaft_direction))
            if alignment > 0.02:
                errors.append(
                    f"cross-hole axis is not perpendicular to the shaft; direction cosine {alignment:.4f}"
                )
            check_close(errors, "cross-hole distance from shaft axis", radial, 0.0, LINEAR_TOL_MM, "mm")
            check_close(
                errors,
                "cross-hole distance from the free end",
                distance,
                shaft["cross_hole"]["distance_from_free_end"],
                LINEAR_TOL_MM,
                "mm",
            )
            measured.append(
                f"cross hole Ø{hole['diameter']:.4f} mm at {distance:.4f} mm from the free end"
            )

    checks.append("analytical volume")
    volume = float(solid.volume)
    check_close(errors, "volume", volume, expected_volume_mm3(spec), VOLUME_TOL_MM3, "mm^3")
    measured.append(f"volume {volume:.4f} mm^3")
    print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)
    return errors


def _split_cylinders(records: list[dict]) -> tuple[list[dict], list[dict]]:
    axial = []
    crossed = []
    for record in records:
        direction = unit(record["direction"])
        if abs(direction[2]) >= 0.99:
            axial.append(record)
        else:
            crossed.append(record)
    return axial, crossed


def _group_axial(records: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for record in records:
        z0, z1 = record["z_span"]
        match = None
        for group in groups:
            if abs(group["radius"] - record["radius"]) <= 1e-4:
                match = group
                break
        if match is None:
            groups.append({"radius": record["radius"], "z0": z0, "z1": z1})
        else:
            match["z0"] = min(match["z0"], z0)
            match["z1"] = max(match["z1"], z1)
    groups.sort(key=lambda group: group["z0"])
    return [
        {"diameter": 2.0 * group["radius"], "length": group["z1"] - group["z0"]}
        for group in groups
    ]


def _cluster(records: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for record in records:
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
            groups.append(
                {
                    "radius": record["radius"],
                    "diameter": 2.0 * record["radius"],
                    "position": record["position"],
                    "direction": record["direction"],
                }
            )
    return groups


def _min_projection(bounds, direction) -> float:
    direction = unit(direction)
    values = []
    for x in (bounds.min.X, bounds.max.X):
        for y in (bounds.min.Y, bounds.max.Y):
            for z in (bounds.min.Z, bounds.max.Z):
                values.append(dot((x, y, z), direction))
    return min(values)
