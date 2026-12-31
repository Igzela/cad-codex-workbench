"""OCCT orthographic edges and actual planar sections for dimensioned DXF.

Coordinates are millimetres. This module never substitutes a drawn rectangle
for a model view; each edge and section boundary comes from a B-rep.
"""

import io
import math

import ezdxf


def edge_document(edges):
    from build123d import ExportDXF, GeomType

    stream = io.BytesIO()
    exporter = ExportDXF()
    analytic = [
        e
        for e in edges
        if e.geom_type in (GeomType.LINE, GeomType.CIRCLE, GeomType.ELLIPSE)
    ]
    exporter.add_shape(analytic)
    exporter.write(stream)
    doc = ezdxf.read(io.StringIO(stream.getvalue().decode("utf-8")))
    # HLR sometimes represents circular outlines as B-splines. DXF/PDF
    # spline-to-Bezier conversion has a scale-dependent approximation. Sample
    # these curves against the original OCCT edge at 0.005 mm chord deviation.
    for edge in edges:
        if edge.geom_type in (GeomType.LINE, GeomType.CIRCLE, GeomType.ELLIPSE):
            continue
        points = []

        def segment(t0, t1, a, b, depth=0):
            probes = [edge.position_at(t0 + (t1 - t0) * f) for f in (0.25, 0.5, 0.75)]
            delta = b - a

            def distance(p):
                if delta.length < 1e-12:
                    return (p - a).length
                alpha = max(0, min(1, (p - a).dot(delta) / delta.dot(delta)))
                return (p - a - delta * alpha).length

            if max(distance(p) for p in probes) > 0.005:
                if depth > 20:
                    raise ValueError(
                        "projected curve cannot meet 0.005 mm chord tolerance"
                    )
                middle = probes[1]
                tm = (t0 + t1) / 2
                segment(t0, tm, a, middle, depth + 1)
                segment(tm, t1, middle, b, depth + 1)
            else:
                points.append((b.X, b.Y))

        first = edge.position_at(0)
        points.append((first.X, first.Y))
        for i in range(16):
            segment(
                i / 16,
                (i + 1) / 16,
                edge.position_at(i / 16),
                edge.position_at((i + 1) / 16),
            )
        doc.modelspace().add_lwpolyline(points)
    return doc


def project(shape, direction, up=(0, 0, 1)):
    from build123d import Vector

    bounds = shape.bounding_box()
    center = (bounds.min + bounds.max) * 0.5
    eye = center + Vector(direction).normalized() * max(1000, bounds.diagonal * 2)
    return shape.project_to_viewport(eye, viewport_up=up, look_at=center)


def section_faces(parts, plane, window=None):
    """Return (component name, planar XY face) in the section coordinate frame."""
    from build123d import Face, Plane, GeomType

    faces = []
    for part in parts:
        # Skip disjoint bounding boxes before asking the kernel for intersections.
        bounds = part.bounding_box()
        normal = list(plane.z_dir)
        aligned = next(
            (i for i, v in enumerate(normal) if abs(abs(v) - 1) < 1e-10), None
        )
        if aligned is not None:
            position = list(plane.origin)[aligned]
            if (
                position < list(bounds.min)[aligned] - 1e-6
                or position > list(bounds.max)[aligned] + 1e-6
            ):
                continue
        intersection = part.intersect(plane)
        if intersection is None:
            continue
        for item in intersection:
            for face in item.faces():
                if face.geom_type != GeomType.PLANE:
                    continue
                local = face.moved(plane.location.inverse())
                if window:
                    x0, x1, y0, y1 = window
                    clip = Face.make_rect(
                        x1 - x0,
                        y1 - y0,
                        Plane(origin=((x0 + x1) / 2, (y0 + y1) / 2, 0)),
                    )
                    clipped = local.intersect(clip)
                    local_faces = [f for s in clipped or [] for f in s.faces()]
                else:
                    local_faces = [local]
                faces.extend((part.label, f) for f in local_faces if f.area > 1e-7)
    return faces


def wire_points(wire, chord=0.04):
    """Ordered closed polygon, with curved-edge sag below the drawing band."""
    from build123d import GeomType

    points = []
    for edge in wire.order_edges():
        if edge.geom_type == GeomType.LINE:
            count = 1
        elif edge.geom_type in (GeomType.CIRCLE, GeomType.ELLIPSE):
            radius = (
                edge.radius
                if edge.geom_type == GeomType.CIRCLE
                else max(edge.bounding_box().size) / 2
            )
            angle = 2 * math.acos(max(-1, min(1, 1 - chord / max(radius, chord))))
            count = max(
                8, min(2000, math.ceil(edge.length / max(radius * angle, chord)))
            )
        else:
            count = max(16, min(2000, math.ceil(edge.length / 2)))
        samples = [edge.position_at(i / count) for i in range(count + 1)]
        if (
            points
            and (samples[-1] - points[-1]).length < (samples[0] - points[-1]).length
        ):
            samples.reverse()
        if points and (samples[0] - points[-1]).length > 0.001:
            raise ValueError("section boundary has disconnected edges")
        points.extend(samples if not points else samples[1:])
    if not points or (points[-1] - points[0]).length > 0.001:
        raise ValueError("section boundary is not closed")
    return [(p.X, p.Y) for p in points[:-1]]


def polygon_area(points):
    return (
        abs(
            sum(
                x1 * y2 - x2 * y1
                for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1])
            )
        )
        / 2
    )


def deduplicate_axial_tubes(parts, view_dir):
    """Keep one representative tube per projected row/column for fast identical longitudinal HLR."""
    dx, dy, dz = (float(v) for v in view_dir)
    if abs(dz) > 0.5:
        return list(parts)
    by_x = abs(dx) > 0.99
    by_y = abs(dy) > 0.99
    if not (by_x or by_y):
        return list(parts)
    kept = []
    seen_coords = set()
    for part in parts:
        label = getattr(part, "label", "") or ""
        if label.startswith("tube_") and label.removeprefix("tube_").isdigit():
            bb = part.bounding_box()
            key = round((bb.min.Y + bb.max.Y) * 0.5, 3) if by_x else round((bb.min.X + bb.max.X) * 0.5, 3)
            if key in seen_coords:
                continue
            seen_coords.add(key)
        kept.append(part)
    return kept


def _edge_signature(edge, decimals=2):
    p0 = edge.position_at(0.0)
    pm = edge.position_at(0.5)
    p1 = edge.position_at(1.0)
    a = (round(p0.X, decimals), round(p0.Y, decimals))
    b = (round(p1.X, decimals), round(p1.Y, decimals))
    m = (round(pm.X, decimals), round(pm.Y, decimals))
    return (min(a, b), max(a, b), m, round(edge.length, decimals))


def section_rear_hlr(parts, plane, window=None, *, cut_edges=None, dedup_tubes=True):
    """Project visible/obscured geometry behind ``plane`` into the section local XY frame.

    Implements clean-room rear-half-space HLR per docs/3D_ENGINE_INTEGRATION_PLAN.md §2.1:
    retains solids behind ``plane`` (z_local <= 0), runs OCCT HLR looking along +z_local,
    and suppresses edges already covered by ``cut_edges``.
    """
    from build123d import Box, Compound, Face, GeomType, Pos, extrude

    def _plate_outer_envelope(part):
        """Exact undrilled outer envelope for Z-extruded plates viewed strictly edge-on."""
        faces_z = [
            f
            for f in part.faces()
            if f.geom_type == GeomType.PLANE and abs(abs(f.normal_at().Z) - 1.0) < 1e-4
        ]
        if not faces_z:
            return part
        top_face = max(faces_z, key=lambda f: f.center().Z)
        outer_f = Face(top_face.outer_wire())
        pbb = part.bounding_box()
        thick = pbb.max.Z - pbb.min.Z
        if thick <= 1e-4:
            return part
        # Extrude downward from top_face Z to bottom Z in world coords.
        env = extrude(outer_f, amount=thick, dir=(0.0, 0.0, -1.0))
        env.label = getattr(part, "label", "")
        return env

    edge_on_z = abs(float(plane.z_dir.Z)) < 1e-3
    inv_loc = plane.location.inverse()
    local_parts = []
    max_extent = 100.0
    for part in parts:
        lbl = getattr(part, "label", "") or ""
        src_part = part
        if edge_on_z and lbl.startswith(("baffle_", "tube_sheet_")) and len(list(part.faces())) > 20:
            src_part = _plate_outer_envelope(part)
        lp = src_part.moved(inv_loc)
        lp.label = lbl
        bb = lp.bounding_box()
        if bb.min.Z > 1e-5:
            continue
        max_extent = max(
            max_extent,
            abs(bb.min.X), abs(bb.max.X),
            abs(bb.min.Y), abs(bb.max.Y),
            abs(bb.min.Z), abs(bb.max.Z),
        )
        local_parts.append((lp, bb))

    if not local_parts:
        return [], []

    if dedup_tubes:
        kept = []
        seen_tube_y = set()
        for lp, bb in local_parts:
            lbl = getattr(lp, "label", "") or ""
            if lbl.startswith("tube_") and lbl.removeprefix("tube_").isdigit():
                ky = round((bb.min.Y + bb.max.Y) * 0.5, 3)
                if ky in seen_tube_y:
                    continue
                seen_tube_y.add(ky)
            kept.append((lp, bb))
        local_parts = kept

    big = max_extent * 4.0
    rear_box = Pos(0.0, 0.0, -big * 0.5) * Box(big, big, big)
    retained = []
    for lp, bb in local_parts:
        if bb.max.Z <= 1e-5:
            retained.append(lp)
        else:
            clipped = lp.intersect(rear_box)
            if clipped is None:
                continue
            solids = list(clipped.solids())
            if solids:
                retained.extend(solids)

    if window is not None:
        x0, x1, y0, y1 = window
        w_box = Pos(0.5 * (x0 + x1), 0.5 * (y0 + y1), -big * 0.5) * Box(
            max(1.0, x1 - x0), max(1.0, y1 - y0), big
        )
        win_retained = []
        for sol in retained:
            clipped = sol.intersect(w_box)
            if clipped is not None:
                win_retained.extend(clipped.solids())
        retained = win_retained

    if not retained:
        return [], []

    from build123d import Location

    comp = Compound(children=retained)
    c_bb = comp.bounding_box()
    cx = 0.5 * (c_bb.min.X + c_bb.max.X)
    cy = 0.5 * (c_bb.min.Y + c_bb.max.Y)
    restore = Location((cx, cy, 0.0))
    visible_raw, obscured_raw = project(comp, (0.0, 0.0, 1.0), up=(0.0, 1.0, 0.0))
    visible = [e.moved(restore) for e in visible_raw]
    obscured = [e.moved(restore) for e in obscured_raw]

    cut_sigs = set()
    if cut_edges:
        for ce in cut_edges:
            if ce.length > 1e-6:
                cut_sigs.add(_edge_signature(ce, decimals=2))

    def _filter(edges):
        out = []
        seen = set()
        for e in edges:
            if e.length <= 1e-4:
                continue
            sig = _edge_signature(e, decimals=2)
            if sig in cut_sigs or sig in seen:
                continue
            seen.add(sig)
            out.append(e)
        return out

    return _filter(visible), _filter(obscured)


def wire_points_adaptive(wire, expected_area=None, rel_tol=1e-3):
    """Adaptive chord refinement with Shapely validity and OCCT area guard (§2.2)."""
    from shapely.geometry import Polygon

    last_pts = None
    for chord in (0.04, 0.008, 0.0016):
        pts = wire_points(wire, chord=chord)
        last_pts = pts
        poly = Polygon(pts)
        if not poly.is_valid:
            continue
        if expected_area is None:
            return pts
        if expected_area <= 1e-6 or abs(poly.area - expected_area) / expected_area <= rel_tol:
            return pts
    return last_pts


def exact_volume(shape, eps: float = 1e-7) -> float:
    """Compute B-Rep solid volume with adaptive Gauss quadrature."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, props, eps)
    return float(props.Mass())


def exact_surface_area(face, eps: float = 1e-6) -> float:
    """Compute B-Rep face area with adaptive Gauss quadrature."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face.wrapped, props, eps)
    return float(props.Mass())


def verify_step_brep_integrity(step_path, density_kg_m3=7850.0, *, shape=None):
    """Audit STEP topology validity, shell closure, stray entities, volume, and steel mass (§2.4)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from build123d import import_step

    if shape is None:
        shape = import_step(step_path)
    topo = shape.wrapped
    analyzer = BRepCheck_Analyzer(topo, True)
    is_valid = bool(analyzer.IsValid())

    solid_exp = TopExp_Explorer(topo, TopAbs_SOLID)
    solids_count = 0
    while solid_exp.More():
        solids_count += 1
        solid_exp.Next()

    shell_exp = TopExp_Explorer(topo, TopAbs_SHELL)
    shells_count = 0
    open_shells = 0
    while shell_exp.More():
        shells_count += 1
        sh = TopoDS.Shell(shell_exp.Current())
        if not BRep_Tool.IsClosed_s(sh):
            open_shells += 1
        shell_exp.Next()

    def _count_unowned(kind, avoid):
        exp = TopExp_Explorer(topo, kind, avoid)
        n = 0
        while exp.More():
            n += 1
            exp.Next()
        return n

    stray_faces = _count_unowned(TopAbs_FACE, TopAbs_SOLID)
    stray_edges = _count_unowned(TopAbs_EDGE, TopAbs_FACE)
    stray_vertices = _count_unowned(TopAbs_VERTEX, TopAbs_EDGE)

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(topo, props, 1e-7)
    vol_mm3 = float(props.Mass())
    finite_positive = math.isfinite(vol_mm3) and vol_mm3 > 0.0

    return {
        "step_path": str(step_path),
        "all_valid": is_valid,
        "solids_count": solids_count,
        "shells_count": shells_count,
        "open_shells_count": open_shells,
        "closed_shells": open_shells == 0 and shells_count > 0,
        "stray_faces": stray_faces,
        "stray_edges": stray_edges,
        "stray_vertices": stray_vertices,
        "volume_mm3": round(vol_mm3, 2),
        "volume_m3": round(vol_mm3 * 1e-9, 6),
        "steel_mass_kg": round(vol_mm3 * 1e-9 * density_kg_m3, 2),
        "volume_finite_positive": finite_positive,
        "passed": is_valid and open_shells == 0 and finite_positive and stray_faces == 0,
    }

