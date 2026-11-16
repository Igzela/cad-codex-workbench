"""Geometry checks for the shaft carried by two pillow blocks on one base.

The numbers below are the published assembly, plus the clearance, the plain
shanks, the machine base, and the plain-cylinder nuts. They are not read from
the YAML. The generator may use the same source, and a change to the spec does
not move these targets.

Pillow block: https://solidworksclub.com/exercises/intermediate/pillow-block/
Stepped shaft: https://solidworksclub.com/exercises/basic/stepped-shaft/
Assembly: https://solidworksclub.com/exercises/intermediate/shaft-in-pillow-blocks/

The published shaft volume of 56487.93 mm³ includes a 1 mm chamfer on each end.
Those chamfers are cut, so the shaft check uses that volume. The published
pillow block is a plain bore in an R20 boss, with no bearing seat. The bore
here is 0.2 mm larger on the diameter than the journals. ISO 273 is not
applied to the bore or to the published block mounting holes: those stay the
published diameter. It is applied to the four bench holes in the plate. The
sorted envelope is the blocks and the shaft. The plate, the fasteners, and
the pulley are separate solids and are left out of that box.

One pulley is the HTD 5M hub, catalogue 26-5M-15, bored to the published
maximum of 20 mm. That bore fits the Ø20 journal. The HTD groove, the flanges,
and a keyway are not cut, so the solid is the plain hub.
https://bepltd.com/cdn/shop/files/HTD5M-PB.pdf
"""

from __future__ import annotations

import math
from pathlib import Path

import ezdxf

from validators.common.dxf_rules import check_plain_drawing
from validators.common.geometry import Vec3, cross, dot, line_distance, scale, sub, unit
from validators.common.iso273 import clearance_diameter_mm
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

FASTENER_COUNT = 4
NUT_COUNT = 4
BENCH_FASTENER_COUNT = 4
# Catalogue 26-5M-15 hub. The bore is the published maximum, not a clearance.
PULLEY_BORE_MM = 20.0
PULLEY_HUB_DIAMETER_MM = 30.0
PULLEY_HUB_LENGTH_MM = 28.0
PULLEY_COUNT = 1
# Two blocks, the shaft, one pulley, one machine base, four block shanks,
# four block nuts, four bench shanks, and four bench nuts.
PART_COUNT = (
    2 + 1 + PULLEY_COUNT + 1 + FASTENER_COUNT + NUT_COUNT + BENCH_FASTENER_COUNT + BENCH_FASTENER_COUNT
)
ENVELOPE_SORTED_MM = (55.0, 90.0, 140.0)
SHAFT_AXIS_HEIGHT_MM = 35.0
LATERAL_OFFSET_MM = 0.0
SUPPORT_SPACING_MM = 40.0
BLOCK_ALONG_SHAFT_MM = 40.0
HOLE_ALIGNMENT_MM = 0.0
# Published basic bore is Ø20. Opened 0.2 mm on the diameter: no bearing seat.
BORE_DIAMETER_MM = 20.2
DIAMETRAL_CLEARANCE_MM = 0.2
BOSS_DIAMETER_MM = 40.0
LAND_DIAMETER_MM = 30.0
LAND_LENGTH_MM = 40.0
LONG_JOURNAL_MM = (20.0, 60.0)
SHORT_JOURNAL_MM = (20.0, 30.0)
CHAMFER_MM = 1.0
LONG_STICK_OUT_MM = 20.0
SHORT_INSET_MM = 10.0
MOUNT_HOLE_DIAMETER_MM = 9.0
MOUNT_HOLE_OFFSET_MM = 35.0
SHANK_DIAMETER_MM = 8.0
BLOCK_BASE_THICKNESS_MM = 12.0
BLOCK_LATERAL_MM = 90.0
PLATE_THICKNESS_MM = 10.0
PLATE_LENGTH_MM = BLOCK_ALONG_SHAFT_MM * 2.0 + SUPPORT_SPACING_MM
PLATE_WIDTH_MM = BLOCK_LATERAL_MM
NUT_DIAMETER_MM = 16.0
NUT_THICKNESS_MM = 8.0
NUT_BORE_MM = 8.4
SHANK_LENGTH_MM = PLATE_THICKNESS_MM + BLOCK_BASE_THICKNESS_MM + NUT_THICKNESS_MM
# Bench holes are marked clearance. The geometry check calls the ISO 273 table
# for this nominal and series. It does not read the mark from the YAML.
BENCH_CLEARANCE_NOMINAL = "M8"
BENCH_CLEARANCE_SERIES = "medium"
BENCH_HOLE_DIAMETER_MM = clearance_diameter_mm(BENCH_CLEARANCE_NOMINAL, BENCH_CLEARANCE_SERIES)
# 90 x 40 base minus two Ø9 holes. This is the published bottom face.
BASE_BOTTOM_AREA_MM2 = 90.0 * 40.0 - 2.0 * math.pi * (MOUNT_HOLE_DIAMETER_MM / 2.0) ** 2
# Published line-fit block, 91039.56 mm³. The opened bore removes an annulus
# that sits inside the boss for the full block thickness.
_LINE_FIT_SUPPORT_VOLUME_MM3 = 91039.56
SUPPORT_VOLUME_MM3 = _LINE_FIT_SUPPORT_VOLUME_MM3 - math.pi * (
    (BORE_DIAMETER_MM / 2.0) ** 2 - (LONG_JOURNAL_MM[0] / 2.0) ** 2
) * BLOCK_ALONG_SHAFT_MM
SHAFT_VOLUME_MM3 = math.pi * (
    (LONG_JOURNAL_MM[0] / 2.0) ** 2 * LONG_JOURNAL_MM[1]
    + (LAND_DIAMETER_MM / 2.0) ** 2 * LAND_LENGTH_MM
    + (SHORT_JOURNAL_MM[0] / 2.0) ** 2 * SHORT_JOURNAL_MM[1]
) - 2.0 * math.pi * CHAMFER_MM**2 * (LONG_JOURNAL_MM[0] / 2.0 - CHAMFER_MM / 3.0)
PLATE_VOLUME_MM3 = (
    PLATE_LENGTH_MM * PLATE_WIDTH_MM * PLATE_THICKNESS_MM
    - FASTENER_COUNT * math.pi * (MOUNT_HOLE_DIAMETER_MM / 2.0) ** 2 * PLATE_THICKNESS_MM
    - BENCH_FASTENER_COUNT * math.pi * (BENCH_HOLE_DIAMETER_MM / 2.0) ** 2 * PLATE_THICKNESS_MM
)
NUT_VOLUME_MM3 = math.pi * ((NUT_DIAMETER_MM / 2.0) ** 2 - (NUT_BORE_MM / 2.0) ** 2) * NUT_THICKNESS_MM
PULLEY_VOLUME_MM3 = math.pi * (
    (PULLEY_HUB_DIAMETER_MM / 2.0) ** 2 - (PULLEY_BORE_MM / 2.0) ** 2
) * PULLEY_HUB_LENGTH_MM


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

    shank_count = FASTENER_COUNT + BENCH_FASTENER_COUNT
    nut_count = NUT_COUNT + BENCH_FASTENER_COUNT
    shaft, supports, fasteners, nuts, base, pulley = _classify(solids, errors)
    if len(fasteners) != shank_count:
        errors.append(f"expected {shank_count} plain shanks, found {len(fasteners)}")
    if len(nuts) != nut_count:
        errors.append(f"expected {nut_count} plain-cylinder nuts, found {len(nuts)}")
    if base is None:
        errors.append("expected 1 machine base, found none")
    if pulley is None:
        errors.append("expected 1 pulley, found none")
    if (
        shaft is None
        or len(supports) != 2
        or base is None
        or pulley is None
        or len(fasteners) != shank_count
        or len(nuts) != nut_count
    ):
        _report(spec_path, checks, errors, measured)
        return errors

    checks.append("sorted envelope")
    size = _sorted_size([shaft, *supports])
    for index, (actual, expected) in enumerate(zip(size, ENVELOPE_SORTED_MM, strict=True), start=1):
        check_close(errors, f"sorted envelope side {index}", actual, expected, LINEAR_TOL_MM, "mm")
    measured.append(
        "sorted envelope of the blocks and shaft " + " x ".join(f"{value:.4f}" for value in size) + " mm"
    )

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
    long_cylinder = LONG_JOURNAL_MM[1] - CHAMFER_MM
    short_cylinder = SHORT_JOURNAL_MM[1] - CHAMFER_MM
    long_journal = _span_of_length(journals, long_cylinder)
    short_journal = _span_of_length(journals, short_cylinder)
    if long_journal is None or short_journal is None:
        errors.append(
            "shaft journals are not the published lengths with a 1 mm end chamfer "
            f"({long_cylinder:.0f} mm and {short_cylinder:.0f} mm of cylinder)"
        )
    else:
        shaft_lo, shaft_hi = _solid_span(shaft, axis_direction)
        long_at_low = long_journal[0] < short_journal[0]
        if long_at_low:
            stick = ordered[0] - shaft_lo
            inset = ordered[3] - shaft_hi
            long_setback = long_journal[0] - shaft_lo
            short_setback = shaft_hi - short_journal[1]
        else:
            stick = shaft_hi - ordered[3]
            inset = shaft_lo - ordered[0]
            long_setback = shaft_hi - long_journal[1]
            short_setback = short_journal[0] - shaft_lo
        check_close(errors, "long end stick-out", stick, LONG_STICK_OUT_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "short end inset", inset, SHORT_INSET_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "long-end chamfer setback", long_setback, CHAMFER_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "short-end chamfer setback", short_setback, CHAMFER_MM, LINEAR_TOL_MM, "mm")
        measured.append(f"long end sticks out {stick:.4f} mm, short end inset {inset:.4f} mm")

    checks.append("end chamfers")
    _check_end_chamfers(shaft, axis_direction, errors, measured, GeomType)

    checks.append("hole alignment")
    checks.append("bore clearance")
    offsets = []
    clearances = []
    for index, support in enumerate(supports, start=1):
        records = _cylinders(support, GeomType)
        bore = _one_radius(records, BORE_DIAMETER_MM, direction=axis_direction)
        if bore is None:
            errors.append(f"support {index} has no Ø{BORE_DIAMETER_MM:.0f} bore on the shaft axis")
            continue
        offset = line_distance(axis_point, axis_direction, bore["position"], bore["direction"])
        offsets.append(offset)
        check_close(errors, f"support {index} bore alignment", offset, HOLE_ALIGNMENT_MM, LINEAR_TOL_MM, "mm")
        clearance = bore["radius"] * 2.0 - LONG_JOURNAL_MM[0]
        clearances.append(clearance)
        check_close(
            errors,
            f"support {index} diametral clearance",
            clearance,
            DIAMETRAL_CLEARANCE_MM,
            DIAMETER_TOL_MM,
            "mm",
        )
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
    if clearances:
        measured.append(
            "bore clearance "
            + ", ".join(f"{value:.4f}" for value in clearances)
            + " mm on the diameter"
        )

    checks.append("shaft seated in both supports")
    for index, support in enumerate(supports, start=1):
        gap = float(shaft.distance(support))
        overlap = _common_volume(shaft, support)
        check_close(errors, f"shaft-to-support {index} gap", gap, 0.0, LINEAR_TOL_MM, "mm")
        check_close(errors, f"shaft-to-support {index} overlap", overlap, 0.0, VOLUME_TOL_MM3, "mm^3")
    measured.append("shoulders touch both supports; journals clear the bores; no solid overlap")

    checks.append("base holds both blocks")
    plate_bottom, plate_top = _check_base_holds(
        base, supports, bottoms, axis_direction, axis_point, errors, measured, GeomType
    )

    checks.append("fastener stack")
    up = _up_normal(axis_point, bottoms[0])
    block_fasteners, bench_fasteners = _split_shanks(supports, base, fasteners, up, errors, GeomType)
    if len(block_fasteners) != FASTENER_COUNT or len(bench_fasteners) != BENCH_FASTENER_COUNT:
        _report(spec_path, checks, errors, measured)
        return errors
    _check_fastener_stack(
        shaft,
        supports,
        block_fasteners,
        nuts,
        base,
        bottoms[0],
        axis_point,
        plate_bottom,
        plate_top,
        errors,
        measured,
        GeomType,
    )

    checks.append("bench mounting")
    _check_bench(
        shaft,
        supports,
        block_fasteners,
        bench_fasteners,
        nuts,
        base,
        bottoms[0],
        axis_point,
        plate_bottom,
        plate_top,
        errors,
        measured,
        GeomType,
    )

    checks.append("pulley on the long end")
    _check_pulley(pulley, shaft, supports, axis_point, axis_direction, errors, measured, GeomType)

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
    check_close(errors, "machine base volume", float(base.volume), PLATE_VOLUME_MM3, VOLUME_TOL_MM3, "mm^3")
    measured.append(f"machine base volume {float(base.volume):.4f} mm^3")
    for index, nut in enumerate(nuts, start=1):
        check_close(errors, f"nut {index} volume", float(nut.volume), NUT_VOLUME_MM3, VOLUME_TOL_MM3, "mm^3")
    measured.append(f"nut volume {float(nuts[0].volume):.4f} mm^3")
    check_close(errors, "pulley volume", float(pulley.volume), PULLEY_VOLUME_MM3, VOLUME_TOL_MM3, "mm^3")
    measured.append(f"pulley volume {float(pulley.volume):.4f} mm^3")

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

    checks.append("machine base")
    plan_plates = _sized(loops, PLATE_LENGTH_MM, PLATE_WIDTH_MM)
    if len(plan_plates) != 1:
        errors.append(f"expected 1 plan base plate, found {len(plan_plates)}")
    else:
        plate = plan_plates[0]
        for base_loop in bases:
            corners = (
                base_loop["min"],
                base_loop["max"],
                (base_loop["min"][0], base_loop["max"][1]),
                (base_loop["max"][0], base_loop["min"][1]),
            )
            if any(not _inside(plate, corner[0], corner[1]) for corner in corners):
                errors.append("a plan pillow-block base sits outside the machine base")
        measured.append("plan base plate covers both pillow blocks")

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
    shanks = [circle for circle in circles if abs(circle[2] * 2.0 - SHANK_DIAMETER_MM) <= DIAMETER_TOL_MM]
    nut_circles = [circle for circle in circles if abs(circle[2] * 2.0 - NUT_DIAMETER_MM) <= DIAMETER_TOL_MM]
    nut_bores = [circle for circle in circles if abs(circle[2] * 2.0 - NUT_BORE_MM) <= DIAMETER_TOL_MM]
    mount_holes = [hole for hole in holes if any(_inside(base, hole[0], hole[1]) for base in bases)]
    bench_holes = [hole for hole in holes if hole not in mount_holes]
    if len(mount_holes) != 4:
        errors.append(f"expected 4 mounting holes, found {len(mount_holes)}")
    if len(bench_holes) != BENCH_FASTENER_COUNT:
        errors.append(f"expected {BENCH_FASTENER_COUNT} bench holes, found {len(bench_holes)}")
    if len(bores) != 1:
        errors.append(f"expected 1 bore circle, found {len(bores)}")
    mount_shanks = [circle for circle in shanks if _on_circles(circle, mount_holes)]
    bench_shanks = [circle for circle in shanks if _on_circles(circle, bench_holes)]
    mount_nuts = [circle for circle in nut_circles if _on_circles(circle, mount_holes)]
    bench_nuts = [circle for circle in nut_circles if _on_circles(circle, bench_holes)]
    mount_nut_bores = [circle for circle in nut_bores if _on_circles(circle, mount_holes)]
    bench_nut_bores = [circle for circle in nut_bores if _on_circles(circle, bench_holes)]
    if len(mount_shanks) != FASTENER_COUNT:
        errors.append(f"expected {FASTENER_COUNT} shank circles, found {len(mount_shanks)}")
    if len(bench_shanks) != BENCH_FASTENER_COUNT:
        errors.append(f"expected {BENCH_FASTENER_COUNT} bench shank circles, found {len(bench_shanks)}")
    if len(mount_nuts) != NUT_COUNT:
        errors.append(f"expected {NUT_COUNT} nut circles, found {len(mount_nuts)}")
    if len(bench_nuts) != BENCH_FASTENER_COUNT:
        errors.append(f"expected {BENCH_FASTENER_COUNT} bench nut circles, found {len(bench_nuts)}")
    if len(mount_nut_bores) != NUT_COUNT:
        errors.append(f"expected {NUT_COUNT} nut bores, found {len(mount_nut_bores)}")
    if len(bench_nut_bores) != BENCH_FASTENER_COUNT:
        errors.append(f"expected {BENCH_FASTENER_COUNT} bench nut bores, found {len(bench_nut_bores)}")
    pulley_hub_circles = [
        circle for circle in circles if abs(circle[2] * 2.0 - PULLEY_HUB_DIAMETER_MM) <= DIAMETER_TOL_MM
    ]
    pulley_bore_circles = [
        circle for circle in circles if abs(circle[2] * 2.0 - PULLEY_BORE_MM) <= DIAMETER_TOL_MM
    ]
    other = [
        circle
        for circle in circles
        if circle not in holes
        and circle not in bores
        and circle not in shanks
        and circle not in nut_circles
        and circle not in nut_bores
        and circle not in pulley_hub_circles
        and circle not in pulley_bore_circles
    ]
    if other:
        errors.append(f"found {len(other)} unexpected circles")
    for shank in mount_shanks:
        if not mount_holes:
            break
        nearest = min(math.dist((shank[0], shank[1]), (hole[0], hole[1])) for hole in mount_holes)
        check_close(errors, "shank centred in a mounting hole", nearest, 0.0, LINEAR_TOL_MM, "mm")
    for nut in [*mount_nuts, *mount_nut_bores]:
        if not mount_holes:
            break
        nearest = min(math.dist((nut[0], nut[1]), (hole[0], hole[1])) for hole in mount_holes)
        check_close(errors, "nut centred on a mounting hole", nearest, 0.0, LINEAR_TOL_MM, "mm")
    for base in bases:
        inside = [hole for hole in mount_holes if _inside(base, hole[0], hole[1])]
        if len(inside) != 2:
            errors.append(f"a plan base contains {len(inside)} mounting holes, expected 2")
            continue
        separation = math.dist((inside[0][0], inside[0][1]), (inside[1][0], inside[1][1]))
        check_close(errors, "mounting-hole spacing", separation, MOUNT_HOLE_OFFSET_MM * 2.0, LINEAR_TOL_MM, "mm")
        midpoint = ((inside[0][0] + inside[1][0]) / 2.0, (inside[0][1] + inside[1][1]) / 2.0)
        base_center = _center(base)
        shift = math.dist(midpoint, base_center)
        check_close(errors, "mounting holes centred on the base", shift, 0.0, LINEAR_TOL_MM, "mm")
    if len(mount_holes) == 4 and len(bases) == 2:
        stations = sorted(_coord((hole[0], hole[1]), cross, origin) for hole in mount_holes)
        # Two shared lateral stations, each used by both supports.
        pair = (stations[0], stations[3])
        check_close(errors, "first hole station", abs(pair[0]), MOUNT_HOLE_OFFSET_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "second hole station", abs(pair[1]), MOUNT_HOLE_OFFSET_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, "hole stations are shared", stations[1], stations[0], LINEAR_TOL_MM, "mm")
        check_close(errors, "hole stations are shared", stations[2], stations[3], LINEAR_TOL_MM, "mm")
        measured.append("mounting holes share two stations across both supports")

    checks.append("bench holes")
    if len(plan_plates) == 1:
        for hole in bench_holes:
            if not _inside(plan_plates[0], hole[0], hole[1]):
                errors.append("a bench hole is outside the machine base")
    for hole in bench_holes:
        check_close(
            errors,
            "bench hole diameter",
            hole[2] * 2.0,
            BENCH_HOLE_DIAMETER_MM,
            DIAMETER_TOL_MM,
            "mm",
        )
        for base in bases:
            if _rect_distance(base, hole[0], hole[1]) + LINEAR_TOL_MM < hole[2]:
                errors.append("a bench hole intersects a pillow-block footprint")
    for shank in bench_shanks:
        if not bench_holes:
            break
        nearest = min(math.dist((shank[0], shank[1]), (hole[0], hole[1])) for hole in bench_holes)
        check_close(errors, "bench shank centred in a clearance hole", nearest, 0.0, LINEAR_TOL_MM, "mm")
    for nut in [*bench_nuts, *bench_nut_bores]:
        if not bench_holes:
            break
        nearest = min(math.dist((nut[0], nut[1]), (hole[0], hole[1])) for hole in bench_holes)
        check_close(errors, "bench nut centred on a clearance hole", nearest, 0.0, LINEAR_TOL_MM, "mm")
    if len(bench_holes) == BENCH_FASTENER_COUNT:
        measured.append(
            f"bench holes: {len(bench_holes)} clearance circles outside the pillow-block footprints, "
            f"ISO 273 {BENCH_CLEARANCE_NOMINAL} {BENCH_CLEARANCE_SERIES} {BENCH_HOLE_DIAMETER_MM:.4f} mm"
        )

    end_views = _sized(loops, BLOCK_LATERAL_MM, BLOCK_BASE_THICKNESS_MM)
    end_plates = _sized(loops, PLATE_WIDTH_MM, PLATE_THICKNESS_MM)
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
    if len(end_plates) != 1:
        errors.append(f"expected 1 end view of the machine base, found {len(end_plates)}")
    elif len(end_views) == 1:
        _check_plate_under_rect(end_plates[0], end_views[0], errors, "end view")
    if len(arcs) != 1:
        errors.append(f"expected 1 boss arc, found {len(arcs)}")
    elif len(bores) == 1:
        check_close(errors, "boss arc radius", arcs[0][2], BOSS_DIAMETER_MM / 2.0, DIAMETER_TOL_MM, "mm")
        check_close(errors, "boss arc centre x", arcs[0][0], bores[0][0], LINEAR_TOL_MM, "mm")
        check_close(errors, "boss arc centre y", arcs[0][1], bores[0][1], LINEAR_TOL_MM, "mm")

    profiles = _sized(loops, LONG_JOURNAL_MM[1] + LAND_LENGTH_MM + SHORT_JOURNAL_MM[1], LAND_DIAMETER_MM)
    side_bases = _sized(loops, BLOCK_ALONG_SHAFT_MM, BLOCK_BASE_THICKNESS_MM)
    side_plates = _sized(loops, PLATE_LENGTH_MM, PLATE_THICKNESS_MM)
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
    if len(side_plates) != 1:
        errors.append(f"expected 1 side view of the machine base, found {len(side_plates)}")
    elif len(side_bases) == 2:
        for base_loop in side_bases:
            _check_plate_under_rect(side_plates[0], base_loop, errors, "side view")
        measured.append("side base plate holds both pillow blocks")

    checks.append("pulley on the long end")
    _check_drawn_pulley(loops, bases, bores, pulley_hub_circles, pulley_bore_circles, errors, measured)

    _report(spec_path, checks, errors, measured)
    return errors


def _report(spec_path: Path, checks: list[str], errors: list[str], measured: list[str]) -> None:
    print_geometry_report(spec_path, TOLERANCES, checks, errors, measured)


def _check_drawn_pulley(loops, bases, bores, hub_circles, bore_circles, errors, measured) -> None:
    """Plan and side hub outlines, and end-view circles on the shaft axis."""
    hubs = _sized(loops, PULLEY_HUB_LENGTH_MM, PULLEY_HUB_DIAMETER_MM)
    if len(hubs) != 2:
        errors.append(f"expected 2 pulley hub outlines, found {len(hubs)}")
    else:
        plan_hub = min(hubs, key=lambda loop: _center(loop)[1])
        axis, origin = _separation_axis(bases[0], bases[1])
        cross = (-axis[1], axis[0])
        shift = abs(_coord(_center(plan_hub), cross, origin) - _coord(_center(bases[0]), cross, origin))
        check_close(errors, "plan pulley centred on the shaft", shift, 0.0, LINEAR_TOL_MM, "mm")
        hub_lo, hub_hi = _interval(plan_hub, axis, origin)
        base_lo, base_hi = _outer_interval(bases, axis, origin)
        long_rects = [
            loop
            for loop in _sized(loops, LONG_JOURNAL_MM[1], LONG_JOURNAL_MM[0])
            if abs(_coord(_center(loop), cross, origin)) <= LINEAR_TOL_MM
        ]
        if len(long_rects) != 1:
            errors.append("plan pulley was not checked because the long journal was not drawn")
        else:
            journal_lo, journal_hi = _interval(long_rects[0], axis, origin)
            if journal_lo < base_lo - LINEAR_TOL_MM:
                outside = hub_hi <= base_lo + LINEAR_TOL_MM
                on_stick = min(hub_hi, base_lo) - max(hub_lo, journal_lo)
            elif journal_hi > base_hi + LINEAR_TOL_MM:
                outside = hub_lo >= base_hi - LINEAR_TOL_MM
                on_stick = min(hub_hi, journal_hi) - max(hub_lo, base_hi)
            else:
                outside = False
                on_stick = 0.0
                errors.append("long journal does not protrude in the plan")
            if not outside:
                errors.append("plan pulley is not clear of the pillow blocks")
            if on_stick <= LINEAR_TOL_MM:
                errors.append("plan pulley is not on the protruding shaft end")
            else:
                measured.append(f"plan pulley sits {on_stick:.4f} mm on the protruding end")
    if len(hub_circles) != 1:
        errors.append(f"expected 1 pulley hub circle, found {len(hub_circles)}")
    if len(bore_circles) != 1:
        errors.append(f"expected 1 pulley bore circle, found {len(bore_circles)}")
    if len(bores) == 1 and len(hub_circles) == 1 and len(bore_circles) == 1:
        block = bores[0]
        for label, circle in (("pulley hub", hub_circles[0]), ("pulley bore", bore_circles[0])):
            check_close(errors, f"{label} centre x", circle[0], block[0], LINEAR_TOL_MM, "mm")
            check_close(errors, f"{label} centre y", circle[1], block[1], LINEAR_TOL_MM, "mm")
        measured.append("end-view pulley circles are on the shaft axis")


def _classify(solids: list, errors: list[str]):
    from build123d import GeomType

    shaft = None
    supports = []
    fasteners = []
    nuts = []
    base = None
    pulley = None
    for solid in solids:
        if _plain_shank(solid, GeomType):
            fasteners.append(solid)
            continue
        records = _cylinders(solid, GeomType)
        radii = [record["radius"] for record in records]
        land_faces = [record for record in records if _diameter_is(record["radius"], LAND_DIAMETER_MM)]
        if _span_of_length(land_faces, LAND_LENGTH_MM) is not None:
            if shaft is not None:
                errors.append("more than one solid carries the shaft land")
            shaft = solid
            continue
        if any(_diameter_is(radius, BORE_DIAMETER_MM) for radius in radii):
            supports.append(solid)
            continue
        if _is_nut(radii):
            nuts.append(solid)
            continue
        if _is_pulley(records):
            if pulley is not None:
                errors.append("more than one pulley")
            pulley = solid
            continue
        if base is not None:
            errors.append("more than one solid is a machine base")
        base = solid
    if shaft is None:
        errors.append("no solid carries the shaft land")
    return shaft, supports, fasteners, nuts, base, pulley


def _is_pulley(records: list[dict]) -> bool:
    """Plain hub: the catalogue bore and hub diameter, both the catalogue length."""
    bore = [record for record in records if _diameter_is(record["radius"], PULLEY_BORE_MM)]
    hub = [record for record in records if _diameter_is(record["radius"], PULLEY_HUB_DIAMETER_MM)]
    return (
        _span_of_length(bore, PULLEY_HUB_LENGTH_MM) is not None
        and _span_of_length(hub, PULLEY_HUB_LENGTH_MM) is not None
    )


def _check_pulley(pulley, shaft, supports, axis_point, axis_direction, errors, measured, geom_type) -> None:
    """The hub is coaxial with the shaft, the bore fits, and the hub misses both blocks."""
    records = _cylinders(pulley, geom_type)
    bore = _one_radius(records, PULLEY_BORE_MM, direction=axis_direction)
    hub = _one_radius(records, PULLEY_HUB_DIAMETER_MM, direction=axis_direction)
    if bore is None or hub is None:
        errors.append("pulley is not a plain hub on the shaft axis")
        return
    distance = line_distance(axis_point, axis_direction, bore["position"], bore["direction"])
    angle = _angle_deg(axis_direction, bore["direction"])
    check_close(errors, "pulley coaxial with the shaft", distance, 0.0, LINEAR_TOL_MM, "mm")
    check_close(errors, "pulley axis angle", angle, 0.0, ANGLE_TOL_DEG, "deg")
    bore_diameter = bore["radius"] * 2.0
    journal = LONG_JOURNAL_MM[0]
    check_close(errors, "pulley bore", bore_diameter, PULLEY_BORE_MM, DIAMETER_TOL_MM, "mm")
    check_close(errors, "pulley hub diameter", hub["radius"] * 2.0, PULLEY_HUB_DIAMETER_MM, DIAMETER_TOL_MM, "mm")
    if bore["span"] is None:
        errors.append("pulley bore length could not be measured")
    else:
        check_close(
            errors,
            "pulley hub length",
            bore["span"][1] - bore["span"][0],
            PULLEY_HUB_LENGTH_MM,
            LINEAR_TOL_MM,
            "mm",
        )
    fit = bore_diameter - journal
    if bore_diameter + DIAMETER_TOL_MM < journal:
        errors.append(
            f"pulley bore {bore_diameter:.4f} mm is smaller than the shaft {journal:.4f} mm"
        )
    check_close(errors, "pulley bore versus shaft diameter", fit, PULLEY_BORE_MM - journal, DIAMETER_TOL_MM, "mm")

    shaft_records = _cylinders(shaft, geom_type)
    journals = [record for record in shaft_records if _diameter_is(record["radius"], journal)]
    long_journal = _span_of_length(journals, LONG_JOURNAL_MM[1] - CHAMFER_MM)
    short_journal = _span_of_length(journals, SHORT_JOURNAL_MM[1] - CHAMFER_MM)
    face_stations = []
    for support in supports:
        face_stations.extend(_end_stations(support, axis_direction, geom_type))
    if long_journal is None or short_journal is None or len(face_stations) != 4:
        errors.append("pulley position was not checked because the shaft ends were not measured")
        return
    ordered = sorted(face_stations)
    pulley_lo, pulley_hi = _solid_span(pulley, axis_direction)
    shaft_lo, shaft_hi = _solid_span(shaft, axis_direction)
    if long_journal[0] < short_journal[0]:
        outer = ordered[0]
        stick_lo, stick_hi = shaft_lo, outer
        crosses = pulley_hi > outer + LINEAR_TOL_MM
    else:
        outer = ordered[3]
        stick_lo, stick_hi = outer, shaft_hi
        crosses = pulley_lo < outer - LINEAR_TOL_MM
    if crosses:
        errors.append("pulley crosses into a pillow block")
    on_stick = min(pulley_hi, stick_hi) - max(pulley_lo, stick_lo)
    if on_stick <= LINEAR_TOL_MM:
        errors.append("pulley is not on the protruding shaft end")
    worst = 0.0
    nearest = None
    for index, support in enumerate(supports, start=1):
        overlap = _common_volume(pulley, support)
        worst = max(worst, overlap)
        gap = float(pulley.distance(support))
        nearest = gap if nearest is None else min(nearest, gap)
        check_close(errors, f"pulley overlap with support {index}", overlap, 0.0, VOLUME_TOL_MM3, "mm^3")
    measured.append(
        f"pulley coaxial distance {distance:.4f} mm, angle {angle:.4f} deg, "
        f"bore {bore_diameter:.4f} mm versus shaft {journal:.4f} mm, "
        f"nearest block {0.0 if nearest is None else nearest:.4f} mm, "
        f"overlap with the blocks {worst:.4f} mm^3"
    )


def _is_nut(radii: list[float]) -> bool:
    has_outside = any(_diameter_is(radius, NUT_DIAMETER_MM) for radius in radii)
    has_bore = any(_diameter_is(radius, NUT_BORE_MM) for radius in radii)
    return has_outside and has_bore


def _sorted_size(solids: list) -> tuple[float, float, float]:
    boxes = [solid.bounding_box() for solid in solids]
    size = (
        max(box.max.X for box in boxes) - min(box.min.X for box in boxes),
        max(box.max.Y for box in boxes) - min(box.min.Y for box in boxes),
        max(box.max.Z for box in boxes) - min(box.min.Z for box in boxes),
    )
    return tuple(sorted(size))


def _plain_shank(solid, geom_type) -> bool:
    records = _cylinders(solid, geom_type)
    if len(records) != 1:
        return False
    return _diameter_is(records[0]["radius"], SHANK_DIAMETER_MM)


def _check_end_chamfers(shaft, axis_direction, errors, measured, geom_type) -> None:
    cones = _cones(shaft, axis_direction, geom_type)
    if len(cones) != 2:
        errors.append(f"shaft has {len(cones)} conical faces, expected 2 end chamfers")
        return
    shaft_lo, shaft_hi = _solid_span(shaft, axis_direction)
    at_low = False
    at_high = False
    small = LONG_JOURNAL_MM[0] / 2.0 - CHAMFER_MM
    large = LONG_JOURNAL_MM[0] / 2.0
    for index, cone in enumerate(cones, start=1):
        span = cone["span"]
        if span is None:
            errors.append(f"end chamfer {index} has no measurable length")
            continue
        check_close(errors, f"end chamfer {index} length", span[1] - span[0], CHAMFER_MM, LINEAR_TOL_MM, "mm")
        radii = sorted(cone["radii"])
        if len(radii) < 2:
            errors.append(f"end chamfer {index} is missing a circle")
        else:
            check_close(errors, f"end chamfer {index} small radius", radii[0], small, DIAMETER_TOL_MM, "mm")
            check_close(errors, f"end chamfer {index} large radius", radii[-1], large, DIAMETER_TOL_MM, "mm")
        if abs(span[0] - shaft_lo) <= LINEAR_TOL_MM:
            at_low = True
        if abs(span[1] - shaft_hi) <= LINEAR_TOL_MM:
            at_high = True
    if not at_low or not at_high:
        errors.append("end chamfers are not on the two free ends of the shaft")
    else:
        measured.append(f"end chamfers {CHAMFER_MM:.4f} mm on both free ends")


def _cones(solid, axis_direction, geom_type) -> list[dict]:
    direction = unit(axis_direction)
    records = []
    for face in solid.faces().filter_by(geom_type.CONE):
        radii = []
        for edge in face.edges():
            if edge.geom_type == geom_type.CIRCLE:
                radii.append(float(edge.radius))
        records.append({"span": _circle_span(face, direction, geom_type), "radii": radii})
    return records


def _check_base_holds(base, supports, bottoms, axis_direction, axis_point, errors, measured, geom_type):
    """One plate under both blocks. Returns the plate's bottom and top stations."""
    up = _up_normal(axis_point, bottoms[0])
    faces = _horizontal_faces(base, up, geom_type)
    if len(faces) < 2:
        errors.append(f"machine base has {len(faces)} horizontal faces, expected a top and a bottom")
        return None, None
    plate_bottom = min(face["station"] for face in faces)
    plate_top = max(face["station"] for face in faces)
    thickness = plate_top - plate_bottom
    check_close(errors, "machine base thickness", thickness, PLATE_THICKNESS_MM, LINEAR_TOL_MM, "mm")
    lateral = unit(cross(unit(axis_direction), up))
    for index, support in enumerate(supports, start=1):
        bottom_station = dot(bottoms[index - 1]["center"], up)
        check_close(
            errors,
            f"support {index} sits on the machine base",
            bottom_station,
            plate_top,
            LINEAR_TOL_MM,
            "mm",
        )
        gap = float(support.distance(base))
        overlap = _common_volume(support, base)
        check_close(errors, f"support {index} to machine base gap", gap, 0.0, LINEAR_TOL_MM, "mm")
        check_close(errors, f"support {index} overlap with the machine base", overlap, 0.0, VOLUME_TOL_MM3, "mm^3")
        _check_covers(base, support, axis_direction, errors, f"support {index} along the shaft")
        _check_covers(base, support, lateral, errors, f"support {index} across the shaft")
    measured.append(
        f"machine base thickness {thickness:.4f} mm, both blocks sit on one plate"
    )
    return plate_bottom, plate_top


def _check_covers(outer, inner, direction, errors, label: str) -> None:
    outer_lo, outer_hi = _solid_span(outer, direction)
    inner_lo, inner_hi = _solid_span(inner, direction)
    if outer_lo > inner_lo + LINEAR_TOL_MM or outer_hi + LINEAR_TOL_MM < inner_hi:
        errors.append(f"machine base does not cover {label}")


def _check_fastener_stack(
    shaft,
    supports,
    fasteners,
    nuts,
    base,
    bottom,
    axis_point,
    plate_bottom,
    plate_top,
    errors,
    measured,
    geom_type,
) -> None:
    """Plain shanks through the plate and the blocks, with one plain nut each."""
    up = _up_normal(axis_point, bottom)
    grips = []
    holes = []
    for index, support in enumerate(supports, start=1):
        thickness = _base_thickness(support, bottom, up, geom_type)
        if thickness is None:
            errors.append(f"support {index} base thickness could not be measured")
            continue
        grips.append(thickness)
        for record in _cylinders(support, geom_type):
            if not _diameter_is(record["radius"], MOUNT_HOLE_DIAMETER_MM):
                continue
            if _angle_deg(record["direction"], up) > ANGLE_TOL_DEG:
                continue
            holes.append((record, index - 1))
    plate_holes = []
    block_axes = [item[0] for item in holes]
    for record in _cylinders(base, geom_type):
        if not _diameter_is(record["radius"], MOUNT_HOLE_DIAMETER_MM):
            continue
        if _angle_deg(record["direction"], up) > ANGLE_TOL_DEG:
            continue
        # Bench holes share this diameter and are checked on their own.
        if _nearest_axis(record, block_axes, set()) is None:
            continue
        plate_holes.append(record)
    if len(grips) != 2 or plate_bottom is None or plate_top is None:
        return
    block_thickness = grips[0]
    check_close(errors, "pillow-block base thickness", block_thickness, BLOCK_BASE_THICKNESS_MM, LINEAR_TOL_MM, "mm")
    check_close(errors, "second base thickness", grips[1], block_thickness, LINEAR_TOL_MM, "mm")
    plate_thickness = plate_top - plate_bottom
    grip = plate_thickness + block_thickness
    if len(holes) != FASTENER_COUNT:
        errors.append(f"expected {FASTENER_COUNT} mounting holes for the shanks, found {len(holes)}")
    if len(plate_holes) != FASTENER_COUNT:
        errors.append(f"expected {FASTENER_COUNT} machine-base holes, found {len(plate_holes)}")
    nut_records = []
    for index, nut in enumerate(nuts, start=1):
        records = _cylinders(nut, geom_type)
        bore = _one_radius(records, NUT_BORE_MM, direction=up)
        outside = _one_radius(records, NUT_DIAMETER_MM, direction=up)
        if bore is None or outside is None or bore["span"] is None:
            errors.append(f"nut {index} is not a plain cylinder with a plain bore")
            continue
        nut_thickness = bore["span"][1] - bore["span"][0]
        check_close(errors, f"nut {index} thickness", nut_thickness, NUT_THICKNESS_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, f"nut {index} diameter", outside["radius"] * 2.0, NUT_DIAMETER_MM, DIAMETER_TOL_MM, "mm")
        check_close(errors, f"nut {index} bore", bore["radius"] * 2.0, NUT_BORE_MM, DIAMETER_TOL_MM, "mm")
        nut_records.append({"solid": nut, "bore": bore, "thickness": nut_thickness})
    required = grip + (nut_records[0]["thickness"] if nut_records else NUT_THICKNESS_MM)
    used_holes: set[int] = set()
    used_plate_holes: set[int] = set()
    used_nuts: set[int] = set()
    lengths = []
    for index, fastener in enumerate(fasteners, start=1):
        records = _cylinders(fastener, geom_type)
        record = records[0]
        length = None if record["span"] is None else record["span"][1] - record["span"][0]
        if length is None:
            errors.append(f"shank {index} length could not be measured")
            continue
        lengths.append(length)
        check_close(errors, f"shank {index} length", length, SHANK_LENGTH_MM, LINEAR_TOL_MM, "mm")
        check_close(errors, f"shank {index} diameter", record["radius"] * 2.0, SHANK_DIAMETER_MM, DIAMETER_TOL_MM, "mm")
        if length + LINEAR_TOL_MM < required:
            errors.append(
                f"shank {index} length {length:.4f} mm is shorter than the grip {grip:.4f} mm "
                f"plus the nut {required - grip:.4f} mm = {required:.4f} mm. "
                "The grip is the machine base plus one pillow-block base."
            )
        low, high = _solid_span(fastener, up)
        nut_top = plate_bottom + grip + (required - grip)
        if low > plate_bottom + LINEAR_TOL_MM or high + LINEAR_TOL_MM < nut_top:
            errors.append(f"shank {index} does not pass through the machine base, the block, and the nut")
        hole_index = _nearest_axis(record, [item[0] for item in holes], used_holes)
        if hole_index is None:
            errors.append(f"shank {index} is not centred in a mounting hole")
        else:
            used_holes.add(hole_index)
            distance = line_distance(
                record["position"],
                record["direction"],
                holes[hole_index][0]["position"],
                holes[hole_index][0]["direction"],
            )
            check_close(errors, f"shank {index} in its hole", distance, 0.0, LINEAR_TOL_MM, "mm")
        plate_index = _nearest_axis(record, plate_holes, used_plate_holes)
        if plate_index is None:
            errors.append(f"shank {index} is not centred in a machine-base hole")
        else:
            used_plate_holes.add(plate_index)
            distance = line_distance(
                record["position"],
                record["direction"],
                plate_holes[plate_index]["position"],
                plate_holes[plate_index]["direction"],
            )
            check_close(errors, f"shank {index} in the machine base", distance, 0.0, LINEAR_TOL_MM, "mm")
        nut_index = _nearest_axis(record, [item["bore"] for item in nut_records], used_nuts)
        if nut_index is None:
            errors.append(f"shank {index} has no plain-cylinder nut")
        else:
            used_nuts.add(nut_index)
            nut = nut_records[nut_index]
            distance = line_distance(
                record["position"], record["direction"], nut["bore"]["position"], nut["bore"]["direction"]
            )
            check_close(errors, f"nut on shank {index}", distance, 0.0, LINEAR_TOL_MM, "mm")
            nut_low, _nut_high = _solid_span(nut["solid"], up)
            block_top = plate_top + block_thickness
            check_close(errors, f"nut {nut_index + 1} sits on the block", nut_low, block_top, LINEAR_TOL_MM, "mm")
            seated = float(nut["solid"].distance(supports[holes[hole_index][1]])) if hole_index is not None else None
            if hole_index is None:
                errors.append(f"nut on shank {index} has no block to sit on")
            else:
                check_close(errors, f"nut on shank {index} gap", seated, 0.0, LINEAR_TOL_MM, "mm")
                check_close(
                    errors,
                    f"nut on shank {index} overlap with its block",
                    _common_volume(nut["solid"], supports[holes[hole_index][1]]),
                    0.0,
                    VOLUME_TOL_MM3,
                    "mm^3",
                )
            check_close(
                errors,
                f"nut on shank {index} overlap with the shank",
                _common_volume(nut["solid"], fastener),
                0.0,
                VOLUME_TOL_MM3,
                "mm^3",
            )
        for support_index, support in enumerate(supports, start=1):
            overlap = _common_volume(fastener, support)
            check_close(
                errors,
                f"shank {index} overlap with support {support_index}",
                overlap,
                0.0,
                VOLUME_TOL_MM3,
                "mm^3",
            )
        check_close(
            errors,
            f"shank {index} overlap with the machine base",
            _common_volume(fastener, base),
            0.0,
            VOLUME_TOL_MM3,
            "mm^3",
        )
        check_close(
            errors,
            f"shank {index} overlap with the shaft",
            _common_volume(fastener, shaft),
            0.0,
            VOLUME_TOL_MM3,
            "mm^3",
        )
    if lengths:
        measured.append(
            f"fastener stack: grip {grip:.4f} mm, plate {plate_thickness:.4f} mm, "
            f"block {block_thickness:.4f} mm, nut {required - grip:.4f} mm, "
            f"shank length {lengths[0]:.4f} mm, required {required:.4f} mm, no washer, no thread"
        )
    measured.append(
        "ISO 273: not applied. The bore is not a clearance hole, "
        "and this check measures the published mounting-hole diameter."
    )


def _split_shanks(supports, base, fasteners, up, errors, geom_type):
    """Block shanks sit in the block holes. Bench shanks sit in the other plate holes."""
    block_axes = []
    for support in supports:
        for record in _cylinders(support, geom_type):
            if not _diameter_is(record["radius"], MOUNT_HOLE_DIAMETER_MM):
                continue
            if _angle_deg(record["direction"], up) > ANGLE_TOL_DEG:
                continue
            block_axes.append(record)
    plate_holes = _vertical_holes(base, up, geom_type)
    mount_plate = []
    bench_plate = []
    used_blocks: set[int] = set()
    for record in plate_holes:
        index = _nearest_axis(record, block_axes, used_blocks)
        if index is None:
            bench_plate.append(record)
        else:
            used_blocks.add(index)
            mount_plate.append(record)
    block_fasteners = []
    bench_fasteners = []
    used_mount: set[int] = set()
    used_bench: set[int] = set()
    for index, fastener in enumerate(fasteners, start=1):
        records = _cylinders(fastener, geom_type)
        if len(records) != 1:
            errors.append(f"shank {index} is not a plain cylinder")
            continue
        record = records[0]
        mount_index = _nearest_axis(record, mount_plate, used_mount)
        if mount_index is not None:
            used_mount.add(mount_index)
            block_fasteners.append(fastener)
            continue
        bench_index = _nearest_axis(record, bench_plate, used_bench)
        if bench_index is not None:
            used_bench.add(bench_index)
            bench_fasteners.append(fastener)
            continue
        errors.append(f"shank {index} is not centred in a plate hole")
    if len(block_fasteners) != FASTENER_COUNT:
        errors.append(f"expected {FASTENER_COUNT} block-to-base shanks, found {len(block_fasteners)}")
    if len(bench_fasteners) != BENCH_FASTENER_COUNT:
        errors.append(f"expected {BENCH_FASTENER_COUNT} bench shanks, found {len(bench_fasteners)}")
    return block_fasteners, bench_fasteners


def _vertical_holes(solid, up: Vec3, geom_type) -> list[dict]:
    found = []
    for record in _cylinders(solid, geom_type):
        if _angle_deg(record["direction"], up) > ANGLE_TOL_DEG:
            continue
        if _diameter_is(record["radius"], MOUNT_HOLE_DIAMETER_MM) or _diameter_is(
            record["radius"], BENCH_HOLE_DIAMETER_MM
        ):
            found.append(record)
    return found


def _check_bench(
    shaft,
    supports,
    block_fasteners,
    bench_fasteners,
    nuts,
    base,
    bottom,
    axis_point,
    plate_bottom,
    plate_top,
    errors,
    measured,
    geom_type,
) -> None:
    """Four clearance holes outside the footprints, each with a plain bolt and nut."""
    if plate_bottom is None or plate_top is None:
        errors.append("bench mounting was not checked because the plate faces were not measured")
        return
    up = _up_normal(axis_point, bottom)
    block_axes = []
    for support in supports:
        for record in _cylinders(support, geom_type):
            if not _diameter_is(record["radius"], MOUNT_HOLE_DIAMETER_MM):
                continue
            if _angle_deg(record["direction"], up) > ANGLE_TOL_DEG:
                continue
            block_axes.append(record)
    plate_holes = _vertical_holes(base, up, geom_type)
    bench_holes = []
    used_blocks: set[int] = set()
    for record in plate_holes:
        index = _nearest_axis(record, block_axes, used_blocks)
        if index is None:
            bench_holes.append(record)
        else:
            used_blocks.add(index)
    if len(bench_holes) != BENCH_FASTENER_COUNT:
        errors.append(f"expected {BENCH_FASTENER_COUNT} bench clearance holes, found {len(bench_holes)}")
    plate_thickness = plate_top - plate_bottom
    check_close(errors, "bench plate thickness", plate_thickness, PLATE_THICKNESS_MM, LINEAR_TOL_MM, "mm")
    diameters = []
    for index, hole in enumerate(bench_holes, start=1):
        diameter = hole["radius"] * 2.0
        diameters.append(diameter)
        check_close(
            errors,
            f"bench hole {index} ISO 273 {BENCH_CLEARANCE_NOMINAL} {BENCH_CLEARANCE_SERIES}",
            diameter,
            BENCH_HOLE_DIAMETER_MM,
            DIAMETER_TOL_MM,
            "mm",
        )
        for support_index, support in enumerate(supports, start=1):
            if not _clear_of_footprint(hole["position"], hole["radius"], support, up):
                errors.append(
                    f"bench hole {index} intersects pillow-block {support_index} footprint"
                )
    bench_nuts = []
    for index, nut in enumerate(nuts, start=1):
        low, _high = _solid_span(nut, up)
        block_top = plate_top + BLOCK_BASE_THICKNESS_MM
        if abs(low - plate_top) <= LINEAR_TOL_MM:
            bench_nuts.append(nut)
        elif abs(low - block_top) > LINEAR_TOL_MM:
            errors.append(f"nut {index} sits on neither the pillow block nor the machine base")
    if len(bench_nuts) != BENCH_FASTENER_COUNT:
        errors.append(f"expected {BENCH_FASTENER_COUNT} bench nuts on the plate, found {len(bench_nuts)}")
    nut_records = []
    for index, nut in enumerate(bench_nuts, start=1):
        records = _cylinders(nut, geom_type)
        bore = _one_radius(records, NUT_BORE_MM, direction=up)
        outside = _one_radius(records, NUT_DIAMETER_MM, direction=up)
        if bore is None or outside is None or bore["span"] is None:
            errors.append(f"bench nut {index} is not a plain cylinder with a plain bore")
            continue
        nut_thickness = bore["span"][1] - bore["span"][0]
        check_close(errors, f"bench nut {index} thickness", nut_thickness, NUT_THICKNESS_MM, LINEAR_TOL_MM, "mm")
        check_close(
            errors, f"bench nut {index} diameter", outside["radius"] * 2.0, NUT_DIAMETER_MM, DIAMETER_TOL_MM, "mm"
        )
        check_close(errors, f"bench nut {index} bore", bore["radius"] * 2.0, NUT_BORE_MM, DIAMETER_TOL_MM, "mm")
        nut_low, _nut_high = _solid_span(nut, up)
        check_close(errors, f"bench nut {index} sits on the plate", nut_low, plate_top, LINEAR_TOL_MM, "mm")
        check_close(errors, f"bench nut {index} gap to the plate", float(nut.distance(base)), 0.0, LINEAR_TOL_MM, "mm")
        check_close(
            errors,
            f"bench nut {index} overlap with the plate",
            _common_volume(nut, base),
            0.0,
            VOLUME_TOL_MM3,
            "mm^3",
        )
        for support_index, support in enumerate(supports, start=1):
            check_close(
                errors,
                f"bench nut {index} overlap with support {support_index}",
                _common_volume(nut, support),
                0.0,
                VOLUME_TOL_MM3,
                "mm^3",
            )
        check_close(
            errors,
            f"bench nut {index} overlap with the shaft",
            _common_volume(nut, shaft),
            0.0,
            VOLUME_TOL_MM3,
            "mm^3",
        )
        nut_records.append({"solid": nut, "bore": bore, "thickness": nut_thickness})
    nut_thickness = nut_records[0]["thickness"] if nut_records else NUT_THICKNESS_MM
    stack = plate_thickness + nut_thickness
    used_holes: set[int] = set()
    used_nuts: set[int] = set()
    lengths = []
    for index, fastener in enumerate(bench_fasteners, start=1):
        records = _cylinders(fastener, geom_type)
        record = records[0]
        length = None if record["span"] is None else record["span"][1] - record["span"][0]
        if length is None:
            errors.append(f"bench shank {index} length could not be measured")
            continue
        lengths.append(length)
        check_close(
            errors, f"bench shank {index} diameter", record["radius"] * 2.0, SHANK_DIAMETER_MM, DIAMETER_TOL_MM, "mm"
        )
        if length <= stack + LINEAR_TOL_MM:
            errors.append(
                f"bench shank {index} length {length:.4f} mm is not longer than the plate "
                f"{plate_thickness:.4f} mm plus the nut {nut_thickness:.4f} mm"
            )
        low, high = _solid_span(fastener, up)
        nut_top = plate_top + nut_thickness
        if low > plate_bottom + LINEAR_TOL_MM or high + LINEAR_TOL_MM < nut_top:
            errors.append(f"bench shank {index} does not pass through the plate and the nut")
        if high <= nut_top + LINEAR_TOL_MM and plate_bottom - low <= LINEAR_TOL_MM:
            errors.append(
                f"bench shank {index} does not extend past the plate plus the nut"
            )
        hole_index = _nearest_axis(record, bench_holes, used_holes)
        if hole_index is None:
            errors.append(f"bench shank {index} is not centred in a clearance hole")
        else:
            used_holes.add(hole_index)
            distance = line_distance(
                record["position"],
                record["direction"],
                bench_holes[hole_index]["position"],
                bench_holes[hole_index]["direction"],
            )
            check_close(errors, f"bench shank {index} in its hole", distance, 0.0, LINEAR_TOL_MM, "mm")
        nut_index = _nearest_axis(record, [item["bore"] for item in nut_records], used_nuts)
        if nut_index is None:
            errors.append(f"bench shank {index} has no plain-cylinder nut")
        else:
            used_nuts.add(nut_index)
            nut = nut_records[nut_index]
            distance = line_distance(
                record["position"], record["direction"], nut["bore"]["position"], nut["bore"]["direction"]
            )
            check_close(errors, f"bench nut on shank {index}", distance, 0.0, LINEAR_TOL_MM, "mm")
            check_close(
                errors,
                f"bench nut on shank {index} overlap with the shank",
                _common_volume(nut["solid"], fastener),
                0.0,
                VOLUME_TOL_MM3,
                "mm^3",
            )
        for support_index, support in enumerate(supports, start=1):
            check_close(
                errors,
                f"bench shank {index} overlap with support {support_index}",
                _common_volume(fastener, support),
                0.0,
                VOLUME_TOL_MM3,
                "mm^3",
            )
        check_close(
            errors,
            f"bench shank {index} overlap with the machine base",
            _common_volume(fastener, base),
            0.0,
            VOLUME_TOL_MM3,
            "mm^3",
        )
        check_close(
            errors,
            f"bench shank {index} overlap with the shaft",
            _common_volume(fastener, shaft),
            0.0,
            VOLUME_TOL_MM3,
            "mm^3",
        )
        for block_index, block_fastener in enumerate(block_fasteners, start=1):
            check_close(
                errors,
                f"bench shank {index} overlap with block shank {block_index}",
                _common_volume(fastener, block_fastener),
                0.0,
                VOLUME_TOL_MM3,
                "mm^3",
            )
    if lengths and diameters:
        measured.append(
            f"bench mounting: {len(bench_holes)} clearance holes outside the pillow-block footprints, "
            f"ISO 273 {BENCH_CLEARANCE_NOMINAL} {BENCH_CLEARANCE_SERIES} {BENCH_HOLE_DIAMETER_MM:.4f} mm, "
            f"measured {diameters[0]:.4f} mm, shank {lengths[0]:.4f} mm, "
            f"plate {plate_thickness:.4f} mm plus nut {nut_thickness:.4f} mm"
        )


def _clear_of_footprint(point: Vec3, radius: float, support, up: Vec3) -> bool:
    """The hole disk misses the block's footprint on the base plane."""
    horizontal = [
        axis
        for axis in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        if abs(dot(axis, unit(up))) <= 0.5
    ]
    if len(horizontal) != 2:
        horizontal = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    along_axis, across_axis = horizontal
    along = dot(point, along_axis)
    across = dot(point, across_axis)
    along_lo, along_hi = _solid_span(support, along_axis)
    across_lo, across_hi = _solid_span(support, across_axis)
    nearest_along = min(max(along, along_lo), along_hi)
    nearest_across = min(max(across, across_lo), across_hi)
    distance = math.hypot(along - nearest_along, across - nearest_across)
    return distance + LINEAR_TOL_MM >= radius


def _on_circles(circle: tuple[float, float, float], group: list[tuple[float, float, float]]) -> bool:
    if not group:
        return False
    return min(math.dist((circle[0], circle[1]), (item[0], item[1])) for item in group) <= LINEAR_TOL_MM


def _rect_distance(loop: dict, x: float, y: float) -> float:
    nearest_x = min(max(x, loop["min"][0]), loop["max"][0])
    nearest_y = min(max(y, loop["min"][1]), loop["max"][1])
    return math.hypot(x - nearest_x, y - nearest_y)


def _nearest_axis(record: dict, candidates: list[dict], used: set[int]) -> int | None:
    best = None
    best_distance = None
    for index, candidate in enumerate(candidates):
        if index in used:
            continue
        distance = line_distance(
            record["position"], record["direction"], candidate["position"], candidate["direction"]
        )
        if best_distance is None or distance < best_distance:
            best = index
            best_distance = distance
    if best is None or best_distance is None or best_distance > LINEAR_TOL_MM:
        return None
    return best


def _horizontal_faces(solid, up: Vec3, geom_type) -> list[dict]:
    faces = []
    for face in solid.faces().filter_by(geom_type.PLANE):
        normal = face.normal_at()
        direction = (float(normal.X), float(normal.Y), float(normal.Z))
        if _angle_deg(direction, up) > ANGLE_TOL_DEG:
            continue
        center = face.center()
        point = (float(center.X), float(center.Y), float(center.Z))
        faces.append({"station": dot(point, unit(up))})
    return faces


def _check_plate_under_rect(plate: dict, block: dict, errors: list[str], label: str) -> None:
    """The block rectangle sits on the plate rectangle and stays inside its span."""
    up = _short_axis(plate)
    plate_lo, plate_hi = _interval(plate, up, (0.0, 0.0))
    block_lo, block_hi = _interval(block, up, (0.0, 0.0))
    # The plate is the thinner solid, so its far edge toward the block is the contact.
    if abs(block_lo - plate_hi) <= abs(block_hi - plate_lo):
        contact = plate_hi
        block_contact = block_lo
    else:
        contact = plate_lo
        block_contact = block_hi
    check_close(errors, f"{label} block sits on the machine base", block_contact, contact, LINEAR_TOL_MM, "mm")
    along = _long_axis(plate)
    plate_span = _interval(plate, along, (0.0, 0.0))
    block_span = _interval(block, along, (0.0, 0.0))
    if plate_span[0] > block_span[0] + LINEAR_TOL_MM or plate_span[1] + LINEAR_TOL_MM < block_span[1]:
        errors.append(f"{label} machine base does not cover a pillow block")


def _up_normal(axis_point: Vec3, bottom: dict) -> Vec3:
    normal = bottom["normal"]
    if dot(sub(axis_point, bottom["center"]), normal) < 0.0:
        normal = scale(normal, -1.0)
    return unit(normal)


def _base_thickness(solid, bottom: dict, up: Vec3, geom_type) -> float | None:
    origin = bottom["center"]
    heights = []
    for face in solid.faces().filter_by(geom_type.PLANE):
        normal = face.normal_at()
        direction = (float(normal.X), float(normal.Y), float(normal.Z))
        if _angle_deg(direction, up) > ANGLE_TOL_DEG:
            continue
        center = face.center()
        height = dot(sub((float(center.X), float(center.Y), float(center.Z)), origin), up)
        if height > LINEAR_TOL_MM:
            heights.append(height)
    if not heights:
        return None
    return min(heights)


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
