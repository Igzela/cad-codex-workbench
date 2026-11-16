"""Geometry checks for the shaft carried by two pillow blocks.

The numbers below are the published assembly. They are not read from the YAML.
The generator may use the same source, and a change to the spec does not move
these targets.

Pillow block: https://solidworksclub.com/exercises/intermediate/pillow-block/
Stepped shaft: https://solidworksclub.com/exercises/basic/stepped-shaft/
Assembly: https://solidworksclub.com/exercises/intermediate/shaft-in-pillow-blocks/

The published shaft volume of 56487.93 mm³ includes a 1 mm chamfer on each end.
Those chamfers are not cut, so the shaft check uses the plain cylinders.
"""

from __future__ import annotations

import math
from pathlib import Path

import ezdxf

from validators.common.dxf_rules import check_plain_drawing
from validators.common.geometry import Vec3, cross, dot, line_distance, scale, sub, unit
from validators.common.reporting import check_close, print_geometry_report
from validators.common.spec_loader import load_spec, part_family


LINEAR_TOL_MM = 0.05
DIAMETER_TOL_MM = 0.05
ANGLE_TOL_DEG = 0.05
AREA_TOL_MM2 = 0.5
VOLUME_TOL_MM3 = 0.5

TOLERANCES = [
    f"linear ±{LINEAR_TOL_MM:g} mm",
    f"diameter ±{DIAMETER_TOL_MM:g} mm",
    f"angle ±{ANGLE_TOL_DEG:g} deg",
    f"area ±{AREA_TOL_MM2:g} mm^2",
    f"volume ±{VOLUME_TOL_MM3:g} mm^3",
]

PART_COUNT = 3
ENVELOPE_SORTED_MM = (55.0, 90.0, 140.0)
SHAFT_AXIS_HEIGHT_MM = 35.0
LATERAL_OFFSET_MM = 0.0
SUPPORT_SPACING_MM = 40.0
BLOCK_ALONG_SHAFT_MM = 40.0
HOLE_ALIGNMENT_MM = 0.0
BORE_DIAMETER_MM = 20.0
BOSS_DIAMETER_MM = 40.0
LAND_DIAMETER_MM = 30.0
LAND_LENGTH_MM = 40.0
LONG_JOURNAL_MM = (20.0, 60.0)
SHORT_JOURNAL_MM = (20.0, 30.0)
LONG_STICK_OUT_MM = 20.0
SHORT_INSET_MM = 10.0
MOUNT_HOLE_DIAMETER_MM = 9.0
MOUNT_HOLE_OFFSET_MM = 35.0
# 90 x 40 base minus two Ø9 holes. This is the published bottom face.
BASE_BOTTOM_AREA_MM2 = 90.0 * 40.0 - 2.0 * math.pi * (MOUNT_HOLE_DIAMETER_MM / 2.0) ** 2
# Published check volume for one grey-cast-iron pillow block, 91039.56 mm³.
SUPPORT_VOLUME_MM3 = 91039.56
SHAFT_VOLUME_MM3 = math.pi * (
    (LONG_JOURNAL_MM[0] / 2.0) ** 2 * LONG_JOURNAL_MM[1]
    + (LAND_DIAMETER_MM / 2.0) ** 2 * LAND_LENGTH_MM
    + (SHORT_JOURNAL_MM[0] / 2.0) ** 2 * SHORT_JOURNAL_MM[1]
)


def validate_shaft_support_step(spec_path: Path, step_path: Path) -> list[str]:
    spec = load_spec(spec_path)
    errors: list[str] = []
    checks = ["STEP file exists"]
    measured: list[str] = []
    if part_family(spec) != "shaft_in_pillow_blocks":
        errors.append(f"spec family is {part_family(spec)!r}")
        _report(spec_path, checks, errors, measured)
        return errors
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

    checks.append("part count")
    solids = list(shape.solids())
    if len(solids) != PART_COUNT:
        errors.append(f"expected {PART_COUNT} solids, found {len(solids)}")
        _report(spec_path, checks, errors, measured)
        return errors
    for index, solid in enumerate(solids, start=1):
        if not solid.is_valid:
            errors.append(f"solid {index} is not valid")
    measured.append(f"part count {len(solids)}")

    checks.append("sorted envelope")
    bounds = shape.bounding_box()
    size = sorted(
        (
            bounds.max.X - bounds.min.X,
            bounds.max.Y - bounds.min.Y,
            bounds.max.Z - bounds.min.Z,
        )
    )
    for index, (actual, expected) in enumerate(zip(size, ENVELOPE_SORTED_MM, strict=True), start=1):
        check_close(errors, f"sorted envelope side {index}", actual, expected, LINEAR_TOL_MM, "mm")
    measured.append("sorted envelope " + " x ".join(f"{value:.4f}" for value in size) + " mm")

    shaft, supports = _classify(solids, errors)
    if shaft is None or len(supports) != 2:
        _report(spec_path, checks, errors, measured)
        return errors

    checks.append("shaft axis")
    shaft_records = _cylinders(shaft, GeomType)
    land = _one_radius(shaft_records, LAND_DIAMETER_MM)
    if land is None:
        errors.append(f"shaft has no Ø{LAND_DIAMETER_MM:.0f} land")
        _report(spec_path, checks, errors, measured)
        return errors
    axis_direction = land["direction"]
    if not _world_aligned(axis_direction):
        errors.append("shaft axis is not parallel to a coordinate axis")
    axis_point = land["position"]
    bottoms = []
    for index, support in enumerate(supports, start=1):
        bottom = _bottom_face(support, axis_direction, GeomType)
        if bottom is None:
            errors.append(f"support {index} has no base bottom")
            continue
        check_close(errors, f"support {index} base area", bottom["area"], BASE_BOTTOM_AREA_MM2, AREA_TOL_MM2, "mm^2")
        bottoms.append(bottom)
    if len(bottoms) != 2:
        _report(spec_path, checks, errors, measured)
        return errors
    height = _height_above(axis_point, bottoms[0])
    check_close(errors, "shaft axis height above the base", height, SHAFT_AXIS_HEIGHT_MM, LINEAR_TOL_MM, "mm")
    other_height = _height_above(axis_point, bottoms[1])
    check_close(errors, "bases are coplanar", other_height, height, LINEAR_TOL_MM, "mm")
    lateral = _lateral_offset(axis_point, axis_direction, bottoms[0], supports)
    check_close(errors, "shaft axis lateral offset", lateral, LATERAL_OFFSET_MM, LINEAR_TOL_MM, "mm")
    measured.append(f"shaft axis height {height:.4f} mm, lateral offset {lateral:.4f} mm")

    checks.append("support spacing")
    face_stations = []
    for index, support in enumerate(supports, start=1):
        stations = _end_stations(support, axis_direction, GeomType)
        if len(stations) != 2:
            errors.append(f"support {index} has {len(stations)} end faces, expected 2")
            continue
        stations = tuple(sorted(stations))
        thickness = stations[1] - stations[0]
        check_close(errors, f"support {index} thickness", thickness, BLOCK_ALONG_SHAFT_MM, LINEAR_TOL_MM, "mm")
        face_stations.extend(stations)
    if len(face_stations) != 4:
        _report(spec_path, checks, errors, measured)
        return errors
    ordered = sorted(face_stations)
    spacing = ordered[2] - ordered[1]
    check_close(errors, "support spacing", spacing, SUPPORT_SPACING_MM, LINEAR_TOL_MM, "mm")
    measured.append(f"support spacing {spacing:.4f} mm")

    land_span = land["span"]
    if land_span is None:
        errors.append("could not measure the land length")
    else:
        check_close(errors, "land length", land_span[1] - land_span[0], LAND_LENGTH_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "land starts at the first inner face", land_span[0], ordered[1], LINEAR_TOL_MM, "mm")
        check_close(errors, "land ends at the second inner face", land_span[1], ordered[2], LINEAR_TOL_MM, "mm")

    journals = [record for record in shaft_records if _diameter_is(record["radius"], LONG_JOURNAL_MM[0])]
    long_journal = _span_of_length(journals, LONG_JOURNAL_MM[1])
    short_journal = _span_of_length(journals, SHORT_JOURNAL_MM[1])
    if long_journal is None or short_journal is None:
        errors.append("shaft journals are not the published 60 mm and 30 mm lengths")
    else:
        shaft_lo, shaft_hi = _solid_span(shaft, axis_direction)
        long_at_low = long_journal[0] < short_journal[0]
        if long_at_low:
            stick = ordered[0] - shaft_lo
            inset = ordered[3] - shaft_hi
        else:
            stick = shaft_hi - ordered[3]
            inset = shaft_lo - ordered[0]
        check_close(errors, "long end stick-out", stick, LONG_STICK_OUT_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "short end inset", inset, SHORT_INSET_MM, LINEAR_TOL_MM, "mm")
        measured.append(f"long end sticks out {stick:.4f} mm, short end inset {inset:.4f} mm")

    checks.append("hole alignment")
    offsets = []
    for index, support in enumerate(supports, start=1):
        records = _cylinders(support, GeomType)
        bore = _one_radius(records, BORE_DIAMETER_MM, direction=axis_direction)
        if bore is None:
            errors.append(f"support {index} has no Ø{BORE_DIAMETER_MM:.0f} bore on the shaft axis")
            continue
        offset = line_distance(axis_point, axis_direction, bore["position"], bore["direction"])
        offsets.append(offset)
        check_close(errors, f"support {index} bore alignment", offset, HOLE_ALIGNMENT_MM, LINEAR_TOL_MM, "mm")
        boss = _one_radius(records, BOSS_DIAMETER_MM, direction=axis_direction)
        if boss is None:
            errors.append(f"support {index} has no Ø{BOSS_DIAMETER_MM:.0f} boss")
        holes = _hole_offsets(records, axis_point, axis_direction, bottoms[0])
        if len(holes) != 2:
            errors.append(f"support {index} has {len(holes)} mounting holes, expected 2")
            continue
        if holes[0] * holes[1] >= 0.0:
            errors.append(f"support {index} mounting holes are on the same side of the shaft")
        for hole in holes:
            check_close(
                errors,
                f"support {index} mounting-hole offset",
                abs(hole),
                MOUNT_HOLE_OFFSET_MM,
                LINEAR_TOL_MM,
                "mm",
            )
        stations = sorted(_end_stations(support, axis_direction, GeomType))
        if len(stations) == 2:
            midplane = (stations[0] + stations[1]) / 2.0
            for record in records:
                if not _diameter_is(record["radius"], MOUNT_HOLE_DIAMETER_MM):
                    continue
                if _angle_deg(record["direction"], bottoms[0]["normal"]) > ANGLE_TOL_DEG:
                    continue
                station = dot(record["position"], unit(axis_direction))
                check_close(
                    errors,
                    f"support {index} mounting-hole station",
                    station,
                    midplane,
                    LINEAR_TOL_MM,
                    "mm",
                )
    if offsets:
        worst = max(offsets)
        measured.append(f"hole alignment worst offset {worst:.4f} mm")
    else:
        errors.append("no bores to align with the shaft")

    checks.append("shaft seated in both supports")
    for index, support in enumerate(supports, start=1):
        gap = float(shaft.distance(support))
        overlap = _common_volume(shaft, support)
        check_close(errors, f"shaft-to-support {index} gap", gap, 0.0, LINEAR_TOL_MM, "mm")
        check_close(errors, f"shaft-to-support {index} overlap", overlap, 0.0, VOLUME_TOL_MM3, "mm^3")
    measured.append("shaft touches both bores with no solid overlap")

    checks.append("analytical volume")
    check_close(errors, "shaft volume", float(shaft.volume), SHAFT_VOLUME_MM3, VOLUME_TOL_MM3, "mm^3")
    measured.append(f"shaft volume {float(shaft.volume):.4f} mm^3")
    for index, support in enumerate(supports, start=1):
        check_close(
            errors,
            f"support {index} volume",
            float(support.volume),
            SUPPORT_VOLUME_MM3,
            VOLUME_TOL_MM3,
            "mm^3",
        )
        measured.append(f"support {index} volume {float(support.volume):.4f} mm^3")

    _report(spec_path, checks, errors, measured)
    return errors


def validate_shaft_support_dxf(spec_path: Path, dxf_path: Path) -> list[str]:
    """Drawing check. Targets are the published sizes, not the YAML fields."""
    spec = load_spec(spec_path)
    errors: list[str] = []
    checks = ["DXF file exists"]
    measured: list[str] = []
    if part_family(spec) != "shaft_in_pillow_blocks":
        errors.append(f"spec family is {part_family(spec)!r}")
        _report(spec_path, checks, errors, measured)
        return errors
    if not dxf_path.exists():
        errors.append(f"DXF file does not exist: {dxf_path}")
        _report(spec_path, checks, errors, measured)
        return errors
    try:
        doc = ezdxf.readfile(dxf_path)
    except ezdxf.DXFError as exc:
        errors.append(f"DXF could not be parsed: {exc}")
        _report(spec_path, checks, errors, measured)
        return errors

    checks.append("millimetre drawing without enclosure layers")
    check_plain_drawing(doc, errors)
    modelspace = doc.modelspace()
    loops = [_polyline_box(entity) for entity in modelspace.query("LWPOLYLINE")]
    circles = [
        (float(entity.dxf.center.x), float(entity.dxf.center.y), float(entity.dxf.radius))
        for entity in modelspace.query("CIRCLE")
    ]
    arcs = [
        (float(entity.dxf.center.x), float(entity.dxf.center.y), float(entity.dxf.radius))
        for entity in modelspace.query("ARC")
    ]

    checks.append("two bases, the shaft, and one end view")
    bases = _sized(loops, BLOCK_ALONG_SHAFT_MM, 90.0)
    if len(bases) != 2:
        errors.append(f"expected 2 plan bases, found {len(bases)}")
        _report(spec_path, checks, errors, measured)
        return errors
    axis, origin = _separation_axis(bases[0], bases[1])
    gap = _gap(bases[0], bases[1], axis, origin)
    check_close(errors, "plan support spacing", gap, SUPPORT_SPACING_MM, LINEAR_TOL_MM, "mm")
    cross = (-axis[1], axis[0])
    lateral_shift = abs(_coord(_center(bases[0]), cross, origin) - _coord(_center(bases[1]), cross, origin))
    check_close(errors, "plan base alignment", lateral_shift, 0.0, LINEAR_TOL_MM, "mm")
    measured.append(f"plan support spacing {gap:.4f} mm")

    segments = []
    for diameter, length in (LONG_JOURNAL_MM, (LAND_DIAMETER_MM, LAND_LENGTH_MM), SHORT_JOURNAL_MM):
        matches = [
            loop
            for loop in _sized(loops, length, diameter)
            if abs(_coord(_center(loop), cross, origin)) <= LINEAR_TOL_MM
        ]
        if len(matches) != 1:
            errors.append(f"expected one plan shaft segment Ø{diameter:.0f} x {length:.0f}")
            continue
        segments.append(matches[0])
    if len(segments) == 3:
        ordered_segments = sorted(segments, key=lambda loop: _interval(loop, axis, origin)[0])
        previous = None
        for loop, (diameter, length) in zip(
            ordered_segments,
            (LONG_JOURNAL_MM, (LAND_DIAMETER_MM, LAND_LENGTH_MM), SHORT_JOURNAL_MM),
            strict=True,
        ):
            start, end = _interval(loop, axis, origin)
            check_close(errors, "plan segment length", end - start, length, LINEAR_TOL_MM, "mm")
            check_close(
                errors,
                "plan segment diameter",
                _cross_size(loop, cross, origin),
                diameter,
                DIAMETER_TOL_MM,
                "mm",
            )
            if previous is not None:
                check_close(errors, "plan segments meet", start, previous, LINEAR_TOL_MM, "mm")
            previous = end
        land_start, land_end = _interval(ordered_segments[1], axis, origin)
        inner_lo, inner_hi = _inner_interval(bases, axis, origin)
        check_close(errors, "plan land at the support gap", land_start, inner_lo, LINEAR_TOL_MM, "mm")
        check_close(errors, "plan land at the support gap", land_end, inner_hi, LINEAR_TOL_MM, "mm")

    checks.append("hole alignment")
    holes = [circle for circle in circles if abs(circle[2] * 2.0 - MOUNT_HOLE_DIAMETER_MM) <= DIAMETER_TOL_MM]
    bores = [circle for circle in circles if abs(circle[2] * 2.0 - BORE_DIAMETER_MM) <= DIAMETER_TOL_MM]
    if len(holes) != 4:
        errors.append(f"expected 4 mounting holes, found {len(holes)}")
    if len(bores) != 1:
        errors.append(f"expected 1 bore circle, found {len(bores)}")
    other = [circle for circle in circles if circle not in holes and circle not in bores]
    if other:
        errors.append(f"found {len(other)} unexpected circles")
    for base in bases:
        inside = [hole for hole in holes if _inside(base, hole[0], hole[1])]
        if len(inside) != 2:
            errors.append(f"a plan base contains {len(inside)} mounting holes, expected 2")
            continue
        separation = math.dist((inside[0][0], inside[0][1]), (inside[1][0], inside[1][1]))
        check_close(errors, "mounting-hole spacing", separation, MOUNT_HOLE_OFFSET_MM * 2.0, LINEAR_TOL_MM, "mm")
        midpoint = ((inside[0][0] + inside[1][0]) / 2.0, (inside[0][1] + inside[1][1]) / 2.0)
        base_center = _center(base)
        shift = math.dist(midpoint, base_center)
        check_close(errors, "mounting holes centred on the base", shift, 0.0, LINEAR_TOL_MM, "mm")
    if len(holes) == 4 and len(bases) == 2:
        stations = sorted(_coord((hole[0], hole[1]), cross, origin) for hole in holes)
        # Two shared lateral stations, each used by both supports.
        pair = (stations[0], stations[3])
        check_close(errors, "first hole station", abs(pair[0]), MOUNT_HOLE_OFFSET_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "second hole station", abs(pair[1]), MOUNT_HOLE_OFFSET_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "hole stations are shared", stations[1], stations[0], LINEAR_TOL_MM, "mm")
        check_close(errors, "hole stations are shared", stations[2], stations[3], LINEAR_TOL_MM, "mm")
        measured.append("mounting holes share two stations across both supports")

    end_views = _sized(loops, 90.0, 12.0)
    if len(end_views) != 1:
        errors.append(f"expected 1 end view of the base, found {len(end_views)}")
    elif len(bores) == 1:
        end = end_views[0]
        thickness_axis = _short_axis(end)
        bottom = _min_along(end, thickness_axis)
        along = _long_axis(end)
        mid = _coord(_center(end), along, (0.0, 0.0))
        bore = bores[0]
        bore_along = _coord((bore[0], bore[1]), along, (0.0, 0.0))
        bore_bottom = _coord((bore[0], bore[1]), thickness_axis, (0.0, 0.0)) - bottom
        check_close(errors, "end-view bore centre", bore_along, mid, LINEAR_TOL_MM, "mm")
        check_close(errors, "end-view bore height", bore_bottom, SHAFT_AXIS_HEIGHT_MM, LINEAR_TOL_MM, "mm")
        measured.append(f"end-view bore {bore_bottom:.4f} mm above the base")
    if len(arcs) != 1:
        errors.append(f"expected 1 boss arc, found {len(arcs)}")
    elif len(bores) == 1:
        check_close(errors, "boss arc radius", arcs[0][2], BOSS_DIAMETER_MM / 2.0, DIAMETER_TOL_MM, "mm")
        check_close(errors, "boss arc centre x", arcs[0][0], bores[0][0], LINEAR_TOL_MM, "mm")
        check_close(errors, "boss arc centre y", arcs[0][1], bores[0][1], LINEAR_TOL_MM, "mm")

    profiles = _sized(loops, LONG_JOURNAL_MM[1] + LAND_LENGTH_MM + SHORT_JOURNAL_MM[1], LAND_DIAMETER_MM)
    side_bases = _sized(loops, BLOCK_ALONG_SHAFT_MM, 12.0)
    if len(profiles) != 1:
        errors.append(f"expected 1 side shaft profile, found {len(profiles)}")
    elif len(side_bases) != 2:
        errors.append(f"expected 2 side bases, found {len(side_bases)}")
    else:
        profile = profiles[0]
        side_axis = _long_axis(profile)
        side_cross = (-side_axis[1], side_axis[0])
        side_gap = _gap(side_bases[0], side_bases[1], side_axis, (0.0, 0.0))
        check_close(errors, "side support spacing", side_gap, SUPPORT_SPACING_MM, LINEAR_TOL_MM, "mm")
        profile_center = _coord(_center(profile), side_cross, (0.0, 0.0))
        for base in side_bases:
            far_edge = _far_edge(base, side_cross, profile_center)
            height = abs(profile_center - far_edge)
            check_close(errors, "side shaft height", height, SHAFT_AXIS_HEIGHT_MM, LINEAR_TOL_MM, "mm")
        outer_lo, outer_hi = _outer_interval(side_bases, side_axis, (0.0, 0.0))
        shaft_lo, shaft_hi = _interval(profile, side_axis, (0.0, 0.0))
        check_close(errors, "side long-end stick-out", outer_lo - shaft_lo, LONG_STICK_OUT_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "side short-end inset", outer_hi - shaft_hi, SHORT_INSET_MM, LINEAR_TOL_MM, "mm")
        measured.append(
            f"side view stick-out {outer_lo - shaft_lo:.4f} mm, inset {outer_hi - shaft_hi:.4f} mm"
        )

    _report(spec_path, checks, errors, measured)
    return errors


def _report(spec_path: Path, checks: list[str], errors: list[str], measured: list[str]) -> None:
    print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)


def _classify(solids: list, errors: list[str]):
    from build123d import GeomType

    shaft = None
    supports = []
    for solid in solids:
        radii = {round(record["radius"], 4) for record in _cylinders(solid, GeomType)}
        has_land = any(abs(radius * 2.0 - LAND_DIAMETER_MM) <= DIAMETER_TOL_MM for radius in radii)
        if has_land:
            if shaft is not None:
                errors.append("more than one solid carries the shaft land")
            shaft = solid
        else:
            supports.append(solid)
    if shaft is None:
        errors.append("no solid carries the shaft land")
    return shaft, supports


def _cylinders(solid, geom_type) -> list[dict]:
    records = []
    for face in solid.faces().filter_by(geom_type.CYLINDER):
        axis = face.axis_of_rotation
        direction = unit((float(axis.direction.X), float(axis.direction.Y), float(axis.direction.Z)))
        position = (float(axis.position.X), float(axis.position.Y), float(axis.position.Z))
        records.append(
            {
                "radius": float(face.radius),
                "position": position,
                "direction": direction,
                "span": _circle_span(face, direction, geom_type),
            }
        )
    return records


def _circle_span(face, direction: Vec3, geom_type) -> tuple[float, float] | None:
    values = []
    for edge in face.edges():
        if edge.geom_type != geom_type.CIRCLE:
            continue
        center = edge.arc_center
        values.append(dot((float(center.X), float(center.Y), float(center.Z)), direction))
    if len(values) < 2:
        return None
    return min(values), max(values)


def _one_radius(records: list[dict], diameter: float, direction: Vec3 | None = None) -> dict | None:
    matches = [record for record in records if _diameter_is(record["radius"], diameter)]
    if direction is not None:
        matches = [record for record in matches if _angle_deg(record["direction"], direction) <= ANGLE_TOL_DEG]
    if len(matches) != 1:
        return None
    return matches[0]


def _diameter_is(radius: float, diameter: float) -> bool:
    return abs(radius * 2.0 - diameter) <= DIAMETER_TOL_MM


def _span_of_length(records: list[dict], length: float) -> tuple[float, float] | None:
    matches = []
    for record in records:
        span = record["span"]
        if span is None:
            continue
        if abs((span[1] - span[0]) - length) <= LINEAR_TOL_MM:
            matches.append(span)
    if len(matches) != 1:
        return None
    return matches[0]


def _bottom_face(solid, axis_direction: Vec3, geom_type) -> dict | None:
    candidates = []
    for face in solid.faces().filter_by(geom_type.PLANE):
        normal = face.normal_at()
        direction = (float(normal.X), float(normal.Y), float(normal.Z))
        if _angle_deg(direction, axis_direction) < 90.0 - ANGLE_TOL_DEG:
            continue
        center = face.center()
        candidates.append(
            {
                "area": float(face.area),
                "center": (float(center.X), float(center.Y), float(center.Z)),
                "normal": unit(direction),
            }
        )
    if not candidates:
        return None
    return max(candidates, key=lambda face: face["area"])


def _height_above(axis_point: Vec3, bottom: dict) -> float:
    """Distance from the base plane to the shaft, on the shaft's side of the face."""
    toward = sub(axis_point, bottom["center"])
    normal = bottom["normal"]
    if dot(toward, normal) < 0.0:
        normal = scale(normal, -1.0)
    return dot(toward, normal)


def _lateral_offset(axis_point: Vec3, axis_direction: Vec3, bottom: dict, supports: list) -> float:
    up = bottom["normal"]
    toward = sub(axis_point, bottom["center"])
    if dot(toward, up) < 0.0:
        up = scale(up, -1.0)
    lateral = unit(cross(axis_direction, up))
    values = []
    for support in supports:
        bounds = support.bounding_box()
        for x in (bounds.min.X, bounds.max.X):
            for y in (bounds.min.Y, bounds.max.Y):
                for z in (bounds.min.Z, bounds.max.Z):
                    values.append(dot((x, y, z), lateral))
    midpoint = (min(values) + max(values)) / 2.0
    return dot(axis_point, lateral) - midpoint


def _end_stations(solid, axis_direction: Vec3, geom_type) -> list[float]:
    stations = []
    for face in solid.faces().filter_by(geom_type.PLANE):
        normal = face.normal_at()
        direction = (float(normal.X), float(normal.Y), float(normal.Z))
        if _angle_deg(direction, axis_direction) > ANGLE_TOL_DEG:
            continue
        center = face.center()
        stations.append(dot((float(center.X), float(center.Y), float(center.Z)), unit(axis_direction)))
    return stations


def _solid_span(solid, direction: Vec3) -> tuple[float, float]:
    direction = unit(direction)
    bounds = solid.bounding_box()
    values = []
    for x in (bounds.min.X, bounds.max.X):
        for y in (bounds.min.Y, bounds.max.Y):
            for z in (bounds.min.Z, bounds.max.Z):
                values.append(dot((x, y, z), direction))
    return min(values), max(values)


def _hole_offsets(records: list[dict], axis_point: Vec3, axis_direction: Vec3, bottom: dict) -> list[float]:
    """Signed distance of each mounting-hole axis from the shaft, across the base."""
    lateral = unit(cross(unit(axis_direction), bottom["normal"]))
    offsets = []
    for record in records:
        if not _diameter_is(record["radius"], MOUNT_HOLE_DIAMETER_MM):
            continue
        if _angle_deg(record["direction"], bottom["normal"]) > ANGLE_TOL_DEG:
            continue
        offsets.append(dot(sub(record["position"], axis_point), lateral))
    return offsets


def _common_volume(shaft, support) -> float:
    common = shaft & support
    if common is None:
        return 0.0
    return sum(float(solid.volume) for solid in common.solids())


def _angle_deg(a: Vec3, b: Vec3) -> float:
    cosine = abs(dot(unit(a), unit(b)))
    cosine = min(1.0, max(0.0, cosine))
    return math.degrees(math.acos(cosine))


def _world_aligned(direction: Vec3) -> bool:
    return max(abs(component) for component in unit(direction)) >= math.cos(math.radians(ANGLE_TOL_DEG))


def _polyline_box(entity) -> dict:
    points = [(float(point[0]), float(point[1])) for point in entity.get_points("xy")]
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return {"min": (min(xs), min(ys)), "max": (max(xs), max(ys))}


def _sized(loops: list[dict], length: float, width: float) -> list[dict]:
    expected = tuple(sorted((length, width)))
    found = []
    for loop in loops:
        size = tuple(sorted((loop["max"][0] - loop["min"][0], loop["max"][1] - loop["min"][1])))
        if abs(size[0] - expected[0]) <= LINEAR_TOL_MM and abs(size[1] - expected[1]) <= LINEAR_TOL_MM:
            found.append(loop)
    return found


def _center(loop: dict) -> tuple[float, float]:
    return ((loop["min"][0] + loop["max"][0]) / 2.0, (loop["min"][1] + loop["max"][1]) / 2.0)


def _separation_axis(first: dict, second: dict) -> tuple[tuple[float, float], tuple[float, float]]:
    start = _center(first)
    delta = (_center(second)[0] - start[0], _center(second)[1] - start[1])
    length = math.hypot(*delta)
    if length == 0.0:
        return (1.0, 0.0), start
    return (delta[0] / length, delta[1] / length), start


def _coord(point: tuple[float, float], axis: tuple[float, float], origin: tuple[float, float]) -> float:
    return (point[0] - origin[0]) * axis[0] + (point[1] - origin[1]) * axis[1]


def _interval(loop: dict, axis: tuple[float, float], origin: tuple[float, float]) -> tuple[float, float]:
    corners = (
        loop["min"],
        (loop["max"][0], loop["min"][1]),
        loop["max"],
        (loop["min"][0], loop["max"][1]),
    )
    values = [_coord(corner, axis, origin) for corner in corners]
    return min(values), max(values)


def _gap(first: dict, second: dict, axis: tuple[float, float], origin: tuple[float, float]) -> float:
    a0, a1 = _interval(first, axis, origin)
    b0, b1 = _interval(second, axis, origin)
    if a1 <= b0:
        return b0 - a1
    if b1 <= a0:
        return a0 - b1
    return 0.0


def _inner_interval(loops: list[dict], axis: tuple[float, float], origin: tuple[float, float]) -> tuple[float, float]:
    ends = []
    for loop in loops:
        ends.extend(_interval(loop, axis, origin))
    ordered = sorted(ends)
    return ordered[1], ordered[2]


def _outer_interval(loops: list[dict], axis: tuple[float, float], origin: tuple[float, float]) -> tuple[float, float]:
    ends = []
    for loop in loops:
        ends.extend(_interval(loop, axis, origin))
    ordered = sorted(ends)
    return ordered[0], ordered[-1]


def _cross_size(loop: dict, axis: tuple[float, float], origin: tuple[float, float]) -> float:
    start, end = _interval(loop, axis, origin)
    return end - start


def _inside(loop: dict, x: float, y: float) -> bool:
    return loop["min"][0] - LINEAR_TOL_MM <= x <= loop["max"][0] + LINEAR_TOL_MM and (
        loop["min"][1] - LINEAR_TOL_MM <= y <= loop["max"][1] + LINEAR_TOL_MM
    )


def _long_axis(loop: dict) -> tuple[float, float]:
    if (loop["max"][0] - loop["min"][0]) >= (loop["max"][1] - loop["min"][1]):
        return (1.0, 0.0)
    return (0.0, 1.0)


def _short_axis(loop: dict) -> tuple[float, float]:
    long_axis = _long_axis(loop)
    return (-long_axis[1], long_axis[0])


def _min_along(loop: dict, axis: tuple[float, float]) -> float:
    return _interval(loop, axis, (0.0, 0.0))[0]


def _far_edge(loop: dict, axis: tuple[float, float], target: float) -> float:
    start, end = _interval(loop, axis, (0.0, 0.0))
    if abs(target - start) >= abs(target - end):
        return start
    return end
