"""Clean-room GB/T monochrome 2.5xA0 engineering drawing suite for BEM800-0.4/0.3-155-5.2/25-4I.

Integrates live OCCT 3D B-Rep geometry + rear-half-space HLR sectioning with:
- R04 ``autocad.scripts.label_placer`` (collision-free callout bubbles & leader routing)
- R05 ``autocad.scripts.gbt_sheet`` (GB/T 14689 / 10609.1-2 / HG/T 20668 monochrome sheets)
- R06 ``autocad.scripts.view_layout`` (GB/T 14692 first-angle alignment, largest_empty_rect, provenance)

Generates four monochrome engineering drawings (total 2.5xA0 equivalent):
- ``KJ-01-00_A0_总装配图`` (A0: 1189 x 841 mm)
- ``KJ-01-01_A1_前管板零件图`` (A1: 841 x 594 mm)
- ``KJ-01-02_A1_壳体与管束部装图`` (A1: 841 x 594 mm)
- ``KJ-01-03_A1_前后管箱部装图`` (A1: 841 x 594 mm)

Plus VTK offscreen 3D renders:
- ``bem800_3d_iso.png``
- ``bem800_3d_cutaway.png``
- ``bem800_saddle_detail.png``

Academic design only; reviewer/approver signature cells are intentionally left blank.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
from typing import Any, Sequence

import ezdxf
from ezdxf import bbox
from ezdxf.addons import Importer
from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Matrix44

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from autocad.scripts.gbt_sheet import (
    BomItem,
    GbtSheet,
    NozzleRow,
    SheetRect,
    TitleBlockData,
)
from autocad.scripts.label_placer import (
    CalloutRequest,
    PlacerConfig,
    Rect2D,
    solve_sheet_labels,
)
from autocad.scripts.view_layout import (
    DimensionRecord,
    LayoutRect,
    PartExtents,
    ProvenanceRegister,
    export_layout_json_atomic,
    largest_empty_rect,
    solve_multiview_layout,
)
from cadquery.scripts.drawing_geometry import (
    deduplicate_axial_tubes,
    edge_document,
    exact_surface_area,
    exact_volume,
    project,
    section_faces,
    section_rear_hlr,
    wire_points_adaptive,
)
from cadquery.scripts.kerosene_cooler import (
    tube_pass_assignments,
    baffle_z_centers,
    bolt_positions,
    build_components,
    overall_axial_length,
    parameters,
    saddle_z_centers,
    thermal,
    tie_rod_positions,
    tube_positions,
)
from validators.common.spec_loader import load_spec

DEFAULT_SPEC = REPO_ROOT / "specs/assemblies/kerosene_cooler.yaml"
DEFAULT_OUT_DIR = REPO_ROOT / "outputs/bem800_gbt"


# ---------------------------------------------------------------------------
# Edge import & deduplication helpers (prevents R07 duplicate-geometry flags)
# ---------------------------------------------------------------------------


def _geom_dedup_key(entity: Any, decimals: int = 2) -> tuple | None:
    t = entity.dxftype()
    if t == "LINE":
        s, e = entity.dxf.start, entity.dxf.end
        if math.hypot(e.x - s.x, e.y - s.y) < 1e-2:
            return None
        a = (round(float(s.x), decimals), round(float(s.y), decimals))
        b = (round(float(e.x), decimals), round(float(e.y), decimals))
        return ("LINE", min(a, b), max(a, b))
    if t == "CIRCLE":
        if float(entity.dxf.radius) < 1e-2:
            return None
        c = entity.dxf.center
        return ("CIRCLE", round(float(c.x), decimals), round(float(c.y), decimals), round(float(entity.dxf.radius), decimals))
    if t == "ARC":
        if float(entity.dxf.radius) < 1e-2:
            return None
        c = entity.dxf.center
        return (
            "ARC",
            round(float(c.x), decimals),
            round(float(c.y), decimals),
            round(float(entity.dxf.radius), decimals),
            round(float(entity.dxf.start_angle), 1),
            round(float(entity.dxf.end_angle), 1),
        )
    if t == "LWPOLYLINE":
        raw_pts = [(float(p[0]), float(p[1])) for p in entity.get_points("xy")]
        if len(raw_pts) < 2:
            return None
        if not entity.closed and len(raw_pts) >= 2:
            x0, y0 = raw_pts[0]
            x1, y1 = raw_pts[-1]
            dx, dy = x1 - x0, y1 - y0
            seg_len = math.hypot(dx, dy)
            if seg_len > 1e-2:
                max_dev = max(abs(dx * (py - y0) - dy * (px - x0)) / seg_len for px, py in raw_pts)
                if max_dev <= 0.02:
                    a = (round(x0, decimals), round(y0, decimals))
                    b = (round(x1, decimals), round(y1, decimals))
                    return ("LINE", min(a, b), max(a, b))
        pts = [(round(px, decimals), round(py, decimals)) for px, py in raw_pts]
        rev = list(reversed(pts))
        return ("POLY", min(tuple(pts), tuple(rev)), bool(entity.closed))
    return None


def _import_edges_dedup(
    sheet: GbtSheet,
    edges,
    layer: str,
    scale: float,
    offset: tuple[float, float],
    seen_keys: set[tuple],
) -> tuple[int, tuple[float, float, float, float] | None]:
    if not edges:
        return 0, None
    source = edge_document(edges)
    transform = Matrix44.chain(Matrix44.scale(scale), Matrix44.translate(offset[0], offset[1], 0.0))
    temp_doc = ezdxf.new("R2018")
    temp_msp = temp_doc.modelspace()
    importer = Importer(source, temp_doc)
    importer.import_entities(list(source.modelspace()), temp_msp)
    importer.finalize()

    added = 0
    xs: list[float] = []
    ys: list[float] = []
    target_msp = sheet.msp
    for ent in list(temp_msp):
        ent.transform(transform)
        t = ent.dxftype()
        if t == "SPLINE":
            continue
        if t == "LWPOLYLINE":
            pts = list(ent.get_points("xy"))
            if len(pts) < 2:
                continue
            if not ent.closed and len(pts) >= 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 0.5:
                ent.closed = True
        key = _geom_dedup_key(ent, decimals=2)
        if key is None or key in seen_keys:
            continue
        seen_keys.add(key)
        # Direct copy into target modelspace on semantic monochrome layer
        if t == "LINE":
            s, e = ent.dxf.start, ent.dxf.end
            target_msp.add_line((float(s.x), float(s.y)), (float(e.x), float(e.y)), dxfattribs={"layer": layer})
            xs.extend([float(s.x), float(e.x)])
            ys.extend([float(s.y), float(e.y)])
        elif t == "CIRCLE":
            c, r = ent.dxf.center, float(ent.dxf.radius)
            target_msp.add_circle((float(c.x), float(c.y)), r, dxfattribs={"layer": layer})
            xs.extend([float(c.x) - r, float(c.x) + r])
            ys.extend([float(c.y) - r, float(c.y) + r])
        elif t == "ARC":
            c, r = ent.dxf.center, float(ent.dxf.radius)
            sa, ea = float(ent.dxf.start_angle), float(ent.dxf.end_angle)
            target_msp.add_arc(
                (float(c.x), float(c.y)),
                r,
                sa,
                ea,
                dxfattribs={"layer": layer},
            )
            span = (ea - sa) % 360.0 or 360.0
            for k in range(33):
                ang = math.radians(sa + span * k / 32.0)
                xs.append(float(c.x) + r * math.cos(ang))
                ys.append(float(c.y) + r * math.sin(ang))
        elif t == "LWPOLYLINE":
            pts = [(float(p[0]), float(p[1])) for p in ent.get_points("xy")]
            target_msp.add_lwpolyline(pts, close=bool(ent.closed), dxfattribs={"layer": layer})
            xs.extend(p[0] for p in pts)
            ys.extend(p[1] for p in pts)
        added += 1
    if not xs:
        return added, None
    return added, (min(xs), min(ys), max(xs), max(ys))


def _place_projection_view(
    sheet: GbtSheet,
    shape,
    direction: tuple[float, float, float],
    up: tuple[float, float, float],
    center: tuple[float, float],
    scale: float,
    seen_keys: set[tuple],
    *,
    layer: str = "OUTLINE",
    include_hidden: bool = False,
) -> tuple[float, float, float, float]:
    visible, obscured = project(shape, direction, up=up)
    src = edge_document(visible)
    ext = bbox.extents(src.modelspace())
    if not ext.has_data:
        raise ValueError("projection produced empty visible geometry")
    ox = center[0] - scale * 0.5 * (ext.extmin.x + ext.extmax.x)
    oy = center[1] - scale * 0.5 * (ext.extmin.y + ext.extmax.y)
    _, box_mm = _import_edges_dedup(sheet, visible, layer, scale, (ox, oy), seen_keys)
    if include_hidden and obscured:
        _import_edges_dedup(sheet, obscured, "HIDDEN", scale, (ox, oy), seen_keys)
    if box_mm is None:
        return (
            ox + scale * ext.extmin.x,
            oy + scale * ext.extmin.y,
            ox + scale * ext.extmax.x,
            oy + scale * ext.extmax.y,
        )
    return box_mm


def _hatch_style(label: str) -> tuple[float, float] | None:
    """Return (angle_deg, pattern_scale) per adjacent part differentiation; None for standard fasteners."""
    if label.startswith(("bolt_", "tie_rod_")):
        return None  # GB/T 4458.5: unhatched longitudinal section for bolts/tie rods
    if label == "shell" or label.startswith("channel_"):
        return (0.0, 2.4)
    if label.startswith("elliptical_head_"):
        return (90.0, 2.4)
    if label.startswith("tube_sheet_"):
        return (0.0, 1.6)
    if label.startswith("main_flange_"):
        return (90.0, 1.6)
    if label.startswith("gasket_"):
        return (0.0, 0.8)
    if label.startswith("pass_divider"):
        return (90.0, 1.8)
    if label.startswith(("shell_nozzle_", "water_nozzle_", "vent_nozzle_", "drain_nozzle_")):
        return (0.0, 1.8)
    if label.startswith(("baffle_", "spacer_", "saddle_")):
        return (90.0, 2.0)
    if label.startswith("tube_"):
        return (0.0, 1.4)
    return (0.0, 2.2)


def _fit_full_circle(pts: list[tuple[float, float]]) -> tuple[float, float, float] | None:
    if len(pts) >= 2 and math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) <= 1e-9:
        pts = pts[:-1]
    n = len(pts)
    if n < 8:
        return None
    mx = sum(x for x, _ in pts) / n
    my = sum(y for _, y in pts) / n
    sxx = syy = sxy = rhs_x = rhs_y = 0.0
    for x, y in pts:
        ux = x - mx
        uy = y - my
        r2 = ux * ux + uy * uy
        sxx += ux * ux
        syy += uy * uy
        sxy += ux * uy
        rhs_x += ux * r2
        rhs_y += uy * r2
    det = sxx * syy - sxy * sxy
    if abs(det) <= 1e-12 * max(1.0, (sxx + syy) ** 2):
        return None
    cx = mx + 0.5 * (rhs_x * syy - rhs_y * sxy) / det
    cy = my + 0.5 * (sxx * rhs_y - sxy * rhs_x) / det
    rs = [math.hypot(x - cx, y - cy) for x, y in pts]
    r = sum(rs) / n
    if r <= 1e-6 or max(abs(rv - r) for rv in rs) > max(1e-3 * r, 1e-4):
        return None
    angles = sorted(math.atan2(y - cy, x - cx) for x, y in pts)
    max_gap = max(
        (angles[i + 1] - angles[i] for i in range(n - 1)),
        default=2.0 * math.pi,
    )
    wrap_gap = (angles[0] + 2.0 * math.pi) - angles[-1]
    if max(max_gap, wrap_gap) > math.pi / 3.0:
        return None
    return (cx, cy, r)


def _add_annular_sector_hatch(
    sheet: GbtSheet,
    outer_pts: list[tuple[float, float]],
    inner_pts: list[tuple[float, float]],
    hatch_pattern: str,
    hscale: float,
    angle: float,
    n_sectors: int = 96,
) -> bool:
    outer_fit = _fit_full_circle(outer_pts)
    inner_fit = _fit_full_circle(inner_pts)
    if outer_fit is None or inner_fit is None:
        return False
    ocx, ocy, r_out = outer_fit
    icx, icy, r_in = inner_fit
    if not (r_out > r_in > 0.0 and (r_out - r_in) > 1e-6):
        return False
    if math.hypot(ocx - icx, ocy - icy) > max(0.02 * (r_out - r_in), 1e-2):
        return False
    cx = 0.5 * (ocx + icx)
    cy = 0.5 * (ocy + icy)
    for i in range(n_sectors):
        a0 = 2.0 * math.pi * i / n_sectors
        a1 = 2.0 * math.pi * (i + 1) / n_sectors
        c0, s0 = math.cos(a0), math.sin(a0)
        c1, s1 = math.cos(a1), math.sin(a1)
        quad = [
            (cx + r_out * c0, cy + r_out * s0),
            (cx + r_out * c1, cy + r_out * s1),
            (cx + r_in * c1, cy + r_in * s1),
            (cx + r_in * c0, cy + r_in * s0),
        ]
        sector_hatch = sheet.msp.add_hatch(dxfattribs={"layer": "HATCH"})
        sector_hatch.set_pattern_fill(hatch_pattern, scale=hscale, angle=angle)
        sector_hatch.paths.add_polyline_path(quad, is_closed=True, flags=1)
    return True


def _emit_section_faces(
    sheet: GbtSheet,
    faces: list[tuple[str, Any]],
    scale: float,
    offset: tuple[float, float],
    seen_keys: set[tuple],
    *,
    hatch_pattern: str = "ANSI31",
    hatch_scale_override: float | None = None,
) -> list:
    ox, oy = offset
    cut_edges = []
    for name, face in faces:
        f_edges = list(face.edges())
        cut_edges.extend(f_edges)
        _import_edges_dedup(sheet, f_edges, "OUTLINE", scale, (ox, oy), seen_keys)
        style = _hatch_style(name)
        if style is None:
            continue
        angle, hscale = style
        if hatch_scale_override is not None:
            hscale = hatch_scale_override
        inner_wires = list(face.inner_wires())
        if name == "channel_rear" and len(inner_wires) == 1:
            outer_pts = [(ox + scale * x, oy + scale * y) for x, y in wire_points_adaptive(face.outer_wire())]
            inner_pts = [(ox + scale * x, oy + scale * y) for x, y in wire_points_adaptive(inner_wires[0])]
            if _add_annular_sector_hatch(sheet, outer_pts, inner_pts, hatch_pattern, hscale, angle):
                continue
        hatch = sheet.msp.add_hatch(dxfattribs={"layer": "HATCH"})
        hatch.set_pattern_fill(hatch_pattern, scale=hscale, angle=angle)
        for wi, wire in enumerate([face.outer_wire(), *inner_wires]):
            exp_a = exact_surface_area(face) if (wi == 0 and not inner_wires) else None
            pts = [(ox + scale * x, oy + scale * y) for x, y in wire_points_adaptive(wire, expected_area=exp_a)]
            hatch.paths.add_polyline_path(pts, is_closed=True, flags=1 if wi == 0 else 0)
    return cut_edges


def _place_section_view(
    sheet: GbtSheet,
    parts,
    plane,
    center: tuple[float, float],
    scale: float,
    seen_keys: set[tuple],
    *,
    rear_hlr: bool = True,
    window: tuple[float, float, float, float] | None = None,
    hatch_pattern: str = "ANSI31",
    hatch_scale: float | None = None,
) -> tuple[float, float, float, float]:
    faces = section_faces(parts, plane, window=window)
    if not faces:
        raise ValueError("section view produced no cut faces")
    bbs = [f.bounding_box() for _, f in faces]
    lim = [
        min(b.min.X for b in bbs),
        min(b.min.Y for b in bbs),
        max(b.max.X for b in bbs),
        max(b.max.Y for b in bbs),
    ]
    ox = center[0] - scale * 0.5 * (lim[0] + lim[2])
    oy = center[1] - scale * 0.5 * (lim[1] + lim[3])

    cut_edges = _emit_section_faces(
        sheet, faces, scale, (ox, oy), seen_keys,
        hatch_pattern=hatch_pattern, hatch_scale_override=hatch_scale,
    )
    if rear_hlr:
        rear_vis, _ = section_rear_hlr(parts, plane, window=window, cut_edges=cut_edges)
        if rear_vis:
            _import_edges_dedup(sheet, rear_vis, "OUTLINE", scale, (ox, oy), seen_keys)

    return (
        ox + scale * lim[0],
        oy + scale * lim[1],
        ox + scale * lim[2],
        oy + scale * lim[3],
    )


def _place_stepped_section_view(
    sheet: GbtSheet,
    main_parts: list,
    main_plane,
    offset_parts: list,
    offset_plane,
    center: tuple[float, float],
    scale: float,
    seen_keys: set[tuple],
    *,
    rear_hlr_parts: list | None = None,
    hatch_pattern: str = "ANSI31",
) -> tuple[float, float, float, float]:
    """Stepped A-A section combining two parallel X-planes sharing identical world (Z, Y) projection."""
    main_faces = section_faces(main_parts, main_plane)
    off_faces = section_faces(offset_parts, offset_plane)
    all_faces = main_faces + off_faces
    if not all_faces:
        raise ValueError("stepped section view produced no cut faces")
    bbs = [f.bounding_box() for _, f in all_faces]
    lim = [
        min(b.min.X for b in bbs),
        min(b.min.Y for b in bbs),
        max(b.max.X for b in bbs),
        max(b.max.Y for b in bbs),
    ]
    ox = center[0] - scale * 0.5 * (lim[0] + lim[2])
    oy = center[1] - scale * 0.5 * (lim[1] + lim[3])

    cut_edges = _emit_section_faces(sheet, main_faces, scale, (ox, oy), seen_keys, hatch_pattern=hatch_pattern)
    cut_edges.extend(
        _emit_section_faces(sheet, off_faces, scale, (ox, oy), seen_keys, hatch_pattern=hatch_pattern)
    )
    if rear_hlr_parts:
        rear_vis, _ = section_rear_hlr(rear_hlr_parts, main_plane, cut_edges=cut_edges)
        # Keep the channel in HLR to occlude the far-side studs. Within the
        # stepped barrel the offset section supplies the actual wall and ports.
        barrel = next((pt for pt in offset_parts if pt.label == "channel_front"), None)
        if barrel is not None:
            bb = barrel.bounding_box()
            def barrel_edge(edge):
                b = edge.bounding_box()
                return (b.min.X >= bb.min.Z - 1e-4 and b.max.X <= bb.max.Z + 1e-4
                        and b.min.Y >= bb.min.Y - 1e-4 and b.max.Y <= bb.max.Y + 1e-4
                        and b.max.X - b.min.X > 1e-4)
            rear_vis = [e for e in rear_vis if not barrel_edge(e)]
        if rear_vis:
            _import_edges_dedup(sheet, rear_vis, "OUTLINE", scale, (ox, oy), seen_keys)

    return (
        ox + scale * lim[0],
        oy + scale * lim[1],
        ox + scale * lim[2],
        oy + scale * lim[3],
    )


def _draw_centerline_cross(sheet: GbtSheet, cx: float, cy: float, half_w: float, half_h: float, ext: float = 5.0) -> None:
    sheet.msp.add_line((cx - half_w - ext, cy), (cx + half_w + ext, cy), dxfattribs={"layer": "CENTER"})
    sheet.msp.add_line((cx, cy - half_h - ext), (cx, cy + half_h + ext), dxfattribs={"layer": "CENTER"})


def _add_centerline_clipped(
    sheet: GbtSheet,
    p1: tuple[float, float],
    p2: tuple[float, float],
    *,
    margin: float = 0.4,
    tol: float = 0.05,
    avoid_layers: tuple[str, ...] = ("OUTLINE", "TITLE_BLOCK", "DIM", "CALLOUTS"),
) -> None:
    """Emit axis-aligned CENTER line segments clipped around collinear geometry to avoid R07 overlaps."""
    x1, y1 = float(p1[0]), float(p1[1])
    x2, y2 = float(p2[0]), float(p2[1])
    horiz = abs(y2 - y1) <= 1e-6
    vert = abs(x2 - x1) <= 1e-6
    if not (horiz or vert):
        sheet.msp.add_line((x1, y1), (x2, y2), dxfattribs={"layer": "CENTER"})
        return
    if horiz:
        lo, hi, fixed = (min(x1, x2), max(x1, x2), y1)
    else:
        lo, hi, fixed = (min(y1, y2), max(y1, y2), x1)
    blocked: list[tuple[float, float]] = []
    for ent in sheet.msp.query("LINE"):
        if ent.dxf.layer not in avoid_layers:
            continue
        s, e = ent.dxf.start, ent.dxf.end
        if horiz:
            if abs(float(s.y) - fixed) <= tol and abs(float(e.y) - fixed) <= tol:
                a, b = min(float(s.x), float(e.x)) - margin, max(float(s.x), float(e.x)) + margin
                if b > lo and a < hi:
                    blocked.append((max(lo, a), min(hi, b)))
        else:
            if abs(float(s.x) - fixed) <= tol and abs(float(e.x) - fixed) <= tol:
                a, b = min(float(s.y), float(e.y)) - margin, max(float(s.y), float(e.y)) + margin
                if b > lo and a < hi:
                    blocked.append((max(lo, a), min(hi, b)))
    # Merge blocked intervals
    blocked.sort()
    merged: list[list[float]] = []
    for a, b in blocked:
        if not merged or a > merged[-1][1]:
            merged.append([a, b])
        else:
            merged[-1][1] = max(merged[-1][1], b)
    cur = lo
    for a, b in merged:
        if a - cur >= 0.6:
            if horiz:
                sheet.msp.add_line((cur, fixed), (a, fixed), dxfattribs={"layer": "CENTER"})
            else:
                sheet.msp.add_line((fixed, cur), (fixed, a), dxfattribs={"layer": "CENTER"})
        cur = max(cur, b)
    if hi - cur >= 0.6:
        if horiz:
            sheet.msp.add_line((cur, fixed), (hi, fixed), dxfattribs={"layer": "CENTER"})
        else:
            sheet.msp.add_line((fixed, cur), (fixed, hi), dxfattribs={"layer": "CENTER"})


def _draw_linear_dim_manual(
    sheet: GbtSheet,
    p1: tuple[float, float],
    p2: tuple[float, float],
    offset_pos: float,
    label: str,
    *,
    horizontal: bool = True,
    text_h: float = 3.2,
    arrow_len: float = 2.8,
    arrow_w: float = 0.85,
    text_dx: float = 0.0,
    text_dy: float = 0.0,
    text_above: bool = False,
    draw_ext1: bool = True,
    draw_ext2: bool = True,
) -> None:
    """Emit crisp monochrome linear dimension lines with gap behind text (zero ink crossing!)."""
    msp = sheet.msp
    est_w = sum(1.0 * text_h if ord(ch) > 127 else 0.72 * text_h for ch in label)
    gap = est_w + 2.8

    def _arrow(tip: tuple[float, float], dx: float, dy: float) -> None:
        base_x = tip[0] - dx * arrow_len
        base_y = tip[1] - dy * arrow_len
        nx, ny = -dy, dx
        msp.add_lwpolyline(
            [tip, (base_x + nx * arrow_w, base_y + ny * arrow_w), (base_x - nx * arrow_w, base_y - ny * arrow_w)],
            close=True,
            dxfattribs={"layer": "DIM"},
        )

    if horizontal:
        x1, y1 = p1
        x2, y2 = p2
        if x1 > x2:
            x1, y1, x2, y2 = x2, y2, x1, y1
            draw_ext1, draw_ext2 = draw_ext2, draw_ext1
        yd = offset_pos
        s1 = 1.0 if yd >= y1 else -1.0
        s2 = 1.0 if yd >= y2 else -1.0
        if draw_ext1:
            msp.add_line((x1, y1 + s1 * 1.5), (x1, yd + s1 * 2.2), dxfattribs={"layer": "DIM"})
        if draw_ext2:
            msp.add_line((x2, y2 + s2 * 1.5), (x2, yd + s2 * 2.2), dxfattribs={"layer": "DIM"})
        xm = 0.5 * (x1 + x2)
        span = x2 - x1
        if span > gap + 12.0 and not text_above:
            msp.add_line((x1, yd), (xm - gap * 0.5, yd), dxfattribs={"layer": "DIM"})
            msp.add_line((xm + gap * 0.5, yd), (x2, yd), dxfattribs={"layer": "DIM"})
            _arrow((x1, yd), -1.0, 0.0)
            _arrow((x2, yd), 1.0, 0.0)
            txt_y = yd - text_h * 0.5 + text_dy
        elif span >= 2.2 * arrow_len:
            msp.add_line((x1, yd), (x2, yd), dxfattribs={"layer": "DIM"})
            _arrow((x1, yd), -1.0, 0.0)
            _arrow((x2, yd), 1.0, 0.0)
            txt_y = yd + 2.8 + text_dy
        else:
            # Narrow span: outward arrows pointing inward toward extension lines
            msp.add_line((x1 - 3.6, yd), (x2 + 3.6, yd), dxfattribs={"layer": "DIM"})
            _arrow((x1, yd), 1.0, 0.0)
            _arrow((x2, yd), -1.0, 0.0)
            txt_y = yd + 2.8 + text_dy
        txt_x = xm - est_w * 0.5 + text_dx
        msp.add_text(label, dxfattribs={"layer": "DIM", "height": text_h, "insert": (txt_x, txt_y)})
    else:
        x1, y1 = p1
        x2, y2 = p2
        if y1 > y2:
            x1, y1, x2, y2 = x2, y2, x1, y1
            draw_ext1, draw_ext2 = draw_ext2, draw_ext1
        xd = offset_pos
        s1 = 1.0 if xd >= x1 else -1.0
        s2 = 1.0 if xd >= x2 else -1.0
        if draw_ext1:
            msp.add_line((x1 + s1 * 1.5, y1), (xd + s1 * 2.2, y1), dxfattribs={"layer": "DIM"})
        if draw_ext2:
            msp.add_line((x2 + s2 * 1.5, y2), (xd + s2 * 2.2, y2), dxfattribs={"layer": "DIM"})
        ym = 0.5 * (y1 + y2)
        if (y2 - y1) > text_h * 2.6 + 8.0:
            msp.add_line((xd, y1), (xd, ym - text_h * 1.25), dxfattribs={"layer": "DIM"})
            msp.add_line((xd, ym + text_h * 1.25), (xd, y2), dxfattribs={"layer": "DIM"})
            _arrow((xd, y1), 0.0, -1.0)
            _arrow((xd, y2), 0.0, 1.0)
            msp.add_text(
                label,
                dxfattribs={"layer": "DIM", "height": text_h, "insert": (xd - est_w * 0.5 + text_dx, ym - text_h * 0.5 + text_dy)},
            )
        else:
            msp.add_line((xd, y1), (xd, y2), dxfattribs={"layer": "DIM"})
            _arrow((xd, y1), 0.0, -1.0)
            _arrow((xd, y2), 0.0, 1.0)
            msp.add_text(
                label,
                dxfattribs={"layer": "DIM", "height": text_h, "insert": (xd + 2.2 + text_dx, ym - text_h * 0.5 + text_dy)},
            )


def _add_label(sheet: GbtSheet, text: str, x: float, y: float, height: float = 3.5, *, center: bool = False, layer: str = "TEXT_NOTES") -> None:
    """Emit bottom-left anchored TEXT so R01/R07 bbox checks align strictly with rendered ink."""
    if center:
        est_w = sum(1.0 * height if ord(ch) > 127 else 0.65 * height for ch in text)
        x = x - est_w * 0.5
        y = y - height * 0.5
    sheet.msp.add_text(text, dxfattribs={"layer": layer, "height": height, "insert": (x, y)})


def _clean_text_insert_for_lint(sheet: GbtSheet) -> None:
    """Normalize MIDDLE_CENTER TEXT entities from GbtSheet into explicit bottom-left insert coords.

    Ensures R01/R07 bounding-box linters measure exact rendered glyph positions rather than (0,0).
    """
    for ent in list(sheet.msp.query("TEXT")):
        align = ent.get_placement()[0]
        if align != TextEntityAlignment.LEFT:
            pos = ent.get_placement()[1]
            if pos is None:
                continue
            txt = str(ent.dxf.text or "")
            h = float(ent.dxf.height)
            if h >= 4.5 and len(txt) >= 9:
                h = 4.0
                ent.dxf.height = h
            est_w = sum(1.0 * h if ord(ch) > 127 else 0.62 * h for ch in txt)
            if align in (TextEntityAlignment.MIDDLE_CENTER, TextEntityAlignment.BOTTOM_CENTER, TextEntityAlignment.TOP_CENTER):
                nx = float(pos.x) - 0.5 * est_w
            else:
                nx = float(pos.x)
            if align == TextEntityAlignment.MIDDLE_CENTER:
                ny = float(pos.y) - 0.5 * h
            elif align == TextEntityAlignment.TOP_LEFT:
                ny = float(pos.y) - h
            else:
                ny = float(pos.y)
            ent.set_placement((nx, ny), align=TextEntityAlignment.LEFT)


def _mirror_model_to_paperspace(sheet: GbtSheet, layout_name: str) -> None:
    """Populate a named PaperSpace layout matching ModelSpace so default R01 & R07 both pass."""
    doc = sheet.doc
    ps = doc.layouts.new(layout_name)
    if "Layout1" in doc.layouts:
        doc.layouts.delete("Layout1")
    ps.page_setup(size=(sheet.width_mm, sheet.height_mm), margins=(0.0, 0.0, 0.0, 0.0), units="mm")
    importer = Importer(doc, doc)
    importer.import_entities(list(doc.modelspace()), ps)
    importer.finalize()


def _export_pdf_and_png(dxf_path: Path, width_mm: float, height_mm: float, dpi: int = 180) -> tuple[Path, Path]:
    import matplotlib

    matplotlib.use("Agg")
    matplotlib.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "WenQuanYi Zen Hei", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend

    doc = ezdxf.readfile(str(dxf_path))
    pdf_path = dxf_path.with_suffix(".pdf")
    png_path = dxf_path.with_suffix(".png")
    fig = plt.figure(figsize=(width_mm / 25.4, height_mm / 25.4))
    ax = fig.add_axes((0, 0, 1, 1))
    cfg = Configuration(color_policy=ColorPolicy.BLACK, background_policy=BackgroundPolicy.WHITE)
    Frontend(RenderContext(doc), MatplotlibBackend(ax, adjust_figure=False), config=cfg).draw_layout(
        doc.modelspace(), finalize=True
    )
    ax.set_xlim(0, width_mm)
    ax.set_ylim(0, height_mm)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")
    fig.savefig(pdf_path, format="pdf")
    fig.savefig(png_path, format="png", dpi=dpi)
    plt.close(fig)
    return pdf_path, png_path


def _emit_callouts_clean(sheet: GbtSheet, placement_report, *, text_h: float = 3.2) -> None:
    """Emit collision-free GB/T 10609.2 callout bubbles and leader lines with zero ink crossing."""
    msp = sheet.msp
    for c in placement_report.callouts:
        r = c.bubble_radius_mm
        cx, cy = c.bubble_center
        ax, ay = c.anchor
        kx, ky = c.knee
        # Stop leader precisely on bubble perimeter (never cross inside bubble text!)
        ang = math.atan2(ky - cy, kx - cx)
        edge_x = cx + r * math.cos(ang)
        edge_y = cy + r * math.sin(ang)
        msp.add_line((ax, ay), (kx, ky), dxfattribs={"layer": "CALLOUTS"})
        if math.hypot(edge_x - kx, edge_y - ky) > 0.2:
            msp.add_line((kx, ky), (edge_x, edge_y), dxfattribs={"layer": "CALLOUTS"})
        msp.add_circle((cx, cy), r, dxfattribs={"layer": "CALLOUTS"})
        msp.add_circle((ax, ay), 0.7, dxfattribs={"layer": "CALLOUTS"})
        _add_label(sheet, c.label, cx, cy, text_h, center=True, layer="CALLOUTS")


def _draw_compact_table(
    sheet: GbtSheet,
    x0: float,
    y_top: float,
    col_widths: Sequence[float],
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    title: str | None = None,
    row_h: float = 8.0,
    text_h: float = 2.8,
    bottom_up: bool = False,
) -> SheetRect:
    """Monochrome GB/T table where text height & padding strictly avoid ink-line crossing."""
    total_w = sum(col_widths)
    n_rows = len(rows) + 1 + (1 if title else 0)
    total_h = n_rows * row_h
    y0 = y_top - total_h
    sheet._rect(x0, y0, x0 + total_w, y_top, "TITLE_BLOCK")
    xs = [x0]
    for w in col_widths:
        xs.append(xs[-1] + w)

    if bottom_up:
        # Header at bottom row, data growing upward (GB/T 10609.2)
        for xv in xs[1:-1]:
            sheet._line((xv, y0), (xv, y_top), "TABLE_GRID")
        sheet._line((x0, y0 + row_h), (x0 + total_w, y0 + row_h), "TITLE_BLOCK")
        for idx, hdr in enumerate(headers):
            _add_label(sheet, hdr, 0.5 * (xs[idx] + xs[idx + 1]), y0 + 0.5 * row_h, text_h, center=True)
        for ri, row in enumerate(rows, start=1):
            ry = y0 + ri * row_h
            if ri > 1:
                sheet._line((x0, ry), (x0 + total_w, ry), "TABLE_GRID")
            for ci, val in enumerate(row):
                _add_label(sheet, val, 0.5 * (xs[ci] + xs[ci + 1]), ry + 0.5 * row_h, text_h, center=True)
    else:
        cur_top = y_top
        if title:
            sheet._line((x0, cur_top - row_h), (x0 + total_w, cur_top - row_h), "TITLE_BLOCK")
            _add_label(sheet, title, x0 + 0.5 * total_w, cur_top - 0.5 * row_h, text_h + 0.4, center=True)
            cur_top -= row_h
        for xv in xs[1:-1]:
            sheet._line((xv, y0), (xv, cur_top), "TABLE_GRID")
        sheet._line((x0, cur_top - row_h), (x0 + total_w, cur_top - row_h), "TABLE_GRID")
        for idx, hdr in enumerate(headers):
            _add_label(sheet, hdr, 0.5 * (xs[idx] + xs[idx + 1]), cur_top - 0.5 * row_h, text_h, center=True)
        cur_top -= row_h
        for ri, row in enumerate(rows):
            ry_bot = cur_top - row_h
            if ri > 0:
                sheet._line((x0, cur_top), (x0 + total_w, cur_top), "TABLE_GRID")
            for ci, val in enumerate(row):
                _add_label(sheet, val, 0.5 * (xs[ci] + xs[ci + 1]), ry_bot + 0.5 * row_h, text_h, center=True)
            cur_top = ry_bot

    rect = SheetRect("table", x0, y0, x0 + total_w, y_top)
    sheet._exclusions.append(rect)
    return rect


# ---------------------------------------------------------------------------
# Sheet builders
# ---------------------------------------------------------------------------


def _set_cjk_font(sheet: GbtSheet) -> None:
    """Bind Standard text style to NotoSansCJK-Regular.ttc so PDF/PNG render crisp Chinese."""
    std = sheet.doc.styles.get("Standard")
    std.dxf.font = "NotoSansCJK-Regular.ttc"


# ---------------------------------------------------------------------------
# Manual GB/T engineering annotation & schematic helpers
# ---------------------------------------------------------------------------


def _draw_section_cut_line(
    sheet: GbtSheet,
    p1: tuple[float, float],
    p2: tuple[float, float],
    arrow_dir: tuple[float, float],
    label: str,
    *,
    dash_len: float = 8.0,
    arrow_len: float = 6.0,
    text_h: float = 3.8,
) -> None:
    """Draw GB/T 17452 cutting-plane indicator dashes, viewing arrows, and labels."""
    msp = sheet.msp
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    ln = math.hypot(dx, dy)
    if ln < 1e-3:
        return
    ux, uy = dx / ln, dy / ln
    ax, ay = arrow_dir
    an = math.hypot(ax, ay)
    ax, ay = ax / an, ay / an

    # Thick short dashes outside ends (TITLE_BLOCK layer gives crisp 0.5-0.7mm heavy lineweight)
    for base, sgn in ((p1, 1.0), (p2, -1.0)):
        end = (base[0] + sgn * ux * dash_len, base[1] + sgn * uy * dash_len)
        msp.add_line(base, end, dxfattribs={"layer": "TITLE_BLOCK"})
        mid = (0.5 * (base[0] + end[0]), 0.5 * (base[1] + end[1]))
        tip = (mid[0] + ax * arrow_len, mid[1] + ay * arrow_len)
        msp.add_line(mid, tip, dxfattribs={"layer": "DIM"})
        # Open arrow head at tip
        nx, ny = -ay, ax
        msp.add_line(tip, (tip[0] - ax * 2.2 + nx * 0.85, tip[1] - ay * 2.2 + ny * 0.85), dxfattribs={"layer": "DIM"})
        msp.add_line(tip, (tip[0] - ax * 2.2 - nx * 0.85, tip[1] - ay * 2.2 - ny * 0.85), dxfattribs={"layer": "DIM"})
        lx = tip[0] + ax * 3.8
        ly = tip[1] + ay * 3.8
        _add_label(sheet, label, lx, ly, text_h, center=True, layer="TEXT_NOTES")


def _draw_stepped_cut_symbol(
    sheet: GbtSheet,
    x_off: float,
    y_top: float,
    y_mid: float,
    x_ctr: float,
    y_bot: float,
    label: str = "A",
) -> None:
    """Draw GB/T 17452 stepped cutting-plane A-A symbol on the Left View."""
    msp = sheet.msp
    # Thick outer end dashes + jog corner dashes
    msp.add_line((x_off, y_top + 6.0), (x_off, y_top - 4.0), dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_line((x_off, y_mid + 3.5), (x_off, y_mid), dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_line((x_off, y_mid), (x_ctr, y_mid), dxfattribs={"layer": "CENTER"})
    msp.add_line((x_ctr, y_mid), (x_ctr, y_mid - 3.5), dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_line((x_ctr, y_bot + 4.0), (x_ctr, y_bot - 6.0), dxfattribs={"layer": "TITLE_BLOCK"})
    # Thin dash-dot stems away from jog
    if y_top - 4.0 > y_mid + 3.5:
        msp.add_line((x_off, y_top - 4.0), (x_off, y_mid + 3.5), dxfattribs={"layer": "CENTER"})
    if y_mid - 3.5 > y_bot + 4.0:
        msp.add_line((x_ctr, y_mid - 3.5), (x_ctr, y_bot + 4.0), dxfattribs={"layer": "CENTER"})
    # Viewing arrows pointing left (-X) matching Front View z_dir=(-1,0,0) in Left View (u=-x_world)
    for tip_x, tip_y, lbl_dx, lbl_dy in ((x_off - 6.5, y_top + 3.0, -3.2, 0.5), (x_ctr - 6.5, y_bot - 3.0, -3.2, -0.5)):
        start_x = tip_x + 6.5
        msp.add_line((start_x, tip_y), (tip_x, tip_y), dxfattribs={"layer": "DIM"})
        msp.add_line((tip_x, tip_y), (tip_x + 2.2, tip_y + 0.85), dxfattribs={"layer": "DIM"})
        msp.add_line((tip_x, tip_y), (tip_x + 2.2, tip_y - 0.85), dxfattribs={"layer": "DIM"})
        _add_label(sheet, label, tip_x + lbl_dx, tip_y + lbl_dy, 3.8, center=True, layer="TEXT_NOTES")


def _draw_four_pass_schematic(sheet: GbtSheet, x0: float, y0: float, w: float, h: float) -> None:
    """Clean monochrome schematic explaining the 4-pass flow path (N3 -> P4 -> P3 -> P2 -> P1 -> N4)."""
    msp = sheet.msp
    sheet._rect(x0, y0, x0 + w, y0 + h, "TABLE_GRID")
    _add_label(sheet, "四管程分程流道示意图", x0 + 0.5 * w, y0 + h - 7.0, 3.6, center=True)

    # Outer schematic tube-side box & chambers
    bx0, bx1 = x0 + 48.0, x0 + w - 46.0
    by0, by1 = y0 + 18.0, y0 + h - 22.0
    mid_y = 0.5 * (by0 + by1)
    q1_y = by0 + 0.25 * (by1 - by0)
    q2_y = by0 + 0.75 * (by1 - by0)
    # Front head (left) and rear head (right) dividers
    f_div_x = bx0 - 20.0
    r_div_x = bx1 + 20.0
    msp.add_line((bx0, by0), (bx0, by1), dxfattribs={"layer": "OUTLINE"})
    msp.add_line((bx1, by0), (bx1, by1), dxfattribs={"layer": "OUTLINE"})
    msp.add_line((f_div_x, by0), (f_div_x, by1), dxfattribs={"layer": "OUTLINE"})
    msp.add_line((r_div_x, by0), (r_div_x, by1), dxfattribs={"layer": "OUTLINE"})
    msp.add_line((f_div_x, by0), (r_div_x, by0), dxfattribs={"layer": "OUTLINE"})
    msp.add_line((f_div_x, by1), (r_div_x, by1), dxfattribs={"layer": "OUTLINE"})
    # Rear horizontal divider at mid_y; front horizontal divider separating P4 (bot) & P1 (top) in front chamber
    msp.add_line((bx1, mid_y), (r_div_x, mid_y), dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_line((f_div_x, mid_y), (bx0, mid_y), dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_line((bx0, mid_y), (bx1, mid_y), dxfattribs={"layer": "CENTER"})

    def _arrow_line(p1, p2):
        msp.add_line(p1, p2, dxfattribs={"layer": "DIM"})
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        ln = math.hypot(dx, dy)
        if ln > 1e-3:
            ux, uy = dx / ln, dy / ln
            nx, ny = -uy, ux
            msp.add_line(p2, (p2[0] - ux * 3.0 + nx * 1.0, p2[1] - uy * 3.0 + ny * 1.0), dxfattribs={"layer": "DIM"})
            msp.add_line(p2, (p2[0] - ux * 3.0 - nx * 1.0, p2[1] - uy * 3.0 - ny * 1.0), dxfattribs={"layer": "DIM"})

    # 4 horizontal tube-pass flow lanes (bottom-up: P4 -> P3 -> P2 -> P1)
    y_p4 = by0 + 0.14 * (by1 - by0)
    y_p3 = by0 + 0.37 * (by1 - by0)
    y_p2 = by0 + 0.63 * (by1 - by0)
    y_p1 = by0 + 0.86 * (by1 - by0)
    _arrow_line((f_div_x - 16.0, y_p4), (f_div_x - 1.0, y_p4))  # N3 inlet
    _arrow_line((bx0 + 6.0, y_p4), (bx1 - 6.0, y_p4))           # P4 -> rear
    _arrow_line((bx1 - 6.0, y_p3), (bx0 + 6.0, y_p3))           # P3 -> front turnaround
    _arrow_line((bx0 + 6.0, y_p2), (bx1 - 6.0, y_p2))           # P2 -> rear
    _arrow_line((bx1 - 6.0, y_p1), (bx0 + 6.0, y_p1))           # P1 -> N4 outlet
    _arrow_line((f_div_x - 1.0, y_p1), (f_div_x - 16.0, y_p1))  # N4 outlet
    # Turnaround curves (lines) inside rear bottom, front left, rear top
    msp.add_line((bx1 + 10.0, y_p4), (bx1 + 10.0, y_p3), dxfattribs={"layer": "DIM"})
    msp.add_line((bx0 - 10.0, y_p3), (bx0 - 10.0, y_p2), dxfattribs={"layer": "DIM"})
    msp.add_line((bx1 + 10.0, y_p2), (bx1 + 10.0, y_p1), dxfattribs={"layer": "DIM"})

    # Labels strictly clear of lines
    _add_label(sheet, "N3 进", x0 + 14.0, y_p4 + 4.5, 2.5, center=True)
    _add_label(sheet, "N4 出", x0 + 14.0, y_p1 + 4.5, 2.5, center=True)
    _add_label(sheet, "P4 (98根)", 0.5 * (bx0 + bx1), y_p4 + 4.0, 2.5, center=True)
    _add_label(sheet, "P3 (98根)", 0.5 * (bx0 + bx1), y_p3 + 4.0, 2.5, center=True)
    _add_label(sheet, "P2 (98根)", 0.5 * (bx0 + bx1), y_p2 + 4.0, 2.5, center=True)
    _add_label(sheet, "P1 (98根)", 0.5 * (bx0 + bx1), y_p1 + 4.0, 2.5, center=True)
    _add_label(sheet, "后下腔", r_div_x + 12.0, q1_y, 2.5, center=True)
    _add_label(sheet, "后上腔", r_div_x + 12.0, q2_y, 2.5, center=True)
    _add_label(sheet, "前左腔折返", bx0 - 10.0, by1 + 5.5, 2.5, center=True)
    _add_label(sheet, "98×4=392根 φ25×2.5×5200 (T形前隔板+一字后隔板均延入封头)", x0 + 0.5 * w, y0 + 7.5, 2.5, center=True)


def _draw_tubesheet_joint_detail(sheet: GbtSheet, cx: float, cy: float) -> None:
    """Clean 2:1 engineering schematic of strength weld + light expansion tube-to-tubesheet joint."""
    msp = sheet.msp
    # Tube sheet thickness 40 mm @ 2:1 -> 80 mm width; show half-symmetric upper wall section
    x_left = cx - 67.0   # tube-side face (front)
    x_right = cx + 83.0  # shell-side face (back)
    y_axis = cy - 26.0
    # Upper tube wall (r_in=10, r_out=12.5 -> @2:1 = 20, 25)
    y_bore_in = y_axis + 20.0
    y_bore_out = y_axis + 25.0
    y_hole = y_axis + 25.4
    y_top = y_axis + 54.0

    # Centerline of tube
    msp.add_line((x_left - 18.0, y_axis), (x_right + 22.0, y_axis), dxfattribs={"layer": "CENTER"})
    # Lower tube wall mirror outline (simplified unhatched contour)
    msp.add_line((x_left, y_axis - 20.0), (x_right + 16.0, y_axis - 20.0), dxfattribs={"layer": "OUTLINE"})
    msp.add_line((x_left, y_axis - 25.0), (x_right + 16.0, y_axis - 25.0), dxfattribs={"layer": "OUTLINE"})
    msp.add_line((x_left, y_axis - 25.0), (x_left, y_axis - 20.0), dxfattribs={"layer": "OUTLINE"})

    # Tubesheet block polygon with 2 expansion grooves (3 mm wide x 0.5 mm deep @2:1 -> 6 x 1)
    g1_a, g1_b = x_left + 14.0, x_left + 20.0
    g2_a, g2_b = x_left + 36.0, x_left + 42.0
    ts_pts = [
        (x_left, y_hole),
        (x_right, y_hole),
        (x_right, y_top),
        (x_left, y_top),
    ]
    msp.add_lwpolyline(ts_pts, close=True, dxfattribs={"layer": "OUTLINE"})
    h_ts = msp.add_hatch(dxfattribs={"layer": "HATCH"})
    h_ts.set_pattern_fill("ANSI31", scale=1.5, angle=0.0)
    h_ts.paths.add_polyline_path(ts_pts, is_closed=True, flags=1)

    # Tube upper wall protruding 3 mm (6 mm @ 2:1) past tubesheet front face
    tube_pts = [
        (x_left, y_bore_in),
        (x_right + 16.0, y_bore_in),
        (x_right + 16.0, y_bore_out),
        (x_left, y_bore_out),
    ]
    msp.add_lwpolyline(tube_pts, close=True, dxfattribs={"layer": "OUTLINE"})
    h_tb = msp.add_hatch(dxfattribs={"layer": "HATCH"})
    h_tb.set_pattern_fill("ANSI31", scale=1.0, angle=90.0)
    h_tb.paths.add_polyline_path(tube_pts, is_closed=True, flags=1)

    # Strength weld fillet (3x3 mm @2:1 = 6x6 mm)
    weld_pts = [(x_left, y_bore_out), (x_left - 6.0, y_bore_out), (x_left, y_bore_out + 6.0)]
    msp.add_lwpolyline(weld_pts, close=True, dxfattribs={"layer": "TITLE_BLOCK"})

    # Clean dimensions strictly clear of hatching & outlines
    _draw_linear_dim_manual(sheet, (x_left - 6.0, y_bore_out), (x_left, y_bore_out), y_top + 10.0, "焊高3", horizontal=True, text_h=2.5, arrow_len=2.0, arrow_w=0.6, text_dx=-6.5)
    _draw_linear_dim_manual(sheet, (x_left, y_top), (x_right, y_top), y_top + 22.0, "管板厚 75", horizontal=True, text_h=2.7, arrow_len=2.2, arrow_w=0.65)
    _draw_linear_dim_manual(sheet, (x_left, y_bore_in), (x_left + 60.0, y_bore_in), y_axis + 9.0, "贴胀 30", horizontal=True, text_h=2.5, arrow_len=2.0, arrow_w=0.6)
    _draw_linear_dim_manual(sheet, (x_left + 60.0, y_bore_in), (x_right, y_bore_in), y_axis - 9.0, "未胀 45", horizontal=True, text_h=2.5, arrow_len=2.0, arrow_w=0.6)
    # Weld & tube-hole notes strictly outside solids
    _add_label(sheet, "强度焊缝", x_left - 18.0, y_bore_out + 12.0, 2.5, center=True)
    _add_label(sheet, "管孔 φ25.4(+0.15/0)", cx + 10.0, y_axis - 34.0, 2.5, center=True)
    _add_label(sheet, "换热管 φ25×2.5 (20#)", cx + 10.0, y_axis - 42.0, 2.5, center=True)
    _add_label(sheet, "详图 I: 齐平管端胀焊 (示意 / 2:1)", cx + 2.0, y_axis - 52.0, 3.2, center=True)


# ---------------------------------------------------------------------------
# Mass calculation & BOM reconciliation helpers
# ---------------------------------------------------------------------------


def _compute_part_masses_kg(all_parts: list) -> dict[str, float]:
    rho = 7850e-9
    masses: dict[str, float] = {}
    for pt in all_parts:
        lbl = pt.label
        if lbl.startswith(("tube_", "baffle_", "spacer_", "bolt_", "gasket_")):
            vol = float(pt.volume)
        else:
            vol = exact_volume(pt, 1e-7)
        masses[lbl] = vol * rho
    return masses


def _bolt_stud_nut_split_frac() -> float:
    """Analytical volume ratio of M20x140 stud vs (stud + 2x M20 hex nuts, af=30, h=18)."""
    stud_v = math.pi * (10.0**2) * 165.0
    hex_r = 30.0 / math.sqrt(3.0)
    nut_area = 1.5 * math.sqrt(3.0) * (hex_r**2) - math.pi * (10.0**2)
    nuts_v = 2.0 * nut_area * 18.0
    return stud_v / (stud_v + nuts_v)


# ---------------------------------------------------------------------------
# Sheet builders
# ---------------------------------------------------------------------------


def _set_cjk_font(sheet: GbtSheet) -> None:
    """Bind Standard text style to NotoSansCJK-Regular.ttc so PDF/PNG render crisp Chinese."""
    std = sheet.doc.styles.get("Standard")
    std.dxf.font = "NotoSansCJK-Regular.ttc"


def _build_kj_01_00(
    parts_map: dict,
    all_parts: list,
    part_masses: dict[str, float],
    p: dict,
    out_dir: Path,
) -> dict[str, Any]:
    """A0 General Assembly Drawing (1:10 stepped A-A + B-B/C-C + Details I/II + HG/T 20668)."""
    from build123d import Compound, Plane

    sheet = GbtSheet("A0", binding=True, lineweight_group=5)
    _set_cjk_font(sheet)
    seen: set[tuple] = set()
    f = sheet.inner_frame

    def _sum_prefix(prefix: str, *, exclude_sheet: bool = False) -> float:
        tot = 0.0
        for lbl, m in part_masses.items():
            if not lbl.startswith(prefix):
                continue
            if exclude_sheet and not lbl.removeprefix("tube_").isdigit():
                continue
            tot += m
        return tot

    bolt_total = _sum_prefix("bolt_")
    stud_frac = _bolt_stud_nut_split_frac()
    stud_kg = bolt_total * stud_frac
    nut_kg = bolt_total * (1.0 - stud_frac)

    # 18-item BOM (bottom-up per GB/T 10609.2) with weights derived from exact OCCT CAD masses
    bom_raw = [
        ("1", "GB/T 713.2", "壳体圆筒 DN800×10", "1", "Q345R", part_masses["shell"]),
        ("2", "GB/T 713.2", "前/后管箱 DN800×10", "2", "Q345R", part_masses["channel_front"] + part_masses["channel_rear"]),
        ("3", "GB/T 25198", "椭圆封头 EHA800×10", "2", "Q345R", part_masses["elliptical_head_front"] + part_masses["elliptical_head_rear"]),
        ("4", "NB/T 47008", "固定管板 φ940×75", "2", "16Mn II", part_masses["tube_sheet_front"] + part_masses["tube_sheet_rear"]),
        ("5", "NB/T 47022", "管箱法兰 DN800", "2", "16Mn II", part_masses["main_flange_0"] + part_masses["main_flange_1"]),
        ("6", "GB/T 9948", "换热管 φ25×2.5×5200", "392", "20#", _sum_prefix("tube_", exclude_sheet=True)),
        ("7", "GB/T 151", "折流板 φ795.5×6", "30", "Q235B", _sum_prefix("baffle_")),
        ("8", "GB/T 151", "拉杆 φ16×4963", "6", "20#", _sum_prefix("tie_rod_")),
        ("9", "GB/T 151", "分程隔板 δ=10 延入封头", "1套", "Q235B", part_masses["pass_divider_front"] + part_masses["pass_divider_rear"]),
        ("10", "HG/T 20592", "壳程接管 N1/N2 DN100", "2套", "20#", part_masses["shell_nozzle_N1"] + part_masses["shell_nozzle_N2"]),
        ("11", "HG/T 20592", "管程接管 N3/N4 DN150", "2套", "20#", part_masses["water_nozzle_N3"] + part_masses["water_nozzle_N4"]),
        ("12", "HG/T 20592", "排气/排液 N5/N6 DN40", "2套", "20#", part_masses["vent_nozzle_N5"] + part_masses["drain_nozzle_N6"]),
        ("13", "NB/T 47065.1", "重型固定鞍座 B-F 120°", "1", "Q235B", part_masses["saddle_0"]),
        ("14", "NB/T 47065.1", "重型滑动鞍座 B-S 120°", "1", "Q235B", part_masses["saddle_1"]),
        ("15", "GB/T 151", "折流板定距管 φ25×3.5", "180", "20#", _sum_prefix("spacer_")),
        ("16", "按图", "带筋复合垫片 DN800", "2", "304+石墨", part_masses["gasket_front"] + part_masses["gasket_rear"]),
        ("17", "GB/T 901", "双头螺柱 M20×165", "48", "35CrMoA", stud_kg),
        ("18", "GB/T 6170", "六角螺母 M20×厚18", "96", "35#", nut_kg),
        ("19","GB/T 6170","六角螺母 M16×厚14.8","12","35#",_sum_prefix("locknut_")),
        ("20","按图","挡管 φ32×2×4802","3","20#",_sum_prefix("dummy_")),
        ("21","按图","密封条 25×6×4762","4","Q235B",_sum_prefix("sealstrip_0")),
        ("22","按图","密封条 51×6×4762","4","Q235B",_sum_prefix("sealstrip_1")),
    ]
    print(bom_raw,flush=True)
    bom_rows = [
        (idx, std, name, qty, mat, f"{round(w, 1):.1f}")
        for idx, std, name, qty, mat, w in bom_raw
    ]
    bom_sum = round(sum(round(w, 1) for *_, w in bom_raw), 1)

    print("total",bom_sum,flush=True)
    # GB/T 10609.1 title block (180x56 mm bottom-right; reviewer left blank — no fabricated sign-off!)
    tb = sheet.add_title_block(
        TitleBlockData(
            drawing_title="煤油冷却器总装配图",
            drawing_number="KJ-01-00",
            scale_label="1:10",
            material="Q345R / 16Mn / 20#",
            mass_kg=f"{bom_sum:.1f}",
            sheet_index=1,
            sheet_total=4,
            designer="张嘉桓",
            reviewer="",
            organization="长春理工大学",
            standard_note="GB/T 151-2026",
        )
    )
    _clean_text_insert_for_lint(sheet)

    bom_row_h = 6.6
    bom_rect = _draw_compact_table(
        sheet,
        tb.xmin,
        tb.ymax + (len(bom_rows) + 1) * bom_row_h,
        (10.0, 28.0, 66.0, 14.0, 24.0, 38.0),
        ("序号", "标准/代号", "名称", "数量", "材料", "质量(kg)"),
        bom_rows,
        row_h=bom_row_h,
        text_h=2.5,
        bottom_up=True,
    )

    # Top-right HG/T 20668 characteristic table & nozzle schedule (width 245 mm)
    tbl_w = 245.0
    spec_rows = [
        ("设计压力 MPa (壳/管)", "0.30 / 0.40"),
        ("工作压力 MPa (壳/管)", "0.20 / 0.30"),
        ("设计温度 ℃ (壳/管)", "160 / 100"),
        ("工作温度 ℃ (壳/管)", "140→40 / 30→40"),
        ("水压试验 MPa (壳/管)", "0.40 / 0.50"),
        ("介质名称 (壳/管)", "煤油 / 循环冷却水"),
        ("设计换热量 Q kW (热/冷)", "1541.66 / 1541.66"),
        ("质量流量 kg/s (壳/管)", "6.9444 / 36.9702"),
        ("核心压降 kPa (壳/管)", "3.74 / 38.12"),
        ("污垢热阻 m²·K/W (壳/管)", "0.000200 / 0.000176"),
        ("腐蚀裕量 / 焊缝系数", "2.0 mm / 0.85"),
        ("公称 / 有效面积 m²", "155 / 155.48"),
        ("总传热系数 K / 裕量", "411.3 W/(m²·K) / +34.55%"),
        ("管程数 / 换热管规格", "4程 / 392×φ25×2.5×5200"),
        ("净重 明细 / CAD kg", f"{bom_sum:.1f} / {sum(part_masses.values()):.2f}"),
        ("操作重 / 水压试验重 kg", f"{bom_sum + 2512.8:.1f} / {bom_sum + 2800.0:.1f}"),
    ]
    spec_rect = _draw_compact_table(
        sheet,
        f.xmax - tbl_w,
        f.ymax,
        (112.0, 133.0),
        ("项 目", "壳程 (煤油) / 管程 (冷却水)"),
        spec_rows,
        title="设备技术特性表 (HG/T 20668)",
        row_h=7.8,
        text_h=2.5,
    )
    noz_rows = [
        ("N1", "DN100", "φ108×4.5", "WN PN16 RF", "煤油入口 0° (距管板74)"),
        ("N2", "DN100", "φ108×4.5", "WN PN16 RF", "煤油出口 180° (距管板74)"),
        ("N3", "DN150", "φ159×5.0", "WN PN16 RF", "冷却水进 180° 偏置+110"),
        ("N4", "DN150", "φ159×5.0", "WN PN16 RF", "冷却水出 0° 偏置+110"),
        ("N5", "DN40", "φ48×3.5", "PL PN16 RF", "壳程排气 0° (壳中2525)"),
        ("N6", "DN40", "φ48×3.5", "PL PN16 RF", "壳程排液 180° (壳中2525)"),
    ]
    noz_rect = _draw_compact_table(
        sheet,
        f.xmax - tbl_w,
        spec_rect.ymin - 6.0,
        (16.0, 24.0, 34.0, 56.0, 115.0),
        ("符号", "DN", "接管规格", "法兰 HG/T 20592", "用途/方位与定位"),
        noz_rows,
        title="管 口 表 (HG/T 20668)",
        row_h=7.8,
        text_h=2.5,
    )

    # R06 first-angle multi-view layout metadata & provenance
    total_len = overall_axial_length(p)
    layout_exclusions = [
        LayoutRect(tb.xmin, tb.ymin, tb.xmax, tb.ymax, "title_block"),
        LayoutRect(bom_rect.xmin, bom_rect.ymin, bom_rect.xmax, bom_rect.ymax, "bom_table"),
        LayoutRect(spec_rect.xmin, spec_rect.ymin, spec_rect.xmax, spec_rect.ymax, "spec_table"),
        LayoutRect(noz_rect.xmin, noz_rect.ymin, noz_rect.xmax, noz_rect.ymax, "nozzle_table"),
    ]
    view_plan = solve_multiview_layout(
        PartExtents(length_x_mm=total_len, depth_y_mm=p["flange_od"], height_z_mm=1250.0),
        views=("front", "left"),
        sheet_size="A0",
        binding=True,
        projection="first_angle",
        exclusions=layout_exclusions,
        preferred_gutter_mm=56.0,
        annotation_halo_mm=18.0,
    )
    sc = 0.1  # locked GB/T 14690 1:10 ratio for KJ-01-00 A0 assembly drawing

    # ------------------------------------------------------------------
    # Top Band: B-B Front Channel, C-C Rear Channel, Tubesheet Map & 4-Pass Schematic
    # ------------------------------------------------------------------
    front_ch_parts = [
        parts_map["channel_front"],
        parts_map["pass_divider_front"],
        parts_map["water_nozzle_N3"],
        parts_map["water_nozzle_N4"],
    ]
    rear_ch_parts = [
        parts_map["channel_rear"],
        parts_map["pass_divider_rear"],
    ]
    bb_plane = Plane(origin=(0.0, 0.0, -p["channel_length"] * 0.5), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 0.0, 1.0))
    bb_center = (135.0, 742.0)
    bb_box = _place_section_view(sheet, front_ch_parts, bb_plane, bb_center, sc, seen, rear_hlr=False, hatch_scale=2.0)
    _draw_centerline_cross(sheet, bb_center[0], bb_center[1], 41.0, 41.0, ext=3.0)
    _add_label(sheet, "P1(出)", bb_center[0] + 22.0, bb_center[1] + 18.0, 2.5, center=True)
    _add_label(sheet, "P4(进)", bb_center[0] + 22.0, bb_center[1] - 18.0, 2.5, center=True)
    _add_label(sheet, "P2-P3", bb_center[0] - 20.0, bb_center[1] + 10.0, 2.5, center=True)
    _add_label(sheet, "B-B 前端管箱横剖 (1:10)", bb_center[0], bb_box[1] - 10.0, 3.0, center=True)

    cc_plane = Plane(
        origin=(0.0, 0.0, p["tube_length"] + p.get("rear_channel_length", p["channel_length"]) * 0.5),
        x_dir=(1.0, 0.0, 0.0),
        z_dir=(0.0, 0.0, 1.0),
    )
    cc_center = (315.0, 742.0)
    cc_box = _place_section_view(sheet, rear_ch_parts, cc_plane, cc_center, sc, seen, rear_hlr=False, hatch_scale=2.0)
    _draw_centerline_cross(sheet, cc_center[0], cc_center[1], 41.0, 41.0, ext=3.0)
    _add_label(sheet, "P1-P2", cc_center[0] + 19.0, cc_center[1] + 18.0, 2.5, center=True)
    _add_label(sheet, "P3-P4", cc_center[0] + 19.0, cc_center[1] - 18.0, 2.5, center=True)
    _add_label(sheet, "C-C 后端管箱横剖 (1:10)", cc_center[0], cc_box[1] - 10.0, 3.0, center=True)

    ts_center = (495.0, 742.0)
    ts_box = _place_projection_view(sheet, parts_map["tube_sheet_front"], (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), ts_center, sc, seen)
    _draw_centerline_cross(sheet, ts_center[0], ts_center[1], 47.0, 47.0, ext=3.0)
    _add_label(sheet, "管板布管简图 392孔 (1:10)", ts_center[0], ts_box[1] - 10.0, 3.0, center=True)

    _draw_four_pass_schematic(sheet, 600.0, 682.0, 305.0, 120.0)

    # ------------------------------------------------------------------
    # Middle Band: Main Stepped Section View (A-A) + Left View (first-angle aligned!)
    # ------------------------------------------------------------------
    front_step_names = {
        "channel_front",
        "elliptical_head_front",
        "water_nozzle_N3",
        "water_nozzle_N4",
        "pass_divider_front",
    }
    offset_parts = [pt for pt in all_parts if pt.label in front_step_names]
    main_parts = [pt for pt in all_parts if pt.label not in front_step_names]

    main_plane = Plane(origin=(0.0, 0.0, 0.0), x_dir=(0.0, 0.0, 1.0), z_dir=(-1.0, 0.0, 0.0))
    offset_plane = Plane(origin=(110.0, 0.0, 0.0), x_dir=(0.0, 0.0, 1.0), z_dir=(-1.0, 0.0, 0.0))
    # Rear HLR uses all parts except offset front-head solids already cut cleanly at x=110 (keep elliptical_head_front for outer crown outline!)
    rear_hlr_parts = [
        pt for pt in all_parts
        if pt.label not in ("water_nozzle_N3", "water_nozzle_N4", "pass_divider_front")
    ]
    front_center = (380.0, 480.0)
    f_box = _place_stepped_section_view(
        sheet,
        main_parts,
        main_plane,
        offset_parts,
        offset_plane,
        front_center,
        sc,
        seen,
        rear_hlr_parts=rear_hlr_parts,
    )
    # Exact world (z, y) -> sheet (x, y) anchored on rear elliptical crown (z=5755.0) & saddle base (y=-650.0)
    z0_x = f_box[2] - 5755.0 * sc
    axis_y = f_box[1] + 650.0 * sc
    x_head_min = z0_x - 655.0 * sc
    x_head_max = z0_x + 5755.0 * sc

    # Vessel horizontal centerline & vertical nozzle centerlines (clipped clear of collinear OUTLINE edges!)
    _add_centerline_clipped(sheet, (x_head_min - 8.0, axis_y), (x_head_max + 8.0, axis_y))
    n1_z = p["tube_sheet_thickness"] + 74.0
    n2_z = p["tube_length"] - p["tube_sheet_thickness"] - 74.0
    n34_z = -p["channel_length"] * 0.5
    n56_z = p["tube_length"] * 0.5
    for nz_x, y_lo, y_hi in (
        (z0_x + n34_z * sc, axis_y - 63.0, axis_y + 63.0),
        (z0_x + n1_z * sc, axis_y + 38.0, axis_y + 62.0),
        (z0_x + n56_z * sc, axis_y - 59.0, axis_y + 59.0),
        (z0_x + n2_z * sc, axis_y - 62.0, axis_y - 38.0),
    ):
        _add_centerline_clipped(sheet, (nz_x, y_lo), (nz_x, y_hi))

    # B-B (z=-310, clear of N3/N4!) and C-C (z=4700, clear of rear bolts!) cut indicators strictly outside channel walls
    _draw_section_cut_line(
        sheet,
        (z0_x - 310.0 * sc, axis_y + 55.0),
        (z0_x - 310.0 * sc, axis_y - 55.0),
        (-1.0, 0.0),
        "B",
        dash_len=5.0,
        arrow_len=4.5,
        text_h=3.0,
    )
    _draw_section_cut_line(
        sheet,
        (z0_x + 4700.0 * sc, axis_y + 53.0),
        (z0_x + 4700.0 * sc, axis_y - 53.0),
        (-1.0, 0.0),
        "C",
        dash_len=5.0,
        arrow_len=4.5,
        text_h=3.0,
    )

    # Left View (first-angle aligned strictly so world y=0 coincides with axis_y!)
    left_center = (804.0, axis_y)
    left_parts = deduplicate_axial_tubes(all_parts, (0, 0, -1))
    left_ext = [
        pt for pt in left_parts
        if not pt.label.startswith(("tube_", "baffle_", "tie_rod_", "spacer_", "bolt_rear_"))
    ]
    left_compound = Compound(children=left_ext)
    vis_l, _ = project(left_compound, (0.0, 0.0, -1.0), up=(0.0, 1.0, 0.0))
    src_l = edge_document(vis_l)
    ext_l = bbox.extents(src_l.modelspace())
    l_bb = left_compound.bounding_box()
    # Verified empirically: project(..., (0,0,-1), up=(0,1,0)) maps:
    #   u = -(x_world - l_cx_w),  v = +(y_world - l_cy_w)
    # So world x=0 -> left_center[0], world y=0 -> axis_y, world x=+110 -> left_center[0] - 11.0!
    l_cx_w = 0.5 * (l_bb.min.X + l_bb.max.X)
    l_cy_w = 0.5 * (l_bb.min.Y + l_bb.max.Y)
    l_ox = left_center[0] - sc * l_cx_w
    l_oy = axis_y + sc * l_cy_w
    _, l_box = _import_edges_dedup(sheet, vis_l, "OUTLINE", sc, (l_ox, l_oy), seen)
    if l_box is None:
        l_box = (
            l_ox + sc * ext_l.extmin.x,
            l_oy + sc * ext_l.extmin.y,
            l_ox + sc * ext_l.extmax.x,
            l_oy + sc * ext_l.extmax.y,
        )
    l_axis_x = left_center[0]
    n4_bb = parts_map["water_nozzle_N4"].bounding_box()
    n4_wx = 0.5 * (n4_bb.min.X + n4_bb.max.X)
    n4_proj_cx = left_center[0] - sc * n4_wx

    # Horizontal vessel centerline + upper centerline (lower stem drawn by stepped A-A symbol to avoid duplicate geometry)
    _add_centerline_clipped(sheet, (l_axis_x - 52.0, axis_y), (l_axis_x + 52.0, axis_y))
    _add_centerline_clipped(sheet, (l_axis_x, axis_y), (l_axis_x, l_box[3] + 2.0))
    _draw_stepped_cut_symbol(sheet, n4_proj_cx, l_box[3] + 2.0, axis_y, l_axis_x, l_box[1] - 2.0, label="A")

    # View titles
    _add_label(sheet, "主视图 (A-A 阶梯全剖 / 1:10)", 0.5 * (x_head_min + x_head_max), f_box[1] - 88.0, 4.0, center=True)
    _add_label(sheet, "左视图 (1:10)", l_axis_x, l_box[1] - 58.0, 4.0, center=True)

    # Main View top dimensions (strictly outside callout rail & centerline ends, zero duplicate ext lines!)
    _draw_linear_dim_manual(sheet, (x_head_min, axis_y), (x_head_max, axis_y), f_box[3] + 82.0, "外形总长 6410", horizontal=True, text_h=3.4)
    _draw_linear_dim_manual(sheet, (z0_x, axis_y), (z0_x + 5200.0 * sc, axis_y), f_box[3] + 67.0, "换热管长 5200", horizontal=True, text_h=3.1)
    # Intermediate axial nozzle locator chain (extension lines start above vertical nozzle CENTER ends!)
    y_noz_dim = f_box[3] + 52.0
    _draw_linear_dim_manual(sheet, (z0_x + n34_z * sc, f_box[3] + 27.0), (z0_x, f_box[3] + 27.0), y_noz_dim, "210", horizontal=True, text_h=2.5, arrow_len=2.0, arrow_w=0.6)
    _draw_linear_dim_manual(sheet, (z0_x + 75.0 * sc, f_box[3] + 27.0), (z0_x + n1_z * sc, f_box[3] + 27.0), y_noz_dim, "74", horizontal=True, text_h=2.5, arrow_len=1.8, arrow_w=0.55)
    _draw_linear_dim_manual(sheet, (z0_x + 75.0 * sc, f_box[3] + 27.0), (z0_x + n56_z * sc, f_box[3] + 27.0), y_noz_dim + 8, "2525", horizontal=True, text_h=2.6, arrow_len=2.0, arrow_w=0.6, draw_ext1=False)
    _draw_linear_dim_manual(sheet, (z0_x + n2_z * sc, f_box[3] + 27.0), (z0_x + 5125.0 * sc, f_box[3] + 27.0), y_noz_dim, "74", horizontal=True, text_h=2.5, arrow_len=1.8, arrow_w=0.55)

    # Main View bottom dimensions: exact baffle chain 140 + 23x180=4140 + 140 = 5050 (zero duplicate ext lines!)
    bz = baffle_z_centers(p)
    z_sad0, z_sad1 = saddle_z_centers(p)
    y_baf_dim = f_box[1] - 43.0
    _draw_linear_dim_manual(sheet, (z0_x + 75.0 * sc, axis_y - 40.0), (z0_x + bz[0] * sc, axis_y - 40.0), y_baf_dim, "147", horizontal=True, text_h=2.5, arrow_len=1.8, arrow_w=0.55)
    _draw_linear_dim_manual(sheet, (z0_x + bz[0] * sc, axis_y - 40.0), (z0_x + bz[-1] * sc, axis_y - 40.0), y_baf_dim, "29×164=4756", horizontal=True, text_h=2.8, draw_ext1=False, draw_ext2=False)
    _draw_linear_dim_manual(sheet, (z0_x + bz[-1] * sc, axis_y - 40.0), (z0_x + 5125.0 * sc, axis_y - 40.0), y_baf_dim, "147", horizontal=True, text_h=2.5, arrow_len=1.8, arrow_w=0.55)
    _draw_linear_dim_manual(sheet, (z0_x + 75.0 * sc, y_baf_dim - 3.5), (z0_x + 5125.0 * sc, y_baf_dim - 3.5), f_box[1] - 58.0, "壳体净长 5050", horizontal=True, text_h=3.1)
    _draw_linear_dim_manual(sheet, (z0_x + z_sad0 * sc, f_box[1]), (z0_x + z_sad1 * sc, f_box[1]), f_box[1] - 73.0, f"鞍座跨距 {z_sad1 - z_sad0:.0f}", horizontal=True, text_h=3.1)

    # Left View dimensions: 偏置 110 (top, ext clear of A-A/CENTER), THREE separate bottom dims (φ940, 720, 580), 1250 (right)
    _draw_linear_dim_manual(sheet, (n4_proj_cx, l_box[3] + 7.5), (l_axis_x, l_box[3] + 7.5), l_box[3] + 24.0, "偏置110", horizontal=True, text_h=2.6, arrow_len=1.8, arrow_w=0.55)
    _draw_linear_dim_manual(sheet, (l_box[0], axis_y), (l_box[2], axis_y), l_box[1] - 14.0, "φ940", horizontal=True, text_h=2.8)
    _draw_linear_dim_manual(sheet, (l_axis_x - 36.0, l_box[1]), (l_axis_x + 36.0, l_box[1]), l_box[1] - 28.0, "底板宽 720", horizontal=True, text_h=2.8)
    _draw_linear_dim_manual(sheet, (l_axis_x - 29.0, l_box[1]), (l_axis_x + 29.0, l_box[1]), l_box[1] - 42.0, "地脚孔距 580", horizontal=True, text_h=2.8)
    _draw_linear_dim_manual(sheet, (l_box[2], l_box[1]), (l_box[2], l_box[3]), l_box[2] + 22.0, "1250", horizontal=False, text_h=3.0)

    # Nozzle tags strictly positioned clear of centerlines & callout leader corridors
    noz_tags = [
        ("N4(DN150出)", x_head_min - 20.0, axis_y + 53.0, 2.5),
        ("N1(DN100进)", z0_x + n1_z * sc + 13.0, axis_y + 50.5, 2.5),
        ("N5(DN40排气)", z0_x + n56_z * sc + 10.0, axis_y + 50.5, 2.5),
        ("N3(DN150进)", x_head_min - 20.0, axis_y - 54.5, 2.5),
        ("N6(DN40排液)", z0_x + n56_z * sc + 10.0, axis_y - 50.5, 2.5),
        ("N2(DN100出)", z0_x + n2_z * sc - 31.0, axis_y - 52.0, 2.5),
    ]
    for txt, tx_n, ty_n, th_n in noz_tags:
        _add_label(sheet, txt, tx_n, ty_n, th_n)

    # R04 LabelPlacer collision-free callout bubbles 1–18
    b_pts = bolt_positions(p)
    top_bolt_y = max(by for bx, by in b_pts if bx > 0)
    f_rect = Rect2D(x_head_min, f_box[1] - 3.0, x_head_max, f_box[3] + 3.0)
    callout_specs = [
        ("3", (z0_x - 615.0 * sc, axis_y + 210.0 * sc), "top"),
        ("9", (z0_x - 510.0 * sc, axis_y + 0.0), "top"),                # divider inside front elliptical head dome!
        ("2", (z0_x - 335.0 * sc, axis_y + 390.0 * sc), "top"),
        ("17", (z0_x - 52.0 * sc, axis_y + top_bolt_y * sc), "top"),
        ("16", (z0_x + 3.0 * sc, axis_y + 422.0 * sc), "top"),
        ("5", (z0_x - 24.0 * sc, axis_y + 462.0 * sc), "top"),
        ("4", (z0_x + 20.0 * sc, axis_y + 462.0 * sc), "top"),
        ("1", (z0_x + 1500.0 * sc, axis_y + 408.0 * sc), "top"),
        ("6", (z0_x + 1880.0 * sc, axis_y + 120.0 * sc), "top"),
        ("12", (z0_x + (n56_z - 55.0) * sc, axis_y + 545.0 * sc), "top"),  # N5 flange rim, clear of centerline & 2525!
        ("7", (z0_x + bz[18] * sc, axis_y + 375.0 * sc), "top"),           # baffle_16 rim above tube bundle!
        ("15", (z0_x + 3150.0 * sc, axis_y + 166.58 * sc), "top"),         # spacer tube in Bay 17!
        ("18", (z0_x + 5252.0 * sc, axis_y + top_bolt_y * sc), "top"),     # hex nut on rear flange bolt!
        ("11", (z0_x + (n34_z + 60.0) * sc, axis_y - 595.0 * sc), "bottom"), # N3 flange rim, clear of centerline!
        ("13", (z0_x + (z_sad0 + 100.0) * sc, axis_y - 635.0 * sc), "bottom"),
        ("8", (z0_x + 3330.0 * sc, axis_y - 166.58 * sc), "bottom"),       # tie rod axis!
        ("14", (z0_x + (z_sad1 - 100.0) * sc, axis_y - 635.0 * sc), "bottom"),
        ("10", (z0_x + (n2_z + 55.0) * sc, axis_y - 575.0 * sc), "bottom"),  # N2 flange rim, clear of centerline!
    ]
    requests = [
        CalloutRequest(item_id=k, label=k, anchor=anc, view_rect=f_rect, preferred_side=side, bubble_radius_mm=3.8)
        for k, anc, side in callout_specs
    ]
    obstacles = [
        Rect2D(r.xmin, r.ymin, r.xmax, r.ymax)
        for r in (tb, bom_rect, spec_rect, noz_rect)
    ] + [
        Rect2D(l_box[0] - 8.0, l_box[1] - 64.0, l_box[2] + 34.0, l_box[3] + 34.0),
        Rect2D(x_head_min - 8.0, f_box[3] + 46.0, x_head_max + 8.0, f_box[3] + 92.0),
        Rect2D(x_head_min - 8.0, f_box[1] - 94.0, x_head_max + 8.0, f_box[1] - 38.0),
    ] + [
        Rect2D(tx_n - 1.5, ty_n - 1.0, tx_n + sum(th_n if ord(c) > 127 else 0.72 * th_n for c in txt) + 1.5, ty_n + th_n + 1.2)
        for txt, tx_n, ty_n, th_n in noz_tags
    ]
    sheet_rect = Rect2D(f.xmin + 2.0, f.ymin + 2.0, f.xmax - 2.0, f.ymax - 2.0)
    placement = solve_sheet_labels(
        sheet_rect,
        exclusions=obstacles,
        callouts=requests,
        config=PlacerConfig(default_bubble_radius_mm=3.8, default_text_height_mm=2.8, lane_base_offset_mm=16.0, lane_pitch_mm=9.5),
    )
    _emit_callouts_clean(sheet, placement, text_h=2.7)
    _add_label(sheet,"V6  设计评审用   /   水侧热平衡出口 40.000 ℃   /   试验压力及紧固载荷待复核", 917, 442, 3.0)
    _add_label(sheet,"19  M16 双螺母    20  中央挡管    21、22  周边密封条，见配套定位表", 917, 428, 2.8)
    _add_label(sheet,"质量按钢当量估计，投制前须核实材料、开孔补强和管板温差应力。",917,414,2.8)

    # ------------------------------------------------------------------
    # Lower-Middle Detail Row: Detail I (2:1), Detail II (1:2), Baffle (1:10), Saddle Plan (1:10)
    # ------------------------------------------------------------------
    _draw_tubesheet_joint_detail(sheet, 145.0, 238.0)

    # Detail II: Real OCCT radial meridian section through bolt_front_00 (theta = 7.5°) at scale 1:2 (0.5)
    bx0, by0 = b_pts[0]
    r_b = math.hypot(bx0, by0)
    ux_b, uy_b = bx0 / r_b, by0 / r_b
    joint_plane = Plane(origin=(0.0, 0.0, 0.0), x_dir=(0.0, 0.0, 1.0), z_dir=(-uy_b, ux_b, 0.0))
    joint_parts = [
        parts_map["channel_front"],
        parts_map["main_flange_0"],
        parts_map["gasket_front"],
        parts_map["tube_sheet_front"],
        parts_map["shell"],
        parts_map["bolt_front_00"],
    ]
    j_center = (395.0, 235.0)
    j_box = _place_section_view(
        sheet,
        joint_parts,
        joint_plane,
        j_center,
        0.5,
        seen,
        rear_hlr=False,
        window=(-105.0, 105.0, 380.0, 478.0),
    )
    j_ox = j_center[0] - 0.5 * 0.5 * (-105.0 + 105.0)
    j_oy = j_center[1] - 0.5 * 0.5 * (380.0 + 478.0)
    # Bolt axis centerline in Detail II (r = 445)
    bolt_ry = j_oy + 0.5 * 445.0
    sheet.msp.add_line((j_box[0] - 5.0, bolt_ry), (j_box[2] + 5.0, bolt_ry), dxfattribs={"layer": "CENTER"})
    _draw_linear_dim_manual(sheet, (j_ox - 44.0 * 0.5, j_box[3]), (j_ox - 4.0 * 0.5, j_box[3]), j_box[3] + 10.0, "40", horizontal=True, text_h=2.5, arrow_len=2.0, arrow_w=0.6)
    _draw_linear_dim_manual(sheet, (j_ox - 4.0 * 0.5, j_box[3]), (j_ox + 0.0 * 0.5, j_box[3]), j_box[3] + 22.0, "隙4", horizontal=True, text_h=2.5, arrow_len=1.6, arrow_w=0.5)
    _draw_linear_dim_manual(sheet, (j_ox + 0.0 * 0.5, j_box[3]), (j_ox + 75.0 * 0.5, j_box[3]), j_box[3] + 10.0, "75", horizontal=True, text_h=2.5, arrow_len=2.0, arrow_w=0.6)
    _add_label(sheet, "M20×165 双头螺柱+螺母", j_center[0], j_box[1] - 9.0, 2.5, center=True)
    _add_label(sheet, "凸台5 / 槽深5 / 垫厚4", j_center[0], j_box[1] - 16.5, 2.5, center=True)
    _add_label(sheet, "详图 II: 管箱法兰与垫片连接 (1:2)", j_center[0], j_box[1] - 25.5, 3.1, center=True)

    # Single segmental baffle overview (1:10)
    bf_center = (605.0, 238.0)
    bf_box = _place_projection_view(sheet, parts_map["baffle_00"], (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), bf_center, sc, seen)
    _draw_centerline_cross(sheet, bf_center[0], bf_center[1], 40.0, 40.0, ext=1.5)
    _draw_linear_dim_manual(sheet, (bf_box[0], bf_center[1]), (bf_box[2], bf_center[1]), bf_box[1] - 15.0, "φ795.5 (25%切口)", horizontal=True, text_h=2.5, arrow_len=2.0, arrow_w=0.6)
    _add_label(sheet, "折流板单弓形简图 (1:10)", bf_center[0], bf_box[1] - 25.5, 3.0, center=True)

    # B-S Sliding Saddle baseplate plan view (bottom projection along -Y, scale 1:10)
    sp_center = (815.0, 238.0)
    sp_box = _place_projection_view(sheet, parts_map["saddle_1"], (0.0, -1.0, 0.0), (1.0, 0.0, 0.0), sp_center, sc, seen)
    _draw_linear_dim_manual(sheet, (sp_box[0], sp_box[1]), (sp_box[2], sp_box[1]), sp_box[1] - 11.0, "720 (孔距580)", horizontal=True, text_h=2.5, arrow_len=2.0, arrow_w=0.6)
    _draw_linear_dim_manual(sheet, (sp_box[2], sp_box[1]), (sp_box[2], sp_box[3]), sp_box[2] + 15.0, "240", horizontal=False, text_h=2.5, arrow_len=2.0, arrow_w=0.6)
    _add_label(sheet, "B-S 滑动座底板 (4-26×56长圆孔 / 1:10)", sp_center[0], sp_box[1] - 22.0, 2.5, center=True)
    _add_label(sheet, "注: 左端 B-F 固定座为 4-φ26 圆孔", sp_center[0], sp_box[1] - 31.0, 2.5, center=True)

    # ------------------------------------------------------------------
    # Frameless Technical Requirements (bottom-left; formal engineering text only)
    # ------------------------------------------------------------------
    notes = [
        "1. 本设备按 GB/T 150.1~150.4-2024《压力容器》、GB/T 151-2026《热交换器》及 TSG 21-2016 制造、检验与验收。",
        "2. 焊接按 NB/T 47015-2023；A、B 类接头按 NB/T 47013.2-2015 进行 20% 局部射线检测，质量等级 III 级合格；焊缝系数 φ=0.85。",
        "3. 换热管 (GB/T 9948-2025, 20#) 与固定管板采用强度焊+贴胀连接，管孔 φ25.4(+0.15/0)，贴胀深 30 mm (详见详图 I)。",
        "4. 折流板 30 块 (间距 147+29×164+147=5050 mm)，6 根 φ16 拉杆配 180 件 φ25×3.5 定距管固定；单边间隙 2.25 mm，上下 25% 切口交替同轴装配。",
        "5. 前后分程隔板 (δ=10 mm) 延伸至封头内壁。前T后直槽 12×5，与环槽齐底。19 双螺母锁紧，20 挡管与 21、22 密封条见部装。",
        "6. 支座按 NB/T 47065.1-2018 选用 DN800 120° 重型鞍座 (左端 B-F 固定式 4-φ26 圆孔，右端 B-S 滑动式 4-26×56 长圆孔)；管口法兰按 HG/T 20592-2009 (N1~N4 WN，N5~N6 PL)。",
        "7. 完工后进行壳程 0.40 MPa、管程 0.50 MPa 液压试验，保压不少于 30 min 无渗漏与异常变形；外表面除锈 Sa2.5 级，涂环氧富锌底漆与面漆各两道。",
    ]
    tx, ty_top = f.xmin + 14.0, 128.0
    _add_label(sheet, "技术要求", tx, ty_top, 4.4)
    for i, ln in enumerate(notes):
        _add_label(sheet, ln, tx, ty_top - 9.5 - i * 8.0, 2.95)

    # Provenance audit register (R06)
    prov = ProvenanceRegister()
    for fname, val, src in (
        ("overall_length", total_len, "design_parameters.yaml:overall_length_mm+2x10_head"),
        ("tube_length", p["tube_length"], "design_parameters.yaml:tube_bundle.length_mm"),
        ("shell_id", p["shell_id"], "design_parameters.yaml:shell.ID_mm"),
        ("shell_wall", p["shell_wall"], "design_parameters.yaml:shell.thickness_mm"),
        ("baffle_spacing", p["baffle_spacing"], "design_parameters.yaml:baffles.spacing_mm"),
        ("saddle_span", z_sad1 - z_sad0, "calc:saddle_z_centers(offset=650)"),
        ("cad_steel_mass_kg", bom_sum, "calc:OCCT BRep VolumeProperties * 7850 (BOM reconciled)"),
    ):
        prov.record(view="KJ-01-00", label=fname, value_mm=float(val), provenance=src)

    _mirror_model_to_paperspace(sheet, "KJ-01-00")
    dxf_path = sheet.save_dxf_atomic(out_dir / "KJ-01-00_A0_总装配图.dxf")
    export_layout_json_atomic(view_plan, out_dir / "KJ-01-00_layout.json", provenance_audit=prov.audit())
    pdf_path, png_path = _export_pdf_and_png(dxf_path, 1189.0, 841.0, dpi=180)
    return {
        "sheet": "KJ-01-00",
        "size": "A0",
        "dxf": str(dxf_path),
        "pdf": str(pdf_path),
        "png": str(png_path),
        "bom_sum_kg": bom_sum,
        "label_placer_clean": placement.clean,
        "label_unplaced": len(placement.unplaced),
        "label_crossings": len(placement.residual_crossings),
        "provenance": prov.audit(),
    }


def _build_kj_01_01(parts_map: dict, part_masses: dict[str, float], p: dict, out_dir: Path) -> dict[str, Any]:
    """A1 Fixed Tubesheet Detail Drawing (392 holes, 4-pass symmetry, 24 bolt holes)."""
    from build123d import Plane

    sheet = GbtSheet("A1", binding=True, lineweight_group=5)
    _set_cjk_font(sheet)
    seen: set[tuple] = set()

    ts_mass = round(part_masses["tube_sheet_front"], 1)
    sheet.add_title_block(
        TitleBlockData(
            drawing_title="前管板零件图",
            drawing_number="KJ-01-01",
            scale_label="1:2.5",
            material="16Mn II锻",
            mass_kg=f"{ts_mass:.1f}",
            sheet_index=2,
            sheet_total=4,
            designer="张嘉桓",
            reviewer="",
            organization="长春理工大学",
            standard_note="GB/T 151-2026",
        )
    )
    _clean_text_insert_for_lint(sheet)

    ts = parts_map["tube_sheet_front"]
    sc = 0.4  # 1:2.5 standard GB/T 14690 scale -> φ940 -> 376 mm
    c_main = (260.0, 320.0)
    m_box = _place_projection_view(sheet, ts, (0.0, 0.0, -1.0), (0.0, 1.0, 0.0), c_main, sc, seen)
    _draw_centerline_cross(sheet, c_main[0], c_main[1], (m_box[2] - m_box[0]) * 0.5, (m_box[3] - m_box[1]) * 0.5, ext=5.0)
    sheet.msp.add_circle(c_main, p["flange_bolt_circle"] * 0.5 * sc, dxfattribs={"layer": "CENTER"})

    sec_plane = Plane(origin=(0.0, 0.0, 0.0), x_dir=(0.0, 0.0, 1.0), z_dir=(-1.0, 0.0, 0.0))
    c_sec = (545.0, 320.0)
    s_box = _place_section_view(sheet, [ts], sec_plane, c_sec, sc, seen, rear_hlr=False, hatch_scale=2.0)

    _draw_linear_dim_manual(sheet, (m_box[0], c_main[1]), (m_box[2], c_main[1]), m_box[3] + 18.0, "外径 φ940 (BCD φ890, 24-φ22)", horizontal=True, text_h=3.2)
    otl = 2 * max(math.hypot(x, y) for x, y, _ in tube_pass_assignments(p)) + p["tube_od"]
    _draw_linear_dim_manual(sheet, (c_main[0] - (otl / 2) * sc, c_main[1]), (c_main[0] + (otl / 2) * sc, c_main[1]), m_box[1] - 18.0, f"OTL φ{otl:.2f} / 392×φ25.4 (t=32)", horizontal=True, text_h=3.0)
    _draw_linear_dim_manual(sheet, (s_box[0], s_box[3]), (s_box[2], s_box[3]), s_box[3] + 16.0, "δ=75", horizontal=True, text_h=3.2)
    _add_label(sheet, "主视图 (392孔 4管程对称 / 1:2.5)", c_main[0], m_box[1] - 38.0, 3.8, center=True)
    _add_label(sheet, "A-A 剖视图 (1:2.5)", c_sec[0], s_box[1] - 20.0, 3.6, center=True)

    notes = [
        "1. 材料：16Mn II级锻件，按 NB/T 47008-2017 验收。",
        "2. 392 个管孔按数控坐标钻削，孔径 φ25.4(+0.15/0)，Ra≤12.5 μm。",
        "3. 周边螺栓孔 24-φ22 均布于分度圆 φ890 mm，与管箱法兰配钻。",
        "4. 分程隔板槽宽 12 mm × 深 5 mm，四管程每程严格对称 98 孔。环槽 φ796/860 深5，前T后直。",
        "5. 管板两面平面度 ≤0.5 mm，背面 R380 上 6-M16 深25，方位 0°、±26°、180°、±154°。",
    ]
    tx, ty = 605.0, 480.0
    _add_label(sheet, "技术要求", tx, ty, 4.2)
    for i, ln in enumerate(notes):
        _add_label(sheet, ln, tx, ty - 9.0 - i * 8.0, 2.9)

    _add_label(sheet, "分程排布：正三角形 30° 排列", 605.0, 230.0, 3.2)
    _add_label(sheet, "每象限 98 孔，中心距 32 mm", 605.0, 221.0, 3.0)
    _add_label(sheet, "最小孔桥 6.6 mm (≥4.5 mm)", 605.0, 212.0, 3.0)

    _mirror_model_to_paperspace(sheet, "KJ-01-01")
    dxf_path = sheet.save_dxf_atomic(out_dir / "KJ-01-01_A1_前管板零件图.dxf")
    pdf_path, png_path = _export_pdf_and_png(dxf_path, 841.0, 594.0, dpi=180)
    return {"sheet": "KJ-01-01", "size": "A1", "dxf": str(dxf_path), "pdf": str(pdf_path), "png": str(png_path)}


def _build_kj_01_02(parts_map: dict, all_parts: list, part_masses: dict[str, float], p: dict, out_dir: Path) -> dict[str, Any]:
    """A1 Shell, Baffles, Spacers & 120-deg 5-Rib Heavy Saddles (B-F / B-S) Sub-Assembly."""
    from build123d import Compound

    sheet = GbtSheet("A1", binding=True, lineweight_group=5)
    _set_cjk_font(sheet)
    seen: set[tuple] = set()

    sub_mass = round(
        sum(
            m for lbl, m in part_masses.items()
            if lbl in ("shell", "shell_nozzle_N1", "shell_nozzle_N2", "vent_nozzle_N5", "drain_nozzle_N6", "saddle_0", "saddle_1")
            or (lbl.startswith("tube_") and lbl[5:].isdigit())
            or lbl.startswith(("baffle_", "tie_rod_", "spacer_", "sealstrip_", "locknut_", "dummy_"))
        ),
        1,
    )
    sheet.add_title_block(
        TitleBlockData(
            drawing_title="壳体管束与重型鞍座图",
            drawing_number="KJ-01-02",
            scale_label="1:10 / 1:5",
            material="Q345R / Q235B",
            mass_kg=f"{sub_mass:.1f}",
            sheet_index=3,
            sheet_total=4,
            designer="张嘉桓",
            reviewer="",
            organization="长春理工大学",
            standard_note="NB/T 47065.1",
        )
    )
    _clean_text_insert_for_lint(sheet)

    shell_grp = Compound(children=[
        parts_map["shell"],
        parts_map["shell_nozzle_N1"],
        parts_map["shell_nozzle_N2"],
        parts_map["vent_nozzle_N5"],
        parts_map["drain_nozzle_N6"],
        parts_map["saddle_0"],
        parts_map["saddle_1"],
    ])
    sh_box = _place_projection_view(sheet, shell_grp, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (310.0, 440.0), 0.1, seen)
    _draw_linear_dim_manual(sheet, (sh_box[0], sh_box[1]), (sh_box[2], sh_box[1]), sh_box[3] + 14.0, "壳体净长 5050 (147+29×164+147)", horizontal=True, text_h=3.1)
    _add_label(sheet, "壳体与重型鞍座部装 (1:10, N1/N2为WN法兰)", 0.5 * (sh_box[0] + sh_box[2]), sh_box[1] - 18.0, 3.4, center=True)

    bf = parts_map["baffle_00"]
    bf_box = _place_projection_view(sheet, bf, (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (160.0, 200.0), 0.2, seen)
    _draw_centerline_cross(sheet, 160.0, 200.0, (bf_box[2] - bf_box[0]) * 0.5, (bf_box[3] - bf_box[1]) * 0.5, ext=2.0)
    _draw_linear_dim_manual(sheet, (bf_box[0], 200.0), (bf_box[2], 200.0), bf_box[1] - 18.0, "φ795.5 (25%切口)", horizontal=True, text_h=3.0)
    _add_label(sheet, "单弓形折流板 (1:5 / 24件)", 160.0, bf_box[1] - 30.0, 3.4, center=True)

    sad0 = parts_map["saddle_0"]
    sa_box = _place_projection_view(sheet, sad0, (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (410.0, 210.0), 0.2, seen)
    _draw_linear_dim_manual(sheet, (sa_box[0], sa_box[1]), (sa_box[2], sa_box[1]), sa_box[1] - 14.0, "底板 720 (5筋板 / 120°垫板)", horizontal=True, text_h=3.0)
    _add_label(sheet, "B-F 重型固定鞍座正视图 (1:5)", 410.0, sa_box[1] - 32.0, 3.3, center=True)

    sb_box = _place_projection_view(sheet, sad0, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (575.0, 210.0), 0.2, seen)
    _draw_linear_dim_manual(sheet, (sb_box[0], sb_box[1]), (sb_box[2], sb_box[1]), sb_box[1] - 14.0, "垫板宽 300", horizontal=True, text_h=3.0)
    _add_label(sheet, "鞍座侧视图 (1:5)", 575.0, sb_box[1] - 32.0, 3.4, center=True)

    sad1 = parts_map["saddle_1"]
    sp_box = _place_projection_view(sheet, sad1, (0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (705.0, 420.0), 0.2, seen)
    _add_label(sheet, "B-S 重型滑动鞍座底板 (4-26×56长圆孔 / 1:5)", 705.0, sp_box[1] - 20.0, 2.7, center=True)

    notes = [
        "1. 折流板共 30 块 (δ=6 mm, 管孔 φ25.4, 拉杆孔 6-φ16.6), 间距 147+29×164+147=5050 mm；切边距轴线200，管孔按实配直径差0.35~0.40。",
        "2. 拉杆 φ16×4963 共 6 根，配 φ25×3.5 定距管 180 件；旋入22，末端M16双螺母锁紧。",
        "3. 120° 重型鞍座 (NB/T 47065.1-2018): 左端 B-F 固定座 4-φ26 圆孔，右端 B-S 滑动座 4-26×56 长圆孔。",
        "4. 挡管 3-φ32×2 中距144，焊于折流板。密封条厚6，宽25及51各4件，成对焊接，定位见计算书第06节。",
        "5. 部装质量含392根换热管、壳体接管、支承及防旁路件，不含两块管板及主法兰紧固件。",
    ]
    _add_label(sheet, "技术要求", 55.0, 74.0, 4.0)
    for i, ln in enumerate(notes):
        _add_label(sheet, ln, 55.0, 64.5 - i * 7.5, 2.8)

    _mirror_model_to_paperspace(sheet, "KJ-01-02")
    dxf_path = sheet.save_dxf_atomic(out_dir / "KJ-01-02_A1_壳体与管束部装图.dxf")
    pdf_path, png_path = _export_pdf_and_png(dxf_path, 841.0, 594.0, dpi=180)
    return {"sheet": "KJ-01-02", "size": "A1", "dxf": str(dxf_path), "pdf": str(pdf_path), "png": str(png_path)}


def _build_kj_01_03(parts_map: dict, part_masses: dict[str, float], p: dict, out_dir: Path) -> dict[str, Any]:
    """A1 Front & Rear Channel / EHA800x10 Head / Extended 4-Pass Divider Sub-Assembly."""
    from build123d import Compound, Plane

    sheet = GbtSheet("A1", binding=True, lineweight_group=5)
    _set_cjk_font(sheet)
    seen: set[tuple] = set()

    ch_keys = (
        "channel_front", "elliptical_head_front", "main_flange_0", "gasket_front",
        "pass_divider_front", "water_nozzle_N3", "water_nozzle_N4",
        "channel_rear", "elliptical_head_rear", "main_flange_1", "gasket_rear", "pass_divider_rear",
    )
    sub_mass = round(sum(part_masses[k] for k in ch_keys), 1)
    sheet.add_title_block(
        TitleBlockData(
            drawing_title="前后管箱与分程隔板图",
            drawing_number="KJ-01-03",
            scale_label="1:5",
            material="Q345R / Q235B",
            mass_kg=f"{sub_mass:.1f}",
            sheet_index=4,
            sheet_total=4,
            designer="张嘉桓",
            reviewer="",
            organization="长春理工大学",
            standard_note="GB/T 25198",
        )
    )
    _clean_text_insert_for_lint(sheet)

    front_list = [
        parts_map["channel_front"],
        parts_map["elliptical_head_front"],
        parts_map["main_flange_0"],
        parts_map["gasket_front"],
        parts_map["pass_divider_front"],
        parts_map["water_nozzle_N3"],
        parts_map["water_nozzle_N4"],
    ]
    rear_list = [
        parts_map["channel_rear"],
        parts_map["elliptical_head_rear"],
        parts_map["main_flange_1"],
        parts_map["gasket_rear"],
        parts_map["pass_divider_rear"],
    ]

    f_box = _place_projection_view(sheet, Compound(children=front_list), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (165.0, 345.0), 0.2, seen)
    _draw_linear_dim_manual(sheet, (f_box[0], f_box[1]), (f_box[2], f_box[1]), f_box[1] - 16.0, "656 (管箱421+封头235)", horizontal=True, text_h=3.0)
    _add_label(sheet, "前端管箱部装 (1:5 / N3,N4 WN法兰)", 165.0, f_box[1] - 34.0, 3.3, center=True)

    sec_front = Plane(origin=(0.0, 0.0, -p["channel_length"] * 0.5), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 0.0, 1.0))
    df_box = _place_section_view(sheet, front_list, sec_front, (425.0, 345.0), 0.2, seen, rear_hlr=False, hatch_scale=2.0)
    _draw_centerline_cross(sheet, 425.0, 345.0, (df_box[2] - df_box[0]) * 0.5, (df_box[3] - df_box[1]) * 0.5, ext=2.0)
    # Explicit x=+110 mm offset axis & dimension for N3/N4 (ext lines start strictly clear of CENTER!)
    n34_x = 425.0 + 110.0 * 0.2
    sheet.msp.add_line((n34_x, df_box[1] - 2.0), (n34_x, df_box[3] + 2.0), dxfattribs={"layer": "CENTER"})
    _draw_linear_dim_manual(sheet, (425.0, df_box[3] + 3.5), (n34_x, df_box[3] + 3.5), df_box[3] + 15.0, "偏置110", horizontal=True, text_h=2.8, arrow_len=2.2, arrow_w=0.65)
    _add_label(sheet, "前端T形四管程隔板剖视 (1:5)", 425.0, df_box[1] - 24.0, 3.4, center=True)
    _add_label(sheet, "P1(出)", 463.0, 383.0, 2.8, center=True)
    _add_label(sheet, "P4(进)", 463.0, 307.0, 2.8, center=True)
    _add_label(sheet, "折返腔 P2-P3", 385.0, 371.0, 2.8, center=True)

    r_box = _place_projection_view(sheet, Compound(children=rear_list), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (685.0, 345.0), 0.2, seen)
    _draw_linear_dim_manual(sheet, (r_box[0], r_box[1]), (r_box[2], r_box[1]), r_box[1] - 16.0, "556 (管箱321+封头235)", horizontal=True, text_h=3.0)
    _add_label(sheet, "后端管箱部装 (1:5)", 685.0, r_box[1] - 34.0, 3.6, center=True)

    notes = [
        "1. 前后封头选用标准椭圆形封头 EHA800×10 (Q345R，GB/T 25198-2023)，直边 25 mm，外高 235 mm。",
        "2. 管箱法兰为 DN800 乙型配 24-φ22 螺栓孔 (BCD φ890 mm)，夹 4 mm 带筋复合垫片并配 M20×165 双头螺柱连接。",
        "3. 前端 T 形分程隔板 (δ=10 mm) 连续延伸至 EHA 封头内壁焊牢，N3/N4 选用带颈对焊 WN 法兰并偏置 x=+110 mm 避开竖隔板。",
        "4. 后端一字分程隔板 (δ=10 mm) 同样延伸至后端封头内壁焊牢，形成上下 2 腔室，设计流向为 N3→P4→P3→P2→P1→N4。后隔板定位见总图 C-C。",
    ]
    _add_label(sheet, "技术要求", 55.0, 128.0, 4.2)
    for i, ln in enumerate(notes):
        _add_label(sheet, ln, 55.0, 117.0 - i * 8.5, 2.85)

    _mirror_model_to_paperspace(sheet, "KJ-01-03")
    dxf_path = sheet.save_dxf_atomic(out_dir / "KJ-01-03_A1_前后管箱部装图.dxf")
    pdf_path, png_path = _export_pdf_and_png(dxf_path, 841.0, 594.0, dpi=180)
    return {"sheet": "KJ-01-03", "size": "A1", "dxf": str(dxf_path), "pdf": str(pdf_path), "png": str(png_path)}


# ---------------------------------------------------------------------------
# Fast Instanced 3D VTK Offscreen Renders
# ---------------------------------------------------------------------------


def _solid_polydata(solid, tolerance: float = 1.5, angular_tolerance: float = 0.25):
    """Fast solid-level tessellation into vtkPolyData (avoids face-by-face Python overhead)."""
    import vtk

    vertices, triangles = solid.tessellate(tolerance, angular_tolerance)
    points = vtk.vtkPoints()
    points.SetNumberOfPoints(len(vertices))
    for i, v in enumerate(vertices):
        points.SetPoint(i, float(v.X), float(v.Y), float(v.Z))
    cells = vtk.vtkCellArray()
    for a, b, c in triangles:
        tri = vtk.vtkTriangle()
        tri.GetPointIds().SetId(0, int(a))
        tri.GetPointIds().SetId(1, int(b))
        tri.GetPointIds().SetId(2, int(c))
        cells.InsertNextCell(tri)
    poly = vtk.vtkPolyData()
    poly.SetPoints(points)
    poly.SetPolys(cells)
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(poly)
    normals.ConsistencyOn()
    normals.SplittingOff()
    normals.AutoOrientNormalsOn()
    normals.Update()
    return normals.GetOutput()


def _feature_edges_poly(poly):
    import vtk

    features = vtk.vtkFeatureEdges()
    features.SetInputData(poly)
    features.BoundaryEdgesOn()
    features.FeatureEdgesOn()
    features.ManifoldEdgesOff()
    features.NonManifoldEdgesOff()
    features.SetFeatureAngle(28)
    features.Update()
    out = vtk.vtkPolyData()
    out.DeepCopy(features.GetOutput())
    return out


def render_bem800_3d_views(all_parts: list, parts_map: dict, out_dir: Path) -> dict[str, str]:
    """Render isometric, semi-transparent-head cutaway, and B-F/B-S saddle detail PNGs."""
    from build123d import Location
    import vtk

    out_dir.mkdir(parents=True, exist_ok=True)

    def _color_for(label: str) -> tuple[float, float, float]:
        if label.startswith("shell") and not label.startswith("shell_nozzle"):
            return (0.64, 0.72, 0.80)
        if label.startswith("elliptical_head"):
            return (0.56, 0.67, 0.79)
        if label.startswith(("channel_", "main_flange")):
            return (0.70, 0.75, 0.80)
        if label.startswith("gasket_"):
            return (0.28, 0.30, 0.33)
        if label.startswith("bolt_"):
            return (0.36, 0.38, 0.42)
        if label.startswith("tube_sheet"):
            return (0.82, 0.68, 0.45)
        if label.startswith("tube_"):
            return (0.78, 0.52, 0.34)
        if label.startswith("baffle_"):
            return (0.86, 0.78, 0.52)
        if label.startswith("sealstrip_"):
            return (0.32, 0.59, 0.62)
        if label.startswith("spacer_"):
            return (0.58, 0.62, 0.66)
        if label.startswith("tie_rod_"):
            return (0.42, 0.45, 0.49)
        if label.startswith("pass_divider"):
            return (0.82, 0.32, 0.26)
        if label.startswith("saddle_"):
            return (0.42, 0.46, 0.52)
        return (0.55, 0.64, 0.72)

    def _instance_key(pt) -> tuple | None:
        lbl = pt.label
        if lbl.startswith("tube_") and lbl.removeprefix("tube_").isdigit():
            return ("tube",)
        if lbl.startswith("baffle_"):
            return ("baffle", int(lbl.split("_")[1]) % 2)
        if lbl.startswith("spacer_"):
            bb = pt.bounding_box()
            return ("spacer", round(bb.max.Z - bb.min.Z, 1))
        if lbl.startswith("bolt_front_"):
            return ("bolt_front",)
        if lbl.startswith("bolt_rear_"):
            return ("bolt_rear",)
        return None

    def _make_surf_actor(poly, color: tuple[float, float, float], opacity: float = 1.0, pos=(0.0, 0.0, 0.0)):
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(poly)
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        prop = actor.GetProperty()
        prop.SetColor(*color)
        prop.SetAmbient(0.34)
        prop.SetDiffuse(0.62)
        prop.SetSpecular(0.18)
        prop.SetSpecularPower(24)
        prop.SetInterpolationToPhong()
        if opacity < 1.0:
            prop.SetOpacity(opacity)
        actor.SetPosition(*pos)
        return actor

    def _make_edge_actor(edge_poly, pos=(0.0, 0.0, 0.0)):
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(edge_poly)
        mapper.ScalarVisibilityOff()
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        prop = actor.GetProperty()
        prop.SetColor(0.16, 0.18, 0.20)
        prop.SetLineWidth(1.6)
        prop.LightingOff()
        actor.SetPosition(*pos)
        return actor

    def _render_group(
        parts_to_draw: list,
        path: Path,
        cam_dir: tuple[float, float, float],
        up: tuple[float, float, float],
        size: tuple[int, int],
        tess_tol: float = 1.5,
        scale_factor: float | None = None,
        opacity_map: dict[str, float] | None = None,
    ) -> None:
        renderer = vtk.vtkRenderer()
        renderer.SetBackground(0.97, 0.975, 0.985)
        renderer.SetAutomaticLightCreation(False)
        renderer.SetUseDepthPeeling(1 if opacity_map else 0)
        if opacity_map:
            renderer.SetMaximumNumberOfPeels(8)
            renderer.SetOcclusionRatio(0.05)

        master_cache: dict[tuple, tuple[Any, Any, tuple[float, float, float]]] = {}
        min_x = min_y = min_z = float("inf")
        max_x = max_y = max_z = float("-inf")
        for pt in parts_to_draw:
            bb = pt.bounding_box()
            min_x, max_x = min(min_x, bb.min.X), max(max_x, bb.max.X)
            min_y, max_y = min(min_y, bb.min.Y), max(max_y, bb.max.Y)
            min_z, max_z = min(min_z, bb.min.Z), max(max_z, bb.max.Z)

            key = _instance_key(pt)
            need_edges = not pt.label.startswith(("tube_", "spacer_"))
            alpha = (opacity_map or {}).get(pt.label, 1.0)

            if key is not None:
                if key not in master_cache:
                    pt_tol = max(tess_tol, 3.5) if key[0] == "tube" else tess_tol
                    pt_ang = 0.45 if key[0] == "tube" else 0.25
                    poly = _solid_polydata(pt, tolerance=pt_tol, angular_tolerance=pt_ang)
                    epoly = _feature_edges_poly(poly) if need_edges else None
                    master_cache[key] = (poly, epoly, (bb.min.X, bb.min.Y, bb.min.Z))
                poly, epoly, base_min = master_cache[key]
                pos = (bb.min.X - base_min[0], bb.min.Y - base_min[1], bb.min.Z - base_min[2])
            else:
                poly = _solid_polydata(pt, tolerance=tess_tol, angular_tolerance=0.25)
                epoly = _feature_edges_poly(poly) if need_edges else None
                pos = (0.0, 0.0, 0.0)

            renderer.AddActor(_make_surf_actor(poly, _color_for(pt.label), opacity=alpha, pos=pos))
            if epoly is not None and alpha > 0.5:
                renderer.AddActor(_make_edge_actor(epoly, pos=pos))

        cx, cy, cz = 0.5 * (min_x + max_x), 0.5 * (min_y + max_y), 0.5 * (min_z + max_z)
        span = max(max_x - min_x, max_y - min_y, max_z - min_z)
        dist = 2.6 * span
        norm = math.sqrt(sum(v * v for v in cam_dir))
        cam = renderer.GetActiveCamera()
        cam.SetFocalPoint(cx, cy, cz)
        cam.SetPosition(cx + cam_dir[0] / norm * dist, cy + cam_dir[1] / norm * dist, cz + cam_dir[2] / norm * dist)
        cam.SetViewUp(*up)
        cam.SetParallelProjection(True)
        if scale_factor is None:
            scale_factor = 0.32 if size[0] > size[1] * 1.3 else 0.58
        cam.SetParallelScale(scale_factor * span)
        renderer.ResetCameraClippingRange()

        for pos_off, intensity in (((1.5, 2.0, 1.5), 0.85), ((-2.0, 0.8, -1.0), 0.45), ((0.0, -1.5, 1.0), 0.25)):
            light = vtk.vtkLight()
            light.SetLightTypeToSceneLight()
            light.SetPosition(cx + pos_off[0] * span, cy + pos_off[1] * span, cz + pos_off[2] * span)
            light.SetFocalPoint(cx, cy, cz)
            light.SetIntensity(intensity)
            renderer.AddLight(light)

        win = vtk.vtkRenderWindow()
        win.SetOffScreenRendering(1)
        win.SetAlphaBitPlanes(1 if opacity_map else 0)
        win.SetMultiSamples(0)
        win.AddRenderer(renderer)
        win.SetSize(*size)
        win.Render()

        w2i = vtk.vtkWindowToImageFilter()
        w2i.SetInput(win)
        w2i.Update()
        writer = vtk.vtkPNGWriter()
        writer.SetFileName(str(path))
        writer.SetInputConnection(w2i.GetOutputPort())
        writer.Write()

    iso_path = out_dir / "bem800_3d_iso.png"
    exterior = [pt for pt in all_parts if not (
        (pt.label.startswith("tube_") and pt.label[5:].isdigit())
        or pt.label.startswith(("baffle_", "tie_rod_", "spacer_", "pass_divider", "dummy_", "sealstrip_", "locknut_"))
    )]
    assert {"tube_sheet_front","tube_sheet_rear"} <= {pt.label for pt in exterior}
    _render_group(exterior, iso_path, (1.4, 0.85, -1.5), (0.0, 1.0, 0.0), (2560, 1440), tess_tol=1.0)

    # Cutaway: omit shell & channels; make elliptical heads translucent (0.22) so extended pass dividers shine through!
    cut_parts = [pt for pt in all_parts if pt.label not in ("shell", "channel_front", "channel_rear")]
    cut_path = out_dir / "bem800_3d_cutaway.png"
    _render_group(
        cut_parts,
        cut_path,
        (1.9, 0.72, -1.12),
        (0.0, 1.0, 0.0),
        (2560, 1440),
        tess_tol=1.0,
        opacity_map={"elliptical_head_front": 0.22, "elliptical_head_rear": 0.22},
    )

    sad0 = parts_map["saddle_0"]
    sad1 = parts_map["saddle_1"]
    dz = sad0.bounding_box().center().Z - sad1.bounding_box().center().Z
    sad1_near = sad1.moved(Location((920.0, 0.0, dz)))
    sad1_near.label = "saddle_1"
    saddle_path = out_dir / "bem800_saddle_detail.png"
    _render_group([sad0, sad1_near], saddle_path, (0.45, 1.15, -1.35), (0.0, 1.0, 0.0), (2100, 1350), tess_tol=0.8, scale_factor=0.38)

    return {
        "iso": str(iso_path),
        "cutaway": str(cut_path),
        "saddle_detail": str(saddle_path),
    }


def generate_bem800_gbt_suite(
    spec_path: Path = DEFAULT_SPEC,
    out_dir: Path = DEFAULT_OUT_DIR,
    *,
    render_3d: bool = True,
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = load_spec(spec_path)
    p = parameters(spec)
    all_parts = build_components(spec)
    parts_map = {pt.label: pt for pt in all_parts}
    part_masses = _compute_part_masses_kg(all_parts)
    mass_kg = sum(part_masses.values())

    sheets = [
        _build_kj_01_00(parts_map, all_parts, part_masses, p, out_dir),
        _build_kj_01_01(parts_map, part_masses, p, out_dir),
        _build_kj_01_02(parts_map, all_parts, part_masses, p, out_dir),
        _build_kj_01_03(parts_map, part_masses, p, out_dir),
    ]
    renders_3d = render_bem800_3d_views(all_parts, parts_map, out_dir) if render_3d else {}
    summary = {
        "model": "BEM800-0.4/0.3-155-5.2/25-4I",
        "component_count": len(all_parts),
        "steel_mass_kg": round(mass_kg, 2),
        "bom_sum_kg": sheets[0]["bom_sum_kg"],
        "total_a0_equivalent": 2.5,
        "sheets": sheets,
        "renders_3d": renders_3d,
    }
    (out_dir / "gbt_suite_manifest.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary


def main() -> None:
    res = generate_bem800_gbt_suite()
    print(
        f"Generated 4 GB/T sheets ({res['total_a0_equivalent']} A0 eq.), "
        f"parts={res['component_count']}, cad_mass={res['steel_mass_kg']} kg, bom_sum={res['bom_sum_kg']} kg"
    )
    for s in res["sheets"]:
        print(f"  - {s['sheet']} ({s['size']}): {s['dxf']}")


if __name__ == "__main__":
    main()
