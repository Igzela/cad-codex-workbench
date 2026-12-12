"""Measure reimported CAD, including every instance and all potential clashes."""

import json
import math
from pathlib import Path

from cadquery.scripts.kerosene_cooler import (
    parameters,
    tube_positions,
    thermal,
    build_components,
    bolt_positions,
    model_version,
)
from validators.common.dxf_rules import normalize_xy_profiles
from validators.common.reporting import measurement_within_tolerance
from validators.common.spec_loader import load_spec
from validators.common.step_faces import cylindrical_faces


def _close(errors, label, value, expected, tol=0.02):
    if not measurement_within_tolerance(value, expected, tol):
        errors.append(
            f"{label}: measured {value:.6f}, expected {expected:.6f}, tolerance {tol:g}"
        )


def measure_cooler(spec_path: Path, step_path: Path, *, shape=None) -> dict:
    spec = load_spec(spec_path)
    p = parameters(spec)
    errors = []
    report = {
        "errors": errors,
        "thermal": thermal(spec),
        "linear_tolerance_mm": 0.02,
        "overlap_tolerance_mm3": 0.5,
    }
    try:
        from build123d import import_step

        if shape is None:
            shape = import_step(step_path)
    except Exception as exc:
        errors.append(f"STEP could not be parsed: {exc}")
        return report
    expected = build_components(spec)
    # Product names are retained by our STEP exporter. Reject unnamed/missing/extra products.
    children = list(shape.children)
    actual = {s.label: s for s in children}
    names = {s.label for s in expected}
    if len(actual) != len(children) or set(actual) != names:
        errors.append(
            f"instance products mismatch: expected {len(names)}, found {len(children)}; missing {sorted(names - set(actual))}, extra {sorted(set(actual) - names)}"
        )
        return report
    volumes = {}
    boxes = {}
    measured = {}
    for target in expected:
        name = target.label
        body = actual[name]
        solids = list(body.solids())
        if len(solids) != 1 or not body.is_valid:
            errors.append(f"{name}: expected one valid solid, found {len(solids)}")
        b = body.bounding_box()
        e = target.bounding_box()
        boxes[name] = b
        for field in ("min", "max"):
            for axis in ("X", "Y", "Z"):
                _close(
                    errors,
                    f"{name} bbox {field}.{axis}",
                    getattr(getattr(b, field), axis),
                    getattr(getattr(e, field), axis),
                )
        _close(
            errors,
            f"{name} volume",
            body.volume,
            target.volume,
            max(0.5, target.volume * 1e-8),
        )
        volumes[name] = body.volume
        measured[name] = {
            "volume_mm3": body.volume,
            "bbox_min_mm": list(b.min),
            "bbox_max_mm": list(b.max),
        }
    # Independent analytical checks, not just comparisons to the generator.
    tube_volume = (
        math.pi
        * ((p["tube_od"] / 2) ** 2 - (p["tube_od"] / 2 - p["tube_wall"]) ** 2)
        * p["tube_length"]
    )
    sheet_volume = (
        math.pi
        * (
            (p["flange_od"] / 2) ** 2
            - p["tube_count"] * ((p["tube_od"] + p["hole_clearance"]) / 2) ** 2
        )
        * p["tube_sheet_thickness"]
    )
    sheet_volume -= (
        len(bolt_positions(p))
        * math.pi
        * (p.get("flange_bolt_hole", 0) / 2) ** 2
        * p["tube_sheet_thickness"]
    )
    positions = tube_positions(p)
    holes = {}
    for i, (x, y) in enumerate(positions):
        name = f"tube_{i:03}"
        body = actual[name]
        _close(
            errors,
            name + " analytical volume",
            body.volume,
            tube_volume,
            max(0.5, tube_volume * 1e-8),
        )
        faces = cylindrical_faces(body)
        for radius in (p["tube_od"] / 2, p["tube_od"] / 2 - p["tube_wall"]):
            if not any(
                abs(f["radius"] - radius) < 0.01
                and abs(f["position"][0] - x) < 0.02
                and abs(f["position"][1] - y) < 0.02
                and abs(abs(f["direction"][2]) - 1) < 1e-6
                for f in faces
            ):
                errors.append(
                    f"{name}: cylindrical axis/radius missing at {(x, y)} radius {radius}"
                )
    for name in ("tube_sheet_front", "tube_sheet_rear"):
        body = actual[name]
        _close(
            errors,
            name + " analytical volume",
            body.volume,
            sheet_volume,
            max(0.5, sheet_volume * 1e-8),
        )
        faces = [
            f
            for f in cylindrical_faces(body)
            if abs(f["radius"] - (p["tube_od"] + p["hole_clearance"]) / 2) < 0.01
            and any(
                math.hypot(f["position"][0] - x, f["position"][1] - y) < 0.02
                for x, y in positions
            )
        ]
        holes[name] = len(faces)
        if len(faces) != p["tube_count"]:
            errors.append(f"{name}: hole count {len(faces)} != {p['tube_count']}")
        for x, y in positions:
            if not any(
                abs(f["position"][0] - x) < 0.02
                and abs(f["position"][1] - y) < 0.02
                and abs(abs(f["direction"][2]) - 1) < 1e-6
                for f in faces
            ):
                errors.append(f"{name}: missing axial hole at {(x, y)}")
    bolts = {}
    if bolt_positions(p):
        expected_flange_volume = (
            math.pi
            * ((p["flange_od"] / 2) ** 2 - (p["shell_id"] / 2 + p["shell_wall"]) ** 2)
            * p["flange_thickness"]
            - len(bolt_positions(p))
            * math.pi
            * (p["flange_bolt_hole"] / 2) ** 2
            * p["flange_thickness"]
        )
        for name in (
            "tube_sheet_front",
            "tube_sheet_rear",
            *(f"main_flange_{i}" for i in range(4)),
        ):
            if name.startswith("main_flange_"):
                _close(
                    errors,
                    name + " analytical volume",
                    actual[name].volume,
                    expected_flange_volume,
                    max(0.5, expected_flange_volume * 1e-8),
                )
            faces = cylindrical_faces(actual[name])
            count = 0
            for x, y in bolt_positions(p):
                matches = [
                    f
                    for f in faces
                    if abs(f["radius"] - p["flange_bolt_hole"] / 2) < 0.01
                    and math.hypot(f["position"][0] - x, f["position"][1] - y) < 0.02
                    and abs(abs(f["direction"][2]) - 1) < 1e-6
                ]
                if len(matches) != 1:
                    errors.append(f"{name}: bolt hole missing/duplicate at {(x, y)}")
                count += len(matches)
            bolts[name] = count
    # Broad phase skips disjoint AABBs only. Narrow phase tests every candidate;
    # there are no permitted positive-volume overlaps, including tube-sheet fits.
    candidate_pairs = 0
    clashes = []
    items = list(actual.items())
    for i, (name, a) in enumerate(items):
        ba = boxes[name]
        for other, b in items[i + 1 :]:
            bb = boxes[other]
            if any(
                min(getattr(ba.max, k), getattr(bb.max, k))
                - max(getattr(ba.min, k), getattr(bb.min, k))
                <= 1e-5
                for k in ("X", "Y", "Z")
            ):
                continue
            candidate_pairs += 1
            intersection = a.intersect(b)
            overlap = (
                0
                if intersection is None
                else (
                    intersection.volume
                    if hasattr(intersection, "volume")
                    else sum(s.volume for s in intersection)
                )
            )
            if overlap > 0.5:
                clashes.append([name, other, overlap])
                errors.append(f"interference {name}/{other}: {overlap:.4f} mm3")
    report.update(
        instance_count=len(actual),
        tube_count=p["tube_count"],
        tube_sheet_holes=holes,
        total_volume_mm3=sum(volumes.values()),
        components=measured,
        interference_candidate_pairs=candidate_pairs,
        clashes=clashes,
        allowed_contacts="zero-volume shell/sheet, shell/flange, shell/saddle, channel/head and divider/end faces; tube holes have positive radial clearance",
        model_version=model_version(p),
        flange_bolt_holes=bolts,
    )
    header = header_flow_regions(list(actual.values()), p)
    report["header_flow_regions"] = header
    if (
        header["front_count"] != 2
        or header["rear_count"] != 1
        or not header["front_ports_separated"]
        or not header["rear_ports_connected"]
    ):
        errors.append(f"tube-pass header topology mismatch: {header}")
    return report


def header_flow_regions(parts, p):
    """Actual planar fluid regions, excluding every solid at each header midplane."""
    from build123d import Face, Wire, Plane

    def regions(z):
        plane = Plane(origin=(0, 0, z))
        disk = Face(Wire.make_circle(p["shell_id"] / 2, plane))
        cutters = []
        for part in parts:
            box = part.bounding_box()
            if box.min.Z <= z <= box.max.Z:
                section = part.intersect(plane)
                cutters.extend(f for shape in section or [] for f in shape.faces())
        remaining = disk.cut(*cutters) if cutters else disk
        return [f for f in remaining.faces() if f.area > 1e-6]

    front_z = -p["channel_length"] / 2
    rear_z = p["tube_length"] + p["channel_length"] / 2
    front = regions(front_z)
    rear = regions(rear_z)

    def group(faces, z, sign):
        return [
            i
            for i, f in enumerate(faces)
            if f.is_inside((0, sign * p["shell_id"] / 4, z))
        ]

    fplus, fminus = group(front, front_z, 1), group(front, front_z, -1)
    rplus, rminus = group(rear, rear_z, 1), group(rear, rear_z, -1)
    return dict(
        front_count=len(front),
        rear_count=len(rear),
        front_ports_separated=len(fplus) == len(fminus) == 1 and fplus != fminus,
        rear_ports_connected=len(rplus) == len(rminus) == 1 and rplus == rminus,
        scope="ideal geometric midplane topology; no weld/seal or hydraulic certification",
    )


def validate_cooler_step(spec_path: Path, step_path: Path) -> list[str]:
    report = measure_cooler(spec_path, step_path)
    step_path.with_suffix(".measurements.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    print(
        f"cooler STEP: {report.get('instance_count', 0)} instances; {len(report['errors'])} errors; tolerance 0.02 mm / overlap 0.5 mm3"
    )
    return report["errors"]


def _pdf_has_marking(page, contents) -> bool:
    from pypdf.generic import ByteStringObject, TextStringObject

    segment_sizes = {b"l": 2, b"c": 6, b"v": 4, b"y": 4}
    paints_path = {b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"}
    text_types = (ByteStringObject, TextStringObject)
    subpath = has_segments = False
    for operands, operator in contents.operations:
        if operator == b"m" and len(operands) == 2:
            subpath = True
        elif operator == b"re" and len(operands) == 4:
            subpath = True
            has_segments |= bool(operands[2] or operands[3])
        elif subpath and operator in segment_sizes and len(operands) == segment_sizes[operator]:
            has_segments = True
        elif operator in paints_path:
            if has_segments:
                return True
            subpath = False
        elif operator == b"n":
            subpath = has_segments = False
        elif operator in (b"Tj", b"'", b'"') and operands and isinstance(operands[-1], text_types) and operands[-1]:
            return True
        elif operator == b"TJ" and operands and any(
            isinstance(piece, text_types) and piece for piece in operands[0]
        ):
            return True
        elif operator in (b"Do", b"sh") and operands:
            resources = page.get("/Resources")
            if resources:
                table = "/XObject" if operator == b"Do" else "/Shading"
                mapping = resources.get_object().get(table)
                if mapping and operands[0] in mapping.get_object():
                    return True
        elif operator == b"INLINE IMAGE" and operands.get("data"):
            return True
    return False


def validate_pdf(path: Path, expected_pages=3) -> list[str]:
    from pypdf import PdfReader

    errors = []
    try:
        pdf = PdfReader(path, strict=True)
        if len(pdf.pages) != expected_pages:
            errors.append(f"PDF page count {len(pdf.pages)} != {expected_pages}")
        for i, page in enumerate(pdf.pages):
            label = f"PDF page {i + 1}"
            unit = float(page.user_unit)
            rotation = page.rotation % 360
            if rotation % 90:
                errors.append(f"{label} has invalid rotation {rotation}")
            media = tuple(map(float, page.mediabox))
            crop = tuple(map(float, page.cropbox))
            if not all(map(math.isfinite, (*media, *crop, unit))) or unit <= 0:
                errors.append(f"{label} has invalid page box coordinates or user unit")
            else:
                box = (
                    max(media[0], crop[0]), max(media[1], crop[1]),
                    min(media[2], crop[2]), min(media[3], crop[3]),
                )
                for region, (left, bottom, right, top) in (("", media), (" visible", box)):
                    width, height = (right - left) * unit, (top - bottom) * unit
                    if rotation in (90, 270):
                        width, height = height, width
                    _close(errors, f"{label}{region} width mm", width * 25.4 / 72, 1189, 0.1)
                    _close(errors, f"{label}{region} height mm", height * 25.4 / 72, 841, 0.1)
            # ezdxf renders fonts as vector paths rather than PDF text objects.
            contents = page.get_contents()
            if contents is None or len(contents.get_data()) < 1000:
                errors.append(f"PDF page {i + 1} is empty")
            elif not _pdf_has_marking(page, contents):
                errors.append(f"PDF page {i + 1} has no marking instructions")
    except Exception as exc:
        errors.append(f"PDF could not be parsed: {exc}")
    return errors


def validate_cooler_dxf(spec_path: Path, dxf_path: Path) -> list[str]:
    import ezdxf

    p = parameters(load_spec(spec_path))
    errors = []
    try:
        doc = ezdxf.readfile(dxf_path)
    except Exception as exc:
        return [f"DXF could not be parsed: {exc}"]
    if doc.units != ezdxf.units.MM:
        errors.append("DXF units must be mm")
    audit = doc.audit()
    if audit.has_errors:
        errors.append(f"DXF audit: {len(audit.errors)} errors")
    normalize_xy_profiles(doc.modelspace(), errors)
    holes = list(doc.modelspace().query('CIRCLE[layer=="TUBE_HOLES"]'))
    if len(holes) != p["tube_count"]:
        errors.append(f"DXF hole count {len(holes)} != {p['tube_count']}")
    remaining = list(holes)
    for x, y in tube_positions(p):
        match = next(
            (
                h
                for h in remaining
                if math.hypot(h.dxf.center.x - x, h.dxf.center.y - y) < 0.02
            ),
            None,
        )
        if match is None:
            errors.append(f"DXF missing hole at {(x, y)}")
        else:
            _close(
                errors,
                "DXF hole diameter",
                2 * match.dxf.radius,
                p["tube_od"] + p["hole_clearance"],
            )
            remaining.remove(match)
    profiles = list(doc.modelspace().query('CIRCLE[layer=="PROFILE"]'))
    if len(profiles) != 1:
        errors.append("DXF tube sheet outline missing")
    else:
        _close(errors, "DXF tube sheet OD", 2 * profiles[0].dxf.radius, p["flange_od"])
    layouts = [l for l in doc.layouts if l.name != "Model"]
    if len(layouts) != 3:
        errors.append("DXF requires three A0 layouts")
    for layout in layouts:
        _close(errors, layout.name + " paper width", layout.dxf.paper_width, 1189, 0.1)
        _close(errors, layout.name + " paper height", layout.dxf.paper_height, 841, 0.1)
        if len(layout.query("DIMENSION")) == 0:
            errors.append(f"{layout.name}: no dimension entities")
    errors.extend(validate_pdf(dxf_path.with_suffix(".pdf")))
    errors.extend(validate_drawing_evidence(spec_path, dxf_path, doc))
    return errors


def _xy_bounds(shape):
    bounds = shape.bounding_box()
    return bounds.min.X, bounds.min.Y, bounds.max.X, bounds.max.Y


def _hatch_placement_errors(errors, view, outline, faces, drawn):
    if not outline.has_data or not faces:
        return
    local = [_xy_bounds(face) for _, face in faces]
    scale = view["scale"]
    # Register the measured section to the actual DXF cut outline.
    dx = (
        outline.extmin.x + outline.extmax.x
        - scale * (min(box[0] for box in local) + max(box[2] for box in local))
    ) / 2
    dy = (
        outline.extmin.y + outline.extmax.y
        - scale * (min(box[1] for box in local) + max(box[3] for box in local))
    ) / 2

    def paper_bounds(wire):
        return tuple(value * scale + offset for value, offset in zip(_xy_bounds(wire), (dx, dy, dx, dy)))

    def deviation(expected, actual):
        if len(expected) != len(actual):
            return math.inf
        return max(abs(a - b) for first, second in zip(expected, actual) for a, b in zip(first, second))

    # Allow the declared paper bounds band plus the model-space hatch chord error.
    tolerance = 0.05 + 0.04 * scale
    for name, face in faces:
        label = f"{view['id']} / {name} section hatch placement"
        expected = (paper_bounds(face.outer_wire()), *sorted(paper_bounds(w) for w in face.inner_wires()))
        choices = drawn.get(name)
        if not choices:
            errors.append(f"{label}: missing hatch loop evidence")
            continue
        index = min(range(len(choices)), key=lambda index: deviation(expected, choices[index]))
        error = deviation(expected, choices.pop(index))
        if not math.isfinite(error):
            errors.append(f"{label}: boundary loop count differs from the STEP section")
        else:
            _close(errors, label, error, 0, tolerance)


def _tube_end_errors(errors, view, tube, drawn):
    from build123d import GeomType
    from cadquery.scripts.drawing_geometry import project

    if (
        view["kind"] != "occt_projection"
        or view["sheet"] != "02-bundle"
        or view["layer"] != "TUBE_END_VISIBLE"
        or view["components"] != ["tube_000"]
    ):
        errors.append("TUBE_END: view metadata does not identify the bundle tube end")
        return
    scale = view["scale"]
    if not math.isfinite(scale) or scale <= 0:
        errors.append("TUBE_END: scale must be finite and positive")
        return
    projected, _ = project(tube, (0, 0, 1), (0, 1, 0))
    if len(projected) != 2 or any(edge.geom_type != GeomType.CIRCLE or not edge.is_closed for edge in projected):
        errors.append("TUBE_END: STEP projection lacks two closed round contours")
        return
    if len(drawn) != 2 or any(entity.dxftype() != "CIRCLE" for entity in drawn):
        errors.append("TUBE_END: expected two DXF circle contours")
        return
    normalize_xy_profiles(drawn, errors)
    expected_inner, expected_outer = sorted(projected, key=lambda edge: edge.radius)
    drawn_inner, drawn_outer = sorted(drawn, key=lambda circle: circle.dxf.radius)
    for label, actual, expected in (
        ("inner", drawn_inner, expected_inner),
        ("outer", drawn_outer, expected_outer),
    ):
        _close(errors, f"TUBE_END {label} radius", actual.dxf.radius / scale, expected.radius)
    actual_offset = (drawn_inner.dxf.center - drawn_outer.dxf.center) / scale
    expected_offset = expected_inner.arc_center - expected_outer.arc_center
    _close(errors, "TUBE_END inner contour offset x", actual_offset.x, expected_offset.X)
    _close(errors, "TUBE_END inner contour offset y", actual_offset.y, expected_offset.Y)


def validate_drawing_evidence(spec_path, dxf_path, doc):
    """Re-measure paper geometry and section areas against the imported STEP.

    The generator's JSON supplies view intent, never the expected solid area.
    Section areas are independently computed from the STEP which was exported.
    """
    import csv
    from collections import Counter, defaultdict
    from ezdxf import bbox
    from ezdxf.entities.boundary_paths import PolylinePath
    from build123d import Plane, import_step
    from cadquery.scripts.drawing_geometry import section_faces, polygon_area
    from autocad.scripts.cooler_drawing import bill_of_materials

    errors = []
    try:
        data = json.loads(dxf_path.with_suffix(".drawing.json").read_text())
        imported = import_step(dxf_path.with_suffix(".step"))
        bodies = {s.label: s for s in imported.children}
        p = parameters(load_spec(spec_path))
        if data.get("schema") != 2:
            errors.append("drawing evidence schema is not 2")
        expected_bom = bill_of_materials(list(bodies.values()), p)
        if data.get("bom") != expected_bom:
            errors.append("drawing BOM differs from actual STEP instances")
        if data.get("component_count") != len(bodies):
            errors.append("drawing component count differs from STEP")
        views = data.get("views", [])
        if len({v["id"] for v in views}) != len(views) or len(views) < 15:
            errors.append("missing/duplicate required model views")
        required = {
            "ASSEMBLY",
            "LONG_SECTION",
            "HEADER_SECTION",
            "JOINT_DETAIL",
            "SHEET_FRONT",
            "SHEET_SECTION",
            "BAFFLE_FRONT",
            "TUBE_END",
            "SHELL_SIDE",
            "FLANGE_END",
            "NOZZLE_SIDE",
            "SADDLE_ISO",
        }
        if not required.issubset({v["id"] for v in views}):
            errors.append("drawing lacks required assembly/part/section views")
        for view in views:
            layout = doc.layouts.get(view["sheet"])
            edges = [e for e in layout if e.dxf.layer == view["layer"]]
            if not edges:
                errors.append(f"{view['id']}: no B-rep edge entities")
            bounds = bbox.extents(edges)
            if bounds.has_data:
                measured = [
                    bounds.extmin.x,
                    bounds.extmin.y,
                    bounds.extmax.x,
                    bounds.extmax.y,
                ]
                for value, expected in zip(measured, view["bounds_mm"]):
                    _close(errors, view["id"] + " paper extent", value, expected, 0.05)
                if (
                    measured[0] < 25
                    or measured[1] < 75
                    or measured[2] > 1174
                    or measured[3] > 798
                ):
                    errors.append(
                        f"{view['id']}: view crosses drawing frame/title area"
                    )
            if view["id"] == "TUBE_END":
                _tube_end_errors(errors, view, bodies["tube_000"], edges)
            if view["kind"] != "brep_section":
                continue
            if not math.isfinite(view["scale"]) or view["scale"] <= 0:
                errors.append(f"{view['id']}: section scale must be finite and positive")
                continue
            plane = Plane(
                origin=view["plane_origin"],
                x_dir=view["plane_x"],
                z_dir=view["plane_normal"],
            )
            faces = section_faces(
                [bodies[n] for n in view["components"]], plane, view.get("window")
            )
            actual_areas = Counter()
            for name, face in faces:
                actual_areas[name] += face.area
            hatch_areas = Counter()
            hatch_bounds = defaultdict(list)
            count = 0
            for hatch in layout.query("HATCH"):
                if not hatch.has_xdata("CAD_WORKBENCH"):
                    continue
                tags = hatch.get_xdata("CAD_WORKBENCH")
                if tags[0].value != view["id"]:
                    continue
                name = tags[1].value
                count += 1
                if (
                    tuple(hatch.dxf.extrusion) != (0, 0, 1)
                    or abs(hatch.dxf.elevation.z) > 1e-7
                ):
                    errors.append(f"{view['id']} / {name}: hatch must lie in the sheet plane")
                    continue
                outer, inner = [], []
                for boundary in hatch.paths:
                    if not isinstance(boundary, PolylinePath) or not boundary.is_closed or any(
                        v[2] for v in boundary.vertices if len(v) > 2
                    ):
                        raise ValueError(f"{view['id']} / {name}: hatch needs closed straight-sided polylines")
                    vertices = [(v[0], v[1]) for v in boundary.vertices]
                    if len(vertices) < 3 or not all(math.isfinite(value) for point in vertices for value in point):
                        raise ValueError(f"{view['id']} / {name}: hatch boundary coordinates are invalid")
                    xs, ys = zip(*vertices)
                    is_outer = boundary.path_type_flags & 1
                    (outer if is_outer else inner).append((min(xs), min(ys), max(xs), max(ys)))
                    area = polygon_area(vertices) / view["scale"] ** 2
                    hatch_areas[name] += area if is_outer else -area
                if len(outer) != 1:
                    errors.append(f"{view['id']} / {name}: hatch needs one outer boundary")
                    continue
                hatch_bounds[name].append((outer[0], *sorted(inner)))
            if count != len(faces):
                errors.append(f"{view['id']}: missing/extra section faces")
            if set(hatch_areas) != set(actual_areas):
                errors.append(
                    f"{view['id']}: section components differ from STEP intersection"
                )
            for name, area in actual_areas.items():
                _close(
                    errors,
                    f"{view['id']} / {name} section area",
                    hatch_areas[name],
                    area,
                    max(1, area * 0.004),
                )
            _hatch_placement_errors(errors, view, bounds, faces, hatch_bounds)
        values = dict(
            p,
            overall_length=p["tube_length"]
            + 2 * (p["channel_length"] + p["cover_thickness"]),
            shell_length=p["tube_length"] - 2 * p["tube_sheet_thickness"],
            shell_od=p["shell_id"] + 2 * p["shell_wall"],
            baffle_od=p["shell_id"] - 2 * p["baffle_clearance"],
            tube_id=p["tube_od"] - 2 * p["tube_wall"],
            nozzle_id=p["nozzle_od"] - 2 * p["nozzle_wall"],
        )
        dimensions = data.get("dimensions", [])
        required_dimensions = Counter(
            (sheet, field)
            for sheet, fields in {
                "01-assembly": ("overall_length", "tube_length"),
                "02-bundle": ("flange_od", "tube_sheet_thickness", "baffle_thickness",
                              "baffle_od", "tube_od", "tube_id"),
                "03-parts": ("shell_length", "channel_length", "flange_od", "flange_thickness",
                             "shell_od", "shell_od", "nozzle_od", "nozzle_id", "nozzle_length",
                             "cover_thickness", "support_width"),
            }.items()
            for field in fields
        )
        if bolt_positions(p):
            required_dimensions.update(
                ("02-bundle", field) for field in ("flange_bolt_circle", "flange_bolt_hole")
            )
        listed_dimensions = Counter((dim["sheet"], dim["field"]) for dim in dimensions)
        for (sheet, field), count in (required_dimensions - listed_dimensions).items():
            errors.append(f"{sheet}: missing {count} required dimension(s) for {field}")
        handles = set()
        for dim in dimensions:
            if dim["handle"] in handles:
                errors.append(f"duplicate dimension handle: {dim['handle']}")
                continue
            handles.add(dim["handle"])
            entity = doc.entitydb.get(dim["handle"])
            if entity is None or entity.dxftype() != "DIMENSION":
                errors.append("missing dimension entity: " + dim["field"])
                continue
            layout = entity.get_layout()
            if layout is None or layout.name != dim["sheet"] or entity.dxf.layer != "DIMENSIONS":
                errors.append(f"{dim['field']}: dimension is outside the declared sheet or layer")
                continue
            _close(
                errors,
                dim["field"] + " dimension",
                entity.get_measurement() / dim["scale"],
                values[dim["field"]],
                0.03,
            )
            if entity.dxf.text not in ("<>", "%%c<>"):
                errors.append(
                    dim["field"] + ": dimension text overrides its measurement"
                )
            override = entity.get_acad_dstyle(entity.get_dim_style())
            _close(
                errors,
                dim["field"] + " displayed scale",
                override.get("dimlfac", 1),
                1 / dim["scale"],
                1e-8,
            )
        with dxf_path.with_suffix(".holes.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        if len(rows) != p["tube_count"]:
            errors.append("hole coordinate table count differs from model")
        for row, (x, y) in zip(rows, tube_positions(p)):
            _close(errors, "hole table x", float(row["x_mm"]), x)
            _close(errors, "hole table y", float(row["y_mm"]), y)
            if int(row["pass_group"]) != (1 if y > 0 else 2):
                errors.append("hole coordinate table pass group mismatch")
        circles = list(doc.modelspace().query('CIRCLE[layer=="BOLT_HOLES"]'))
        if len(circles) != len(bolt_positions(p)):
            errors.append("DXF bolt-hole count differs from spec")
        for x, y in bolt_positions(p):
            if not any(
                math.hypot(c.dxf.center.x - x, c.dxf.center.y - y) < 0.02
                and abs(c.dxf.radius * 2 - p["flange_bolt_hole"]) < 0.02
                for c in circles
            ):
                errors.append("DXF bolt-hole geometry mismatch")
    except Exception as exc:
        errors.append(f"drawing evidence could not be parsed/measured: {exc}")
    return errors
