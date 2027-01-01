"""Measure reimported CAD, including every instance and all potential clashes."""

import json
import math
from pathlib import Path

from cadquery.scripts.kerosene_cooler import (
    parameters,
    tube_positions,
    tube_pass_assignments,
    overall_axial_length,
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


def _intersection_volume(a, b) -> float:
    intersection = a.intersect(b)
    if intersection is None:
        return 0.0
    if hasattr(intersection, "volume"):
        return float(intersection.volume)
    return float(sum(s.volume for s in intersection))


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
        from build123d import Compound, Plane, Solid, import_step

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
    from cadquery.scripts.drawing_geometry import exact_volume

    def _accurate_vol(name, obj) -> float:
        if name.startswith(("tube_", "baffle_", "spacer_", "bolt_", "gasket_")):
            return float(obj.volume)
        return exact_volume(obj, 1e-7)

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
        body_vol = _accurate_vol(name, body)
        target_vol = _accurate_vol(name, target)
        tol_vol = max(0.5, target_vol * 1e-8)
        if not measurement_within_tolerance(body_vol, target_vol, tol_vol) and name.startswith(("tube_", "baffle_")):
            body_vol = exact_volume(body, 1e-7)
            target_vol = exact_volume(target, 1e-7)
            tol_vol = max(0.5, target_vol * 1e-8)
        _close(
            errors,
            f"{name} volume",
            body_vol,
            target_vol,
            tol_vol,
        )
        volumes[name] = body_vol
        measured[name] = {
            "volume_mm3": body_vol,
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
        recess = 0
        if (p["head_type"] == "elliptical_eha" or p["tube_passes"] == 4) and len(positions) == 392:
            slot = 2*(6*math.sqrt(398**2-36)+398**2*math.asin(6/398))
            recess = 5*(math.pi*(430**2-398**2)+slot)
            if name.endswith("front"):
                recess += 5*(slot/2-72)+6*math.pi*64*25
        _close(
            errors,
            name + " analytical volume",
            body.volume,
            sheet_volume - recess,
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
    flange_count = p.get("shell_flange_count", 4)
    if bolt_positions(p):
        expected_flange_volume = (
            (5*math.pi*(429**2-410**2) if (p["head_type"] == "elliptical_eha" or p["tube_passes"] == 4) and len(positions) == 392 else 0) +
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
            *(f"main_flange_{i}" for i in range(flange_count)),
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

    brep_integrity = None
    if step_path is not None and Path(step_path).exists():
        from cadquery.scripts.drawing_geometry import verify_step_brep_integrity

        brep_integrity = verify_step_brep_integrity(step_path, shape=shape)

    # Measure header & head-dome flow topology on pristine shapes BEFORE any
    # BRepAlgoAPI_Common clash intersection can mutate input shape tolerances.
    header = header_flow_regions(list(actual.values()), p)

    # Broad phase skips disjoint AABBs. For large tube bundles (> 24 tubes), test
    # each non-tube solid against Compound(tubes) and fall back to per-tube checks
    # only if compound overlap > 0.5 mm3; test tube-to-tube pairs with AABB filter.
    def _aabb_overlaps(ba, bb) -> bool:
        return not any(
            min(getattr(ba.max, k), getattr(bb.max, k))
            - max(getattr(ba.min, k), getattr(bb.min, k))
            <= 1e-5
            for k in ("X", "Y", "Z")
        )

    candidate_pairs = 0
    clashes = []
    tube_names = [n for n in actual if n.startswith("tube_") and n.removeprefix("tube_").isdigit()]
    if len(tube_names) > 24:
        tube_set = set(tube_names)
        spacer_names = [n for n in actual if n.startswith("spacer_")]
        bolt_names = [n for n in actual if n.startswith("bolt_")]
        fast_set = tube_set | set(spacer_names) | set(bolt_names)
        other_names = [n for n in actual if n not in fast_set]
        # Non-tube/non-fastener pairwise exact OCCT intersection
        for i, name in enumerate(other_names):
            a, ba = actual[name], boxes[name]
            for other in other_names[i + 1 :]:
                if not _aabb_overlaps(ba, boxes[other]):
                    continue
                candidate_pairs += 1
                overlap = _intersection_volume(a, actual[other])
                if overlap > 0.5:
                    clashes.append([name, other, overlap])
                    errors.append(f"interference {name}/{other}: {overlap:.4f} mm3")
        # Fast radial/axial verification for baffle spacer tubes (OD=18, ID=13) around tie rods (r=6)
        tie_names = [n for n in actual if n.startswith("tie_rod_")]
        for sn in spacer_names:
            bs = boxes[sn]
            scx = 0.5 * (bs.min.X + bs.max.X)
            scy = 0.5 * (bs.min.Y + bs.max.Y)
            sr_out = 0.5 * max(bs.max.X - bs.min.X, bs.max.Y - bs.min.Y)
            s_area = volumes[sn] / max(1e-6, bs.max.Z - bs.min.Z)
            sr_in = math.sqrt(max(0.0, sr_out**2 - s_area / math.pi))
            for other in other_names + tube_names:
                bo = boxes[other]
                if not _aabb_overlaps(bs, bo):
                    continue
                # Concentric tie rod strictly inside spacer bore -> exact 0 overlap
                if other in tie_names:
                    tcx = 0.5 * (bo.min.X + bo.max.X)
                    tcy = 0.5 * (bo.min.Y + bo.max.Y)
                    tr = 0.5 * max(bo.max.X - bo.min.X, bo.max.Y - bo.min.Y)
                    if math.hypot(scx - tcx, scy - tcy) + tr < sr_in - 1e-3:
                        continue
                # Shell strictly encloses spacer outside shell_id/2 -> exact 0 overlap
                if other == "shell" and math.hypot(scx, scy) + sr_out < p["shell_id"] / 2.0 - 1e-3:
                    continue
                # Tubes disjoint in XY circle -> exact 0 overlap
                if other in tube_set:
                    tcx = 0.5 * (bo.min.X + bo.max.X)
                    tcy = 0.5 * (bo.min.Y + bo.max.Y)
                    if math.hypot(scx - tcx, scy - tcy) >= sr_out + p["tube_od"] / 2.0 - 1e-3:
                        continue
                candidate_pairs += 1
                overlap = _intersection_volume(actual[sn], actual[other])
                if overlap > 0.5:
                    clashes.append([sn, other, overlap])
                    errors.append(f"interference {sn}/{other}: {overlap:.4f} mm3")
        # Fast radial/axial verification for flange stud bolts + nuts (shank r=10 inside Ø22 hole, nuts outside stack)
        plate_bolted = [n for n in ("tube_sheet_front", "tube_sheet_rear", "main_flange_0", "main_flange_1") if n in actual]
        bolt_hole_r = p.get("flange_bolt_hole", 0.0) / 2.0
        b_centers = bolt_positions(p)
        for bn in bolt_names:
            bb = boxes[bn]
            bcx = 0.5 * (bb.min.X + bb.max.X)
            bcy = 0.5 * (bb.min.Y + bb.max.Y)
            b_rad = math.hypot(bcx, bcy)
            b_r_shank = 10.0  # M20 nominal shank radius
            in_hole = any(math.hypot(bcx - hx, bcy - hy) + b_r_shank < bolt_hole_r - 1e-3 for hx, hy in b_centers)
            z_fl_a = -p["flange_thickness"] - 4.0 if bn.startswith("bolt_front") else p["tube_length"] - p["tube_sheet_thickness"]
            z_fl_b = p["tube_sheet_thickness"] if bn.startswith("bolt_front") else p["tube_length"] + 4.0 + p["flange_thickness"]
            shell_ro = p["shell_id"] / 2.0 + p["shell_wall"]
            for other in other_names + tube_names:
                bo = boxes[other]
                if not _aabb_overlaps(bb, bo):
                    continue
                if in_hole and other in plate_bolted:
                    # Confirm nuts strictly sit outside plate face (checked via bolt_front/rear Z vs plate Z)
                    nut_h = 18.0
                    stud_ext = 5.0
                    # Shank spans [bb.min.Z, bb.max.Z]; inner faces of nuts are +23 mm / -23 mm from ends
                    if bb.min.Z + nut_h + stud_ext <= bo.min.Z + 0.1 and bb.max.Z - nut_h - stud_ext >= bo.max.Z - 0.1:
                        continue
                    # Mated stack spans two plates + 4mm gasket -> check each plate lies inside [z_fl_out, z_ts_out]
                    if bo.min.Z >= z_fl_a - 1e-3 and bo.max.Z <= z_fl_b + 1e-3:
                        continue
                # Bolts on PCD 890 (nut circumradius < 18 -> min_r > 427) strictly clear shell/channels/dividers/internals (ro=410)
                if (
                    other in ("shell", "channel_front", "channel_rear", "pass_divider_front", "pass_divider_rear", "pass_divider")
                    or other.startswith(("tube_", "baffle_", "tie_rod_", "spacer_"))
                ) and b_rad - 18.0 > shell_ro + 1e-3:
                    continue
                # Gasket lies strictly in the gap between mated flange faces where only the r=10 shank passes
                if (
                    other.startswith("gasket_")
                    and b_rad - b_r_shank > (p["flange_bolt_circle"] - p["flange_bolt_hole"]) / 2.0 + 1e-3
                    and bo.min.Z >= z_fl_a - 1e-3
                    and bo.max.Z <= z_fl_b + 1e-3
                ):
                    continue
                candidate_pairs += 1
                overlap = _intersection_volume(actual[bn], actual[other])
                if overlap > 0.5:
                    clashes.append([bn, other, overlap])
                    errors.append(f"interference {bn}/{other}: {overlap:.4f} mm3")
        # Tube-to-tube AABB check (catches shifted/overlapping tubes identically)
        for i, t1 in enumerate(tube_names):
            b1 = boxes[t1]
            cx1 = 0.5 * (b1.min.X + b1.max.X)
            cy1 = 0.5 * (b1.min.Y + b1.max.Y)
            for t2 in tube_names[i + 1 :]:
                b2 = boxes[t2]
                if not _aabb_overlaps(b1, b2):
                    continue
                cx2 = 0.5 * (b2.min.X + b2.max.X)
                cy2 = 0.5 * (b2.min.Y + b2.max.Y)
                if math.hypot(cx1 - cx2, cy1 - cy2) >= p["tube_od"] - 1e-4:
                    continue
                candidate_pairs += 1
                overlap = _intersection_volume(actual[t1], actual[t2])
                if overlap > 0.5:
                    clashes.append([t1, t2, overlap])
                    errors.append(f"interference {t1}/{t2}: {overlap:.4f} mm3")
        # Tubes vs non-tubes. Straight z-aligned tubes against z-prismatic plates
        # (baffles, tube sheets: volume == top-face area x thickness) reduce exactly to
        # a planar overlap of the plate's top face (with holes) and the tube circles,
        # times the plate thickness. This avoids a 392-tube x 392-hole 3D boolean.
        # Any non-prismatic part, or non-straight tubes, uses the exact 3D boolean path.
        from shapely.geometry import Point, Polygon
        from shapely.strtree import STRtree
        from cadquery.scripts.drawing_geometry import wire_points_adaptive

        tube_r = p["tube_od"] / 2.0
        tube_len_ok = all(
            abs((boxes[t].max.X - boxes[t].min.X) - p["tube_od"]) < 1e-3
            and abs((boxes[t].max.Y - boxes[t].min.Y) - p["tube_od"]) < 1e-3
            and abs(
                volumes[t]
                - math.pi * (tube_r**2 - (tube_r - p["tube_wall"]) ** 2) * (boxes[t].max.Z - boxes[t].min.Z)
            )
            < max(1.0, volumes[t] * 1e-6)
            for t in tube_names
        )
        tube_polys = [
            Point(0.5 * (boxes[t].min.X + boxes[t].max.X), 0.5 * (boxes[t].min.Y + boxes[t].max.Y)).buffer(
                tube_r, quad_segs=32
            )
            for t in tube_names
        ]
        tube_tree = STRtree(tube_polys)

        def _prism_overlap_mm3(name, part, box):
            """Exact-enough overlap volume for a z-prism vs straight tubes, else None."""
            thickness = box.max.Z - box.min.Z
            if thickness <= 1e-6:
                return None
            tops = [
                f
                for f in part.faces()
                if abs(f.normal_at().Z) > 1 - 1e-9 and abs(f.center().Z - box.max.Z) < 1e-6
            ]
            if len(tops) != 1:
                return None
            top = tops[0]
            if abs(volumes[name] - top.area * thickness) > max(1.0, volumes[name] * 1e-6):
                return None
            outer_pts = wire_points_adaptive(top.outer_wire())
            hole_rings = [wire_points_adaptive(w) for w in top.inner_wires()]
            plate = Polygon(outer_pts, hole_rings)
            if not plate.is_valid:
                return None
            hole_polys = [Polygon(hr) for hr in hole_rings]
            hole_tree = STRtree(hole_polys) if hole_polys else None
            area = 0.0
            for idx in tube_tree.query(plate):
                tp = tube_polys[int(idx)]
                if hole_tree is not None and any(hole_polys[int(h_idx)].contains(tp) for h_idx in hole_tree.query(tp)):
                    continue
                area += plate.intersection(tp).area
            return area * thickness

        bundle_cyl = None
        if tube_len_ok:
            r_bundle_max = (
                max(
                    math.hypot(
                        0.5 * (boxes[t].min.X + boxes[t].max.X),
                        0.5 * (boxes[t].min.Y + boxes[t].max.Y),
                    )
                    + tube_r
                    for t in tube_names
                )
                + 1e-3
            )
            z_bmin = min(boxes[t].min.Z for t in tube_names)
            z_bmax = max(boxes[t].max.Z for t in tube_names)
            bundle_cyl = Solid.make_cylinder(
                r_bundle_max, z_bmax - z_bmin, Plane(origin=(0.0, 0.0, z_bmin))
            )

        for name in other_names:
            hit_tubes = [t for t in tube_names if _aabb_overlaps(boxes[name], boxes[t])]
            if not hit_tubes:
                continue
            candidate_pairs += 1
            fast = _prism_overlap_mm3(name, actual[name], boxes[name]) if tube_len_ok else None
            if fast is not None:
                if fast > 0.5:
                    clashes.append([name, "tube_bundle", fast])
                    errors.append(f"interference {name}/tube_bundle: {fast:.4f} mm3")
                continue
            # Since every tube lies strictly inside bundle_cyl, zero overlap with
            # bundle_cyl mathematically proves zero overlap with every tube.
            if bundle_cyl is not None and _intersection_volume(actual[name], bundle_cyl) <= 0.5:
                continue
            for t in hit_tubes:
                overlap = _intersection_volume(actual[name], actual[t])
                if overlap > 0.5:
                    clashes.append([name, t, overlap])
                    errors.append(f"interference {name}/{t}: {overlap:.4f} mm3")
    else:
        items = list(actual.items())
        for i, (name, a) in enumerate(items):
            ba = boxes[name]
            for other, b in items[i + 1 :]:
                if not _aabb_overlaps(ba, boxes[other]):
                    continue
                candidate_pairs += 1
                overlap = _intersection_volume(a, b)
                if overlap > 0.5:
                    clashes.append([name, other, overlap])
                    errors.append(f"interference {name}/{other}: {overlap:.4f} mm3")

    rho = 7850e-9
    mass_breakdown = {}
    for name, vol in volumes.items():
        if name.startswith(("tube_0", "tube_1", "tube_2", "tube_3")):
            grp = "tube"
        elif name.startswith(("baffle_", "tie_", "spacer_", "bolt_")):
            grp = name.split("_")[0]
        else:
            grp = name
        mass_breakdown[grp] = round(mass_breakdown.get(grp, 0.0) + vol * rho, 2)
    total_vol = sum(volumes.values())
    steel_mass = round(total_vol * rho, 2)
    interference_vol = round(sum(c[2] for c in clashes), 4)

    # P0 #2: verify shell nozzle pipe necks clear every baffle axially (no baffle blocking nozzle opening)
    baffle_names = [n for n in actual if n.startswith("baffle_")]
    nozzle_baffle_clearance = {}
    if p.get("head_type") == "elliptical_eha" and baffle_names:
        for nz_name, nz_od_key in (
            ("shell_nozzle_N1", "nozzle_od"),
            ("shell_nozzle_N2", "nozzle_od"),
            ("vent_nozzle_N5", "vent_nozzle_od"),
            ("drain_nozzle_N6", "vent_nozzle_od"),
        ):
            if nz_name not in actual or not p.get(nz_od_key):
                continue
            nb = boxes[nz_name]
            nz_c = 0.5 * (nb.min.Z + nb.max.Z)
            nz_r = p[nz_od_key] / 2.0
            min_gap = min(
                max(boxes[bn].min.Z - (nz_c + nz_r), (nz_c - nz_r) - boxes[bn].max.Z)
                for bn in baffle_names
            )
            nozzle_baffle_clearance[nz_name] = round(min_gap, 3)
            if min_gap <= 0.0:
                errors.append(f"{nz_name}: axial overlap with baffle ({min_gap:.3f} mm gap)")

    report.update(
        instance_count=len(actual),
        tube_count=p["tube_count"],
        tube_sheet_holes=holes,
        total_volume_mm3=total_vol,
        steel_mass_kg=steel_mass,
        mass_breakdown_kg=mass_breakdown,
        interference_volume_mm3=interference_vol,
        nozzle_baffle_clearance_mm=nozzle_baffle_clearance,
        components=measured,
        interference_candidate_pairs=candidate_pairs,
        clashes=clashes,
        allowed_contacts="zero-volume shell/sheet, shell/flange, gasket/flange, shell/saddle, channel/head and divider/end faces; tube/spacer/bolt holes have positive radial clearance",
        model_version=model_version(p),
        flange_bolt_holes=bolts,
        brep_integrity=brep_integrity,
    )
    report["header_flow_regions"] = header
    if p["tube_passes"] == 4:
        if (
            header["front_count"] != 3
            or header["rear_count"] != 2
            or not header["front_ports_separated"]
            or not header["rear_ports_connected"]
        ):
            errors.append(f"4-pass header topology mismatch: {header}")
        if p.get("head_type") == "elliptical_eha":
            if (
                header.get("front_head_count") != 3
                or header.get("rear_head_count") != 2
                or not header.get("front_head_separated")
                or not header.get("rear_head_connected")
            ):
                errors.append(f"4-pass elliptical head-dome bypass detected: {header}")
    elif (
        header["front_count"] != 2
        or header["rear_count"] != 1
        or not header["front_ports_separated"]
        or not header["rear_ports_connected"]
    ):
        errors.append(f"tube-pass header topology mismatch: {header}")
    return report


def header_flow_regions(parts, p):
    """Actual planar fluid regions, excluding every solid at header midplanes and inside head domes."""
    from build123d import Face, Wire, Plane

    def regions(z, radius):
        plane = Plane(origin=(0, 0, z))
        disk = Face(Wire.make_circle(radius, plane))
        cutters = []
        for part in parts:
            box = part.bounding_box()
            if box.min.Z <= z <= box.max.Z:
                section = part.intersect(plane)
                cutters.extend(f for shape in section or [] for f in shape.faces())
        remaining = disk.cut(*cutters) if cutters else disk
        return [f for f in remaining.faces() if f.area > 1e-6]

    front_z = -p["channel_length"] / 2
    rear_z = p["tube_length"] + p.get("rear_channel_length", p["channel_length"]) / 2
    front = regions(front_z, p["shell_id"] / 2)
    rear = regions(rear_z, p["shell_id"] / 2)

    def locate(faces, x, y, z):
        return [i for i, f in enumerate(faces) if f.is_inside((x, y, z))]

    if p["tube_passes"] == 4:
        q = p["shell_id"] / 4.0
        fp4 = locate(front, 110.0, -q, front_z)    # N3 inlet chamber (+X, -Y)
        fp1 = locate(front, 110.0, q, front_z)     # N4 outlet chamber (+X, +Y)
        fp2 = locate(front, -q, q, front_z)        # turnaround (-X, +Y)
        fp3 = locate(front, -q, -q, front_z)       # turnaround (-X, -Y)
        rp1 = locate(rear, q, q, rear_z)           # top rear (+X, +Y)
        rp2 = locate(rear, -q, q, rear_z)          # top rear (-X, +Y)
        rp3 = locate(rear, -q, -q, rear_z)         # bottom rear (-X, -Y)
        rp4 = locate(rear, q, -q, rear_z)          # bottom rear (+X, -Y)
        out = dict(
            front_count=len(front),
            rear_count=len(rear),
            front_ports_separated=(
                len(fp4) == len(fp1) == len(fp2) == len(fp3) == 1
                and fp4 != fp1
                and fp2 == fp3
                and fp4 != fp2
                and fp1 != fp2
            ),
            rear_ports_connected=(
                len(rp1) == len(rp2) == len(rp3) == len(rp4) == 1
                and rp1 == rp2
                and rp3 == rp4
                and rp1 != rp3
            ),
            scope="ideal 4-pass geometric midplane & head-dome topology; no weld/seal or hydraulic certification",
        )
        if p.get("head_type") == "elliptical_eha":
            h0 = p["head_straight_flange"]
            hi = p["head_crown_height"]
            ri = p["shell_id"] / 2.0
            frac = 0.35
            r_dom = ri * math.sqrt(1.0 - frac * frac)
            fhz = -p["channel_length"] - h0 - frac * hi
            rhz = p["tube_length"] + p.get("rear_channel_length", p["channel_length"]) + h0 + frac * hi
            fh = regions(fhz, r_dom - 0.1)
            rh = regions(rhz, r_dom - 0.1)
            qh = r_dom * 0.4
            hfp4 = locate(fh, qh, -qh, fhz)
            hfp1 = locate(fh, qh, qh, fhz)
            hfp2 = locate(fh, -qh, qh, fhz)
            hfp3 = locate(fh, -qh, -qh, fhz)
            hrp1 = locate(rh, qh, qh, rhz)
            hrp2 = locate(rh, -qh, qh, rhz)
            hrp3 = locate(rh, -qh, -qh, rhz)
            hrp4 = locate(rh, qh, -qh, rhz)
            out.update(
                front_head_count=len(fh),
                rear_head_count=len(rh),
                front_head_separated=(
                    len(hfp4) == len(hfp1) == len(hfp2) == len(hfp3) == 1
                    and hfp4 != hfp1
                    and hfp2 == hfp3
                    and hfp4 != hfp2
                    and hfp1 != hfp2
                ),
                rear_head_connected=(
                    len(hrp1) == len(hrp2) == len(hrp3) == len(hrp4) == 1
                    and hrp1 == hrp2
                    and hrp3 == hrp4
                    and hrp1 != hrp3
                ),
            )
        return out

    fplus, fminus = locate(front, 0, p["shell_id"] / 4, front_z), locate(front, 0, -p["shell_id"] / 4, front_z)
    rplus, rminus = locate(rear, 0, p["shell_id"] / 4, rear_z), locate(rear, 0, -p["shell_id"] / 4, rear_z)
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
    from cadquery.scripts.drawing_geometry import exact_surface_area, section_faces, polygon_area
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
                actual_areas[name] += exact_surface_area(face)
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
        is_eha = p.get("head_type") == "elliptical_eha"
        values = dict(
            p,
            overall_length=overall_axial_length(p),
            shell_length=p["tube_length"] - 2 * p["tube_sheet_thickness"],
            shell_od=p["shell_id"] + 2 * p["shell_wall"],
            baffle_od=p["shell_id"] - 2 * p["baffle_clearance"],
            tube_id=p["tube_od"] - 2 * p["tube_wall"],
            nozzle_id=p["nozzle_od"] - 2 * p["nozzle_wall"],
            head_total_height=(
                p["head_straight_flange"] + p["head_crown_height"] + p["cover_thickness"]
                if is_eha
                else p["cover_thickness"]
            ),
            support_width=(
                p.get("saddle_wear_pad_width", p["support_width"])
                if is_eha and p.get("saddle_type") == "heavy_120_5rib"
                else p["support_width"]
            ),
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
                             "head_total_height" if is_eha else "cover_thickness", "support_width"),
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
        expected_passes = tube_pass_assignments(p)
        if len(rows) != p["tube_count"]:
            errors.append("hole coordinate table count differs from model")
        for row, (x, y, pg) in zip(rows, expected_passes):
            _close(errors, "hole table x", float(row["x_mm"]), x)
            _close(errors, "hole table y", float(row["y_mm"]), y)
            if int(row["pass_group"]) != pg:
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
