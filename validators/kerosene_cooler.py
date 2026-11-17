"""Measure reimported CAD, including every instance and all potential clashes."""

import json
import math
from pathlib import Path

from cadquery.scripts.kerosene_cooler import (
    parameters,
    tube_positions,
    thermal,
    build_components,
)
from validators.common.spec_loader import load_spec
from validators.common.step_faces import cylindrical_faces


def _close(errors, label, value, expected, tol=0.02):
    if abs(value - expected) > tol:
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
        model_version="kerosene-cooler-v1",
    )
    return report


def validate_cooler_step(spec_path: Path, step_path: Path) -> list[str]:
    report = measure_cooler(spec_path, step_path)
    step_path.with_suffix(".measurements.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    print(
        f"cooler STEP: {report.get('instance_count', 0)} instances; {len(report['errors'])} errors; tolerance 0.02 mm / overlap 0.5 mm3"
    )
    return report["errors"]


def validate_pdf(path: Path, expected_pages=3) -> list[str]:
    from pypdf import PdfReader

    errors = []
    try:
        pdf = PdfReader(path, strict=True)
        if len(pdf.pages) != expected_pages:
            errors.append(f"PDF page count {len(pdf.pages)} != {expected_pages}")
        for i, page in enumerate(pdf.pages):
            _close(
                errors,
                f"PDF page {i + 1} width mm",
                float(page.mediabox.width) * 25.4 / 72,
                1189,
                0.1,
            )
            _close(
                errors,
                f"PDF page {i + 1} height mm",
                float(page.mediabox.height) * 25.4 / 72,
                841,
                0.1,
            )
            # ezdxf renders fonts as vector paths rather than PDF text objects.
            contents = page.get_contents()
            if contents is None or len(contents.get_data()) < 1000:
                errors.append(f"PDF page {i + 1} is empty")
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
    return errors
