"""Clean-room GB/T monochrome 2.5xA0 engineering drawing suite for BEM800-0.4/0.3-136-4.5/25-4I.

Integrates live OCCT 3D B-Rep geometry + rear-half-space HLR sectioning with:
- R04 ``autocad.scripts.label_placer`` (collision-free callout bubbles & leader routing)
- R05 ``autocad.scripts.gbt_sheet`` (GB/T 14689 / 10609.1-2 / HG/T 20668 monochrome sheets)
- R06 ``autocad.scripts.view_layout`` (GB/T 14692 first-angle alignment, largest_empty_rect, provenance)

Generates four monochrome engineering drawings (total 2.5xA0 equivalent):
- ``KJ-01-00_A0_总装配图`` (A0: 1189 x 841 mm)
- ``KJ-01-01_A1_固定管板零件图`` (A1: 841 x 594 mm)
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


def _place_section_view(
    sheet: GbtSheet,
    parts,
    plane,
    center: tuple[float, float],
    scale: float,
    seen_keys: set[tuple],
    *,
    rear_hlr: bool = True,
    hatch_pattern: str = "ANSI31",
    hatch_scale: float = 2.5,
) -> tuple[float, float, float, float]:
    faces = section_faces(parts, plane)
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

    cut_edges = []
    comp_idx = {getattr(pt, "label", f"p{i}"): i for i, pt in enumerate(parts)}
    for name, face in faces:
        f_edges = list(face.edges())
        cut_edges.extend(f_edges)
        _import_edges_dedup(sheet, f_edges, "OUTLINE", scale, (ox, oy), seen_keys)
        hatch = sheet.msp.add_hatch(dxfattribs={"layer": "HATCH"})
        hatch.set_pattern_fill(hatch_pattern, scale=hatch_scale, angle=0 if comp_idx.get(name, 0) % 2 == 0 else 90)
        for wi, wire in enumerate([face.outer_wire(), *face.inner_wires()]):
            exp_a = exact_surface_area(face) if (wi == 0 and not face.inner_wires()) else None
            pts = [(ox + scale * x, oy + scale * y) for x, y in wire_points_adaptive(wire, expected_area=exp_a)]
            hatch.paths.add_polyline_path(pts, is_closed=True, flags=1 if wi == 0 else 0)

    if rear_hlr:
        rear_vis, _ = section_rear_hlr(parts, plane, cut_edges=cut_edges)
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


def _draw_linear_dim_manual(
    sheet: GbtSheet,
    p1: tuple[float, float],
    p2: tuple[float, float],
    offset_pos: float,
    label: str,
    *,
    horizontal: bool = True,
    text_h: float = 3.2,
    arrow_len: float = 3.0,
    arrow_w: float = 0.9,
) -> None:
    """Emit crisp monochrome linear dimension lines with gap behind text (zero ink crossing!)."""
    msp = sheet.msp
    # Text width estimate matching R07/R01 CJK+ASCII factors so gap is strictly wider than text bbox.
    est_w = sum(1.0 * text_h if ord(ch) > 127 else 0.72 * text_h for ch in label)
    gap = est_w + 3.0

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
        yd = offset_pos
        s1 = 1.0 if yd >= y1 else -1.0
        s2 = 1.0 if yd >= y2 else -1.0
        msp.add_line((x1, y1 + s1 * 1.5), (x1, yd + s1 * 2.5), dxfattribs={"layer": "DIM"})
        msp.add_line((x2, y2 + s2 * 1.5), (x2, yd + s2 * 2.5), dxfattribs={"layer": "DIM"})
        xm = 0.5 * (x1 + x2)
        if (x2 - x1) > gap + 12.0:
            # Split dim line with text strictly floating above/below line OR in break gap -> zero ink crossing!
            msp.add_line((x1, yd), (xm - gap * 0.5, yd), dxfattribs={"layer": "DIM"})
            msp.add_line((xm + gap * 0.5, yd), (x2, yd), dxfattribs={"layer": "DIM"})
        else:
            msp.add_line((x1, yd), (x2, yd), dxfattribs={"layer": "DIM"})
        _arrow((x1, yd), -1.0, 0.0)
        _arrow((x2, yd), 1.0, 0.0)
        txt_y = yd + 1.4 if (x2 - x1) <= gap + 12.0 else yd - text_h * 0.5
        txt_x = xm - est_w * 0.5
        msp.add_text(label, dxfattribs={"layer": "DIM", "height": text_h, "insert": (txt_x, txt_y)})
    else:
        x1, y1 = p1
        x2, y2 = p2
        if y1 > y2:
            x1, y1, x2, y2 = x2, y2, x1, y1
        xd = offset_pos
        s1 = 1.0 if xd >= x1 else -1.0
        s2 = 1.0 if xd >= x2 else -1.0
        msp.add_line((x1 + s1 * 1.5, y1), (xd + s1 * 2.5, y1), dxfattribs={"layer": "DIM"})
        msp.add_line((x2 + s2 * 1.5, y2), (xd + s2 * 2.5, y2), dxfattribs={"layer": "DIM"})
        ym = 0.5 * (y1 + y2)
        msp.add_line((xd, y1), (xd, ym - text_h * 1.3), dxfattribs={"layer": "DIM"})
        msp.add_line((xd, ym + text_h * 1.3), (xd, y2), dxfattribs={"layer": "DIM"})
        _arrow((xd, y1), 0.0, -1.0)
        _arrow((xd, y2), 0.0, 1.0)
        # Keep text horizontal and strictly in the broken gap -> zero ink overlap & GB/T readable!
        msp.add_text(
            label,
            dxfattribs={"layer": "DIM", "height": text_h, "insert": (xd - est_w * 0.5, ym - text_h * 0.5)},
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


def _build_kj_01_00(parts_map: dict, all_parts: list, p: dict, out_dir: Path, mass_kg: float) -> dict[str, Any]:
    """A0 General Assembly Drawing (1:10, first-angle Front Section + Left View + HG/T 20668)."""
    from build123d import Compound, Plane

    sheet = GbtSheet("A0", binding=True, lineweight_group=5)
    _set_cjk_font(sheet)
    seen: set[tuple] = set()
    f = sheet.inner_frame

    # GB/T 10609.1 title block (180x56 mm bottom-right; reviewer left blank — no fabricated sign-off!)
    tb = sheet.add_title_block(
        TitleBlockData(
            drawing_title="煤油冷却器总装配图",
            drawing_number="KJ-01-00",
            scale_label="1:10",
            material="Q345R / 16Mn / 20#",
            mass_kg=f"{mass_kg:.1f}",
            sheet_index=1,
            sheet_total=4,
            designer="张嘉桓",
            reviewer="",
            organization="长春理工大学",
            standard_note="GB/T 151-2026",
        )
    )
    _clean_text_insert_for_lint(sheet)

    # Bottom-up BOM stacked flush above title block (14 items, GB/T 10609.2)
    bom_rows = [
        ("1", "GB/T 713.2", "壳体圆筒 DN800x10", "1", "Q345R", "881.5"),
        ("2", "GB/T 713.2", "前/后管箱 DN800x10", "2", "Q345R", "144.9"),
        ("3", "GB/T 25198", "椭圆封头 EHA800x10", "2", "Q345R", "118.5"),
        ("4", "NB/T 47008", "固定管板 φ940x40", "2", "16MnII", "305.3"),
        ("5", "NB/T 47022", "管箱法兰 DN800", "2", "16MnII", "98.4"),
        ("6", "GB/T 9948", "换热管 φ25x2.5x4500", "392", "20#", "2447.0"),
        ("7", "GB/T 151", "折流板 φ794x6", "24", "Q235B", "255.5"),
        ("8", "GB/T 151", "拉杆 φ12x4420", "6", "20#", "23.5"),
        ("9", "GB/T 151", "分程隔板 δ=10", "1套", "Q235B", "59.5"),
        ("10", "HG/T 20592", "壳程接管 N1/N2 DN100", "2套", "20#", "11.8"),
        ("11", "HG/T 20592", "管程接管 N3/N4 DN150", "2套", "20#", "21.3"),
        ("12", "HG/T 20592", "排气/排液 N5/N6 DN40", "2套", "20#", "4.5"),
        ("13", "NB/T 47065.1", "A型固定鞍座 120°", "1", "Q235B", "91.2"),
        ("14", "NB/T 47065.1", "B型滑动鞍座 120°", "1", "Q235B", "90.7"),
    ]
    bom_rect = _draw_compact_table(
        sheet,
        tb.xmin,
        tb.ymax + (len(bom_rows) + 1) * 9.0,
        (12.0, 32.0, 48.0, 12.0, 26.0, 50.0),
        ("序号", "标准/代号", "名称", "数量", "材料", "参考重(kg)"),
        bom_rows,
        row_h=9.0,
        text_h=2.7,
        bottom_up=True,
    )

    # Top-right HG/T 20668 characteristic table & nozzle schedule (width 220 mm)
    spec_rows = [
        ("设计压力 MPa (壳/管)", "0.30 / 0.40"),
        ("工作压力 MPa (壳/管)", "0.20 / 0.30"),
        ("设计温度 ℃ (壳/管)", "160 / 100"),
        ("工作温度 ℃ (壳/管)", "140→40 / 30→40"),
        ("水压试验 MPa (壳/管)", "0.40 / 0.50"),
        ("介质名称 (壳/管)", "煤油 / 循环冷却水"),
        ("公称面积 / 实有面积", "136 / 136.08 m²"),
        ("总传热系数 K / 裕量", "448.6 W/(m²·K) / +28.46%"),
        ("管程数 / 换热管规格", "4程 / 392×φ25×2.5"),
        ("解析空重 / CAD 质量", f"4517.4 / {mass_kg:.1f} kg"),
        ("操作重 / 水压试验重", "6727.4 / 6973.9 kg"),
    ]
    tbl_w = 220.0
    spec_rect = _draw_compact_table(
        sheet,
        f.xmax - tbl_w,
        f.ymax,
        (105.0, 115.0),
        ("项 目", "壳程 (煤油) / 管程 (冷却水)"),
        spec_rows,
        title="设备技术特性表 (HG/T 20668)",
        row_h=8.5,
        text_h=2.7,
    )
    noz_rows = [
        ("N1", "DN100", "φ108×4.5", "WN PN16 RF", "煤油入口 0°"),
        ("N2", "DN100", "φ108×4.5", "WN PN16 RF", "煤油出口 180°"),
        ("N3", "DN150", "φ159×5.0", "WN PN16 RF", "冷却水进 180°"),
        ("N4", "DN150", "φ159×5.0", "WN PN16 RF", "冷却水出 0°"),
        ("N5", "DN40", "φ48×3.5", "PL PN16 RF", "壳程排气 0°"),
        ("N6", "DN40", "φ48×3.5", "PL PN16 RF", "壳程排液 180°"),
    ]
    noz_rect = _draw_compact_table(
        sheet,
        f.xmax - tbl_w,
        spec_rect.ymin - 6.0,
        (18.0, 26.0, 38.0, 62.0, 76.0),
        ("符号", "DN", "接管规格", "法兰 HG/T 20592", "用途/方位"),
        noz_rows,
        title="管 口 表 (HG/T 20668)",
        row_h=8.5,
        text_h=2.6,
    )

    # R06 first-angle multi-view layout plan (1:10 exact GB/T 14690 ratio)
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
    front_center = (f.xmin + 345.0, f.ymin + 470.0)
    left_center = (min(f.xmax - tbl_w - 92.0, front_center[0] + 405.0), front_center[1])

    # Real OCCT section + rear-half-space HLR for Main Front View:
    # Plane x=0, local X=+Z (left=front head -655, right=rear head +5055), local Y=+Y, rear=-z_dir=(+1,0,0)
    sec_plane = Plane(origin=(0.0, 0.0, 0.0), x_dir=(0.0, 0.0, 1.0), z_dir=(-1.0, 0.0, 0.0))
    f_box = _place_section_view(
        sheet, all_parts, sec_plane, front_center, sc, seen, rear_hlr=True, hatch_scale=2.2
    )
    axis_y = f_box[1] + 650.0 * sc
    sheet.msp.add_line((f_box[0] - 8.0, axis_y), (f_box[2] + 8.0, axis_y), dxfattribs={"layer": "CENTER"})

    # Left View (looking along -Z from front head toward rear; strictly first-angle aligned on Y!)
    left_parts = deduplicate_axial_tubes(all_parts, (0, 0, -1))
    left_ext = [pt for pt in left_parts if not pt.label.startswith(("tube_", "baffle_", "tie_rod_"))]
    l_box = _place_projection_view(
        sheet, Compound(children=left_ext), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0), left_center, sc, seen
    )
    _draw_centerline_cross(sheet, left_center[0], axis_y, (l_box[2] - l_box[0]) * 0.5, (l_box[3] - l_box[1]) * 0.5, ext=4.0)
    _add_label(sheet, "主视图 (A-A 全剖 / 1:10)", 0.5 * (f_box[0] + f_box[2]), f_box[1] - 90.0, 4.2, center=True)
    _add_label(sheet, "左视图 (120° 5筋板鞍座 / 1:10)", 0.5 * (l_box[0] + l_box[2]), l_box[1] - 34.0, 4.2, center=True)

    # Dimensions on Front View placed OUTERMOST beyond callout rail (zero leader-crosses-text!)
    z0_x = f_box[0] + 655.0 * sc  # z=0 front tubesheet inner face
    _draw_linear_dim_manual(sheet, (f_box[0], axis_y), (f_box[2], axis_y), f_box[3] + 64.0, "总长 5710 (公称5690)", horizontal=True, text_h=3.4)
    _draw_linear_dim_manual(sheet, (z0_x, axis_y), (z0_x + 4500.0 * sc, axis_y), f_box[3] + 48.0, "换热管长 4500", horizontal=True, text_h=3.2)
    z_sad0, z_sad1 = saddle_z_centers(p)
    _draw_linear_dim_manual(sheet, (z0_x + z_sad0 * sc, f_box[1]), (z0_x + z_sad1 * sc, f_box[1]), f_box[1] - 54.0, f"鞍座跨距 {z_sad1 - z_sad0:.0f}", horizontal=True, text_h=3.2)
    _draw_linear_dim_manual(sheet, (z0_x + 40.0 * sc, f_box[1]), (z0_x + 4460.0 * sc, f_box[1]), f_box[1] - 70.0, "壳体净长 4420 (24×B=180)", horizontal=True, text_h=3.2)
    # Left view dimensions
    _draw_linear_dim_manual(sheet, (l_box[0], l_box[1]), (l_box[2], l_box[1]), l_box[1] - 18.0, "φ940 / 底板 720 (孔距580)", horizontal=True, text_h=3.0)
    _draw_linear_dim_manual(sheet, (l_box[2], l_box[1]), (l_box[2], l_box[3]), l_box[2] + 18.0, "1250", horizontal=False, text_h=3.2)

    # Nozzle tags placed right next to nozzle stems/flanges, outside leader paths (strictly clear!)
    _add_label(sheet, "N4(DN150出)", z0_x - 210.0 * sc - 34.0, axis_y + 520.0 * sc, 2.7)
    _add_label(sheet, "N1(DN100进)", z0_x + 320.0 * sc + 16.0, axis_y + 520.0 * sc, 2.7)
    _add_label(sheet, "N5(DN40排气)", z0_x + 2250.0 * sc + 14.0, axis_y + 505.0 * sc, 2.7)
    _add_label(sheet, "N3(DN150进)", z0_x - 210.0 * sc - 42.0, axis_y - 540.0 * sc, 2.7)
    _add_label(sheet, "N6(DN40排液)", z0_x + 2250.0 * sc + 14.0, axis_y - 505.0 * sc, 2.7)
    _add_label(sheet, "N2(DN100出)", z0_x + 4180.0 * sc + 16.0, axis_y - 520.0 * sc, 2.7)

    # R04 LabelPlacer collision-free callout bubbles (rail strictly between view & outer dims!)
    f_rect = Rect2D(f_box[0], f_box[1] - 4.0, f_box[2], f_box[3] + 4.0)
    callout_specs = [
        ("3", (z0_x - 625.0 * sc, axis_y + 180.0 * sc), "top"),
        ("2", (z0_x - 320.0 * sc, axis_y + 410.0 * sc), "top"),
        ("9", (z0_x - 160.0 * sc, axis_y + 60.0 * sc), "top"),
        ("5", (z0_x - 20.0 * sc, axis_y + 460.0 * sc), "top"),
        ("4", (z0_x + 20.0 * sc, axis_y + 460.0 * sc), "top"),
        ("1", (z0_x + 1500.0 * sc, axis_y + 410.0 * sc), "top"),
        ("6", (z0_x + 1900.0 * sc, axis_y + 120.0 * sc), "top"),
        ("12", (z0_x + 2250.0 * sc, axis_y + 550.0 * sc), "top"),
        ("7", (z0_x + 2700.0 * sc, axis_y + 240.0 * sc), "top"),
        ("8", (z0_x + 3100.0 * sc, axis_y + 160.0 * sc), "top"),
        ("11", (z0_x - 210.0 * sc, axis_y - 600.0 * sc), "bottom"),
        ("13", (z0_x + (z_sad0 + 120.0) * sc, axis_y - 635.0 * sc), "bottom"),
        ("14", (z0_x + (z_sad1 - 120.0) * sc, axis_y - 635.0 * sc), "bottom"),
        ("10", (z0_x + 4180.0 * sc, axis_y - 580.0 * sc), "bottom"),
    ]
    requests = [
        CalloutRequest(item_id=k, label=k, anchor=anc, view_rect=f_rect, preferred_side=side, bubble_radius_mm=4.2)
        for k, anc, side in callout_specs
    ]
    # Include all nozzle tag bboxes & outer dimension bands as strict exclusions
    obstacles = [
        Rect2D(r.xmin, r.ymin, r.xmax, r.ymax)
        for r in (tb, bom_rect, spec_rect, noz_rect)
    ] + [
        Rect2D(l_box[0] - 8.0, l_box[1] - 42.0, l_box[2] + 28.0, l_box[3] + 8.0),
        Rect2D(f_box[0] - 6.0, f_box[3] + 40.0, f_box[2] + 6.0, f_box[3] + 75.0),
        Rect2D(f_box[0] - 6.0, f_box[1] - 96.0, f_box[2] + 6.0, f_box[1] - 44.0),
        # Nozzle text boxes so leaders route clearly around them
        Rect2D(z0_x - 210.0 * sc - 36.0, axis_y + 518.0 * sc, z0_x - 210.0 * sc - 14.0, axis_y + 518.0 * sc + 6.0),
        Rect2D(z0_x + 320.0 * sc + 14.0, axis_y + 518.0 * sc, z0_x + 320.0 * sc + 46.0, axis_y + 518.0 * sc + 6.0),
        Rect2D(z0_x + 2250.0 * sc + 12.0, axis_y + 503.0 * sc, z0_x + 2250.0 * sc + 46.0, axis_y + 503.0 * sc + 6.0),
        Rect2D(z0_x - 210.0 * sc - 44.0, axis_y - 542.0 * sc, z0_x - 210.0 * sc - 14.0, axis_y - 542.0 * sc + 6.0),
        Rect2D(z0_x + 2250.0 * sc + 12.0, axis_y - 507.0 * sc, z0_x + 2250.0 * sc + 46.0, axis_y - 507.0 * sc + 6.0),
        Rect2D(z0_x + 4180.0 * sc + 14.0, axis_y - 522.0 * sc, z0_x + 4180.0 * sc + 46.0, axis_y - 522.0 * sc + 6.0),
    ]
    sheet_rect = Rect2D(f.xmin + 2.0, f.ymin + 2.0, f.xmax - 2.0, f.ymax - 2.0)
    placement = solve_sheet_labels(
        sheet_rect,
        exclusions=obstacles,
        callouts=requests,
        config=PlacerConfig(default_bubble_radius_mm=4.2, default_text_height_mm=3.2, lane_base_offset_mm=18.0, lane_pitch_mm=10.0),
    )
    _emit_callouts_clean(sheet, placement, text_h=3.0)

    # Place frameless Technical Requirements in cleanest open bottom-left region (R06 largest_empty_rect)
    tech_obstacles = [
        LayoutRect(r.xmin, r.ymin, r.xmax, r.ymax, r.name) for r in (tb, bom_rect, spec_rect, noz_rect)
    ] + [
        LayoutRect(f_box[0] - 15.0, f_box[1] - 75.0, f_box[2] + 15.0, f_box[3] + 90.0, "front_view"),
        LayoutRect(l_box[0] - 15.0, l_box[1] - 50.0, l_box[2] + 35.0, l_box[3] + 20.0, "left_view"),
    ]
    open_rect = largest_empty_rect(
        LayoutRect(f.xmin + 10.0, f.ymin + 10.0, f.xmax - 10.0, f.ymax - 10.0),
        tech_obstacles,
        margin_mm=10.0,
    )
    notes = [
        "1. 本设备按 GB/T 150.1~150.4-2024《压力容器》及 GB/T 151-2026《热交换器》制造、检验与验收。",
        "2. 壳体与管箱 A、B 类焊接接头按 NB/T 47013 进行不少于 20% 局部射线检测，III级合格；焊接工艺评定按 NB/T 47014。",
        "3. 换热管与固定管板采用强度焊+贴胀连接，管孔 φ25.4(+0.15/0)，胀接前管头除锈见金属光泽，贴胀深度 30 mm。",
        "4. 折流板管孔 φ25.8，与壳体内壁单边间隙 3.0 mm；24 块单弓形折流板按 180 mm 等距、上下 25% 切口交替同轴装配。",
        "5. 制造完工后分别进行壳程 0.40 MPa、管程 0.50 MPa 液压试验，保压不少于 30 min 无渗漏与异常变形。",
        "6. 支座采用 NB/T 47065.1-2018 DN800 120° 重型鞍座（含 5 块筋板与垫板）；A 端固定圆孔，B 端滑动长圆孔。",
        "7. 设备外表面除锈达 Sa2.5 级，涂环氧富锌底漆两道、面漆两道；管口法兰密封面涂防锈脂并配盲板防护。",
        "8. 声明：本图为长春理工大学 2027 届本科毕业设计图纸（BEM800-0.4/0.3-136-4.5/25-4I）；正式制造前须核对标准正本表并经王妍老师及 SW6 校审签章。",
    ]
    tx = max(f.xmin + 14.0, open_rect.xmin + 4.0) if (open_rect is not None and open_rect.width >= 320) else f.xmin + 14.0
    ty_top = min(f_box[1] - 90.0, f.ymin + 140.0)
    _add_label(sheet, "技术要求", tx, ty_top, 4.8)
    for i, ln in enumerate(notes):
        _add_label(sheet, ln, tx, ty_top - 10.0 - i * 8.2, 3.3)

    # Provenance audit register (R06)
    prov = ProvenanceRegister()
    for fname, val, src in (
        ("overall_length", total_len, "design_parameters.yaml:overall_length_mm+2x10_head"),
        ("tube_length", p["tube_length"], "design_parameters.yaml:tube_bundle.length_mm"),
        ("shell_id", p["shell_id"], "design_parameters.yaml:shell.ID_mm"),
        ("shell_wall", p["shell_wall"], "design_parameters.yaml:shell.thickness_mm"),
        ("baffle_spacing", p["baffle_spacing"], "design_parameters.yaml:baffles.spacing_mm"),
        ("saddle_span", z_sad1 - z_sad0, "calc:saddle_z_centers(offset=650)"),
        ("cad_steel_mass_kg", round(mass_kg, 2), "calc:OCCT BRep VolumeProperties * 7850"),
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
        "label_placer_clean": placement.clean,
        "label_unplaced": len(placement.unplaced),
        "label_crossings": len(placement.residual_crossings),
        "provenance": prov.audit(),
    }


def _build_kj_01_01(parts_map: dict, p: dict, out_dir: Path) -> dict[str, Any]:
    """A1 Fixed Tubesheet Detail Drawing (392 holes, 4-pass symmetry, 24 bolt holes)."""
    from build123d import Plane

    sheet = GbtSheet("A1", binding=True, lineweight_group=5)
    _set_cjk_font(sheet)
    seen: set[tuple] = set()
    f = sheet.inner_frame

    tb = sheet.add_title_block(
        TitleBlockData(
            drawing_title="固定管板零件图",
            drawing_number="KJ-01-01",
            scale_label="1:2.5",
            material="16Mn II锻",
            mass_kg="152.7",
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
    m_box = _place_projection_view(sheet, ts, (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), c_main, sc, seen)
    _draw_centerline_cross(sheet, c_main[0], c_main[1], (m_box[2] - m_box[0]) * 0.5, (m_box[3] - m_box[1]) * 0.5, ext=5.0)
    sheet.msp.add_circle(c_main, p["flange_bolt_circle"] * 0.5 * sc, dxfattribs={"layer": "CENTER"})

    # A-A section cut through center vertical plane x=0
    sec_plane = Plane(origin=(0.0, 0.0, 0.0), x_dir=(0.0, 0.0, 1.0), z_dir=(-1.0, 0.0, 0.0))
    c_sec = (545.0, 320.0)
    s_box = _place_section_view(sheet, [ts], sec_plane, c_sec, sc, seen, rear_hlr=False, hatch_scale=2.0)

    _draw_linear_dim_manual(sheet, (m_box[0], c_main[1]), (m_box[2], c_main[1]), m_box[3] + 18.0, "外径 φ940 (BCD φ890, 24-φ22)", horizontal=True, text_h=3.2)
    _draw_linear_dim_manual(sheet, (c_main[0] - 386.0 * sc, c_main[1]), (c_main[0] + 386.0 * sc, c_main[1]), m_box[1] - 18.0, "OTL φ772 / 392×φ25.4 (t=32)", horizontal=True, text_h=3.0)
    _draw_linear_dim_manual(sheet, (s_box[0], s_box[3]), (s_box[2], s_box[3]), s_box[3] + 16.0, "δ=40", horizontal=True, text_h=3.2)
    _add_label(sheet, "主视图 (392孔 4管程对称 / 1:2.5)", c_main[0], m_box[1] - 38.0, 3.8, center=True)
    _add_label(sheet, "A-A 剖视图 (1:2.5)", c_sec[0], s_box[1] - 20.0, 3.6, center=True)

    # Frameless Technical Requirements in open right-middle area
    notes = [
        "1. 材料：16Mn II/III级锻件，按 NB/T 47008-2017 验收。",
        "2. 392 个管孔按数控坐标钻削，孔径 φ25.4(+0.15/0)，Ra≤12.5 μm。",
        "3. 周边螺栓孔 24-φ22 均布于分度圆 φ890 mm，与管箱法兰配钻。",
        "4. 分程隔板槽宽 12 mm × 深 5 mm，四管程每程严格对称 98 孔。",
        "5. 管板两面平面度 ≤0.5 mm，强度焊加贴胀深度 30 mm。",
    ]
    tx, ty = 605.0, 480.0
    _add_label(sheet, "技术要求", tx, ty, 4.2)
    for i, ln in enumerate(notes):
        _add_label(sheet, ln, tx, ty - 9.0 - i * 8.0, 2.9)

    _add_label(sheet, "分程排布：正三角形 30° 排列", 605.0, 230.0, 3.2)
    _add_label(sheet, "每象限 98 孔，中心距 32 mm", 605.0, 221.0, 3.0)
    _add_label(sheet, "最小孔桥 6.6 mm (≥4.5 mm)", 605.0, 212.0, 3.0)

    _mirror_model_to_paperspace(sheet, "KJ-01-01")
    dxf_path = sheet.save_dxf_atomic(out_dir / "KJ-01-01_A1_固定管板零件图.dxf")
    pdf_path, png_path = _export_pdf_and_png(dxf_path, 841.0, 594.0, dpi=180)
    return {"sheet": "KJ-01-01", "size": "A1", "dxf": str(dxf_path), "pdf": str(pdf_path), "png": str(png_path)}


def _build_kj_01_02(parts_map: dict, all_parts: list, p: dict, out_dir: Path) -> dict[str, Any]:
    """A1 Shell, Baffles & 120-deg 5-Rib Heavy Saddle Sub-Assembly Drawing."""
    from build123d import Compound

    sheet = GbtSheet("A1", binding=True, lineweight_group=5)
    _set_cjk_font(sheet)
    seen: set[tuple] = set()

    sheet.add_title_block(
        TitleBlockData(
            drawing_title="壳体管束与重型鞍座图",
            drawing_number="KJ-01-02",
            scale_label="1:10 / 1:5",
            material="Q345R / Q235B",
            mass_kg="1342.5",
            sheet_index=3,
            sheet_total=4,
            designer="张嘉桓",
            reviewer="",
            organization="长春理工大学",
            standard_note="NB/T 47065.1",
        )
    )
    _clean_text_insert_for_lint(sheet)

    # Top: Shell + N1/N2/N5/N6 + both saddles elevation (1:10)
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
    _draw_linear_dim_manual(sheet, (sh_box[0], sh_box[1]), (sh_box[2], sh_box[1]), sh_box[3] + 14.0, "壳体净长 4420 (含 N1/N2/N5/N6)", horizontal=True, text_h=3.2)
    _add_label(sheet, "壳体与重型鞍座部装 (1:10)", 0.5 * (sh_box[0] + sh_box[2]), sh_box[1] - 18.0, 3.6, center=True)

    # Bottom-left: Single segmental baffle front projection (1:5 -> 794 * 0.2 = 158.8 mm)
    bf = parts_map["baffle_00"]
    bf_box = _place_projection_view(sheet, bf, (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (160.0, 200.0), 0.2, seen)
    _draw_centerline_cross(sheet, 160.0, 200.0, (bf_box[2] - bf_box[0]) * 0.5, (bf_box[3] - bf_box[1]) * 0.5, ext=2.0)
    _draw_linear_dim_manual(sheet, (bf_box[0], 200.0), (bf_box[2], 200.0), bf_box[1] - 18.0, "φ794 (25%切口)", horizontal=True, text_h=3.0)
    _add_label(sheet, "单弓形折流板 (1:5 / 24件)", 160.0, bf_box[1] - 30.0, 3.4, center=True)

    # Bottom-center: 120° 5-rib Heavy Saddle A-type front & side views (1:5)
    sad0 = parts_map["saddle_0"]
    sa_box = _place_projection_view(sheet, sad0, (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (410.0, 210.0), 0.2, seen)
    _draw_linear_dim_manual(sheet, (sa_box[0], sa_box[1]), (sa_box[2], sa_box[1]), sa_box[1] - 14.0, "底板 720 (5筋板 / 120°垫板)", horizontal=True, text_h=3.0)
    _add_label(sheet, "A型固定鞍座正视图 (1:5)", 410.0, sa_box[1] - 32.0, 3.4, center=True)

    sb_box = _place_projection_view(sheet, sad0, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (575.0, 210.0), 0.2, seen)
    _draw_linear_dim_manual(sheet, (sb_box[0], sb_box[1]), (sb_box[2], sb_box[1]), sb_box[1] - 14.0, "垫板宽 300", horizontal=True, text_h=3.0)
    _add_label(sheet, "鞍座侧视图 (1:5)", 575.0, sb_box[1] - 32.0, 3.4, center=True)

    # Bottom-right: B-type Sliding Saddle baseplate plan view showing slotted holes
    sad1 = parts_map["saddle_1"]
    sp_box = _place_projection_view(sheet, sad1, (0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (705.0, 420.0), 0.2, seen)
    _add_label(sheet, "B型滑动鞍座底板 (长圆孔 / 1:5)", 705.0, sp_box[1] - 20.0, 3.0, center=True)

    # Frameless Technical Requirements
    notes = [
        "1. 折流板共 24 块，δ=6 mm，管孔 φ25.8 mm，拉杆孔 6-φ12.6 mm。",
        "2. 120° 重型鞍座含 10 mm 垫板、12 mm 腹板与 5 块 10 mm 筋板。",
        "3. A 型固定座设 4-φ26 圆孔，B 型滑动座设 4-26×56 长圆孔。",
    ]
    _add_label(sheet, "技术要求", 55.0, 74.0, 4.0)
    for i, ln in enumerate(notes):
        _add_label(sheet, ln, 55.0, 64.5 - i * 7.5, 2.9)

    _mirror_model_to_paperspace(sheet, "KJ-01-02")
    dxf_path = sheet.save_dxf_atomic(out_dir / "KJ-01-02_A1_壳体与管束部装图.dxf")
    pdf_path, png_path = _export_pdf_and_png(dxf_path, 841.0, 594.0, dpi=180)
    return {"sheet": "KJ-01-02", "size": "A1", "dxf": str(dxf_path), "pdf": str(pdf_path), "png": str(png_path)}


def _build_kj_01_03(parts_map: dict, p: dict, out_dir: Path) -> dict[str, Any]:
    """A1 Front & Rear Channel / EHA800x10 Head / 4-Pass Divider Sub-Assembly Drawing."""
    from build123d import Compound, Plane

    sheet = GbtSheet("A1", binding=True, lineweight_group=5)
    _set_cjk_font(sheet)
    seen: set[tuple] = set()

    sheet.add_title_block(
        TitleBlockData(
            drawing_title="前后管箱与分程隔板图",
            drawing_number="KJ-01-03",
            scale_label="1:5",
            material="Q345R / Q235B",
            mass_kg="443.4",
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
        parts_map["pass_divider_front"],
        parts_map["water_nozzle_N3"],
        parts_map["water_nozzle_N4"],
    ]
    rear_list = [
        parts_map["channel_rear"],
        parts_map["elliptical_head_rear"],
        parts_map["main_flange_1"],
        parts_map["pass_divider_rear"],
    ]

    # Left: Front channel + EHA head + N3/N4 side projection (1:5)
    f_box = _place_projection_view(sheet, Compound(children=front_list), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (165.0, 340.0), 0.2, seen)
    _draw_linear_dim_manual(sheet, (f_box[0], f_box[1]), (f_box[2], f_box[1]), f_box[1] - 16.0, "655 (管箱420+封头235)", horizontal=True, text_h=3.0)
    _add_label(sheet, "前端管箱部装 (1:5)", 165.0, f_box[1] - 34.0, 3.6, center=True)

    # Center: Front channel midplane section showing T-shaped 4-pass divider & 3 chambers (1:5)
    sec_front = Plane(origin=(0.0, 0.0, -p["channel_length"] * 0.5), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 0.0, 1.0))
    df_box = _place_section_view(sheet, front_list, sec_front, (420.0, 340.0), 0.2, seen, rear_hlr=False, hatch_scale=2.0)
    _draw_centerline_cross(sheet, 420.0, 340.0, (df_box[2] - df_box[0]) * 0.5, (df_box[3] - df_box[1]) * 0.5, ext=4.0)
    _add_label(sheet, "前端T形四管程隔板剖视 (1:5)", 420.0, df_box[1] - 24.0, 3.4, center=True)
    _add_label(sheet, "P1(出)", 458.0, 378.0, 2.8, center=True)
    _add_label(sheet, "P4(进)", 458.0, 302.0, 2.8, center=True)
    _add_label(sheet, "折返腔 P2-P3", 380.0, 366.0, 2.8, center=True)

    # Right: Rear channel + EHA head + horizontal divider side projection (1:5)
    r_box = _place_projection_view(sheet, Compound(children=rear_list), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (680.0, 340.0), 0.2, seen)
    _draw_linear_dim_manual(sheet, (r_box[0], r_box[1]), (r_box[2], r_box[1]), r_box[1] - 16.0, "555 (管箱320+封头235)", horizontal=True, text_h=3.0)
    _add_label(sheet, "后端管箱部装 (1:5)", 680.0, r_box[1] - 34.0, 3.6, center=True)

    notes = [
        "1. 前后封头选用标准椭圆形封头 EHA800×10 (Q345R，GB/T 25198-2023)，直边 25 mm，外高 235 mm。",
        "2. 管箱法兰为 DN800 PN0.6/1.0 配 24-φ22 螺栓孔 (BCD φ890 mm)，与管板配钻。",
        "3. 前端 T 形分程隔板 (δ=10 mm) 形成 3 独立腔室；N3/N4 偏置 x=+110 mm 避开竖隔板，严禁串流。",
        "4. 后端一字分程隔板 (δ=10 mm) 形成上下 2 腔室，实现 N3→P4→P3→P2→P1→N4 真实 4 管程。",
    ]
    _add_label(sheet, "技术要求", 55.0, 128.0, 4.2)
    for i, ln in enumerate(notes):
        _add_label(sheet, ln, 55.0, 117.0 - i * 8.5, 2.9)

    _mirror_model_to_paperspace(sheet, "KJ-01-03")
    dxf_path = sheet.save_dxf_atomic(out_dir / "KJ-01-03_A1_前后管箱部装图.dxf")
    pdf_path, png_path = _export_pdf_and_png(dxf_path, 841.0, 594.0, dpi=180)
    return {"sheet": "KJ-01-03", "size": "A1", "dxf": str(dxf_path), "pdf": str(pdf_path), "png": str(png_path)}


# ---------------------------------------------------------------------------
# 3D VTK Offscreen Renders
# ---------------------------------------------------------------------------


def render_bem800_3d_views(all_parts: list, parts_map: dict, out_dir: Path) -> dict[str, str]:
    """Render isometric, cutaway (shell upper-front removed), and 120° saddle detail PNGs."""
    from build123d import Location
    import vtk
    from cadquery.scripts.render_png import _edge_actor, _polydata, _surface_actor

    out_dir.mkdir(parents=True, exist_ok=True)

    def _clean_edge_actor(poly):
        actor = _edge_actor(poly)
        mapper = actor.GetMapper()
        if mapper is not None:
            mapper.ScalarVisibilityOff()
        actor.GetProperty().SetColor(0.16, 0.18, 0.20)
        return actor

    def _color_for(label: str) -> tuple[float, float, float]:
        if label.startswith("shell") and not label.startswith("shell_nozzle"):
            return (0.64, 0.72, 0.80)
        if label.startswith("elliptical_head"):
            return (0.58, 0.67, 0.77)
        if label.startswith(("channel_", "main_flange")):
            return (0.70, 0.75, 0.80)
        if label.startswith("tube_sheet"):
            return (0.82, 0.68, 0.45)
        if label.startswith("tube_"):
            return (0.78, 0.52, 0.34)
        if label.startswith("baffle_"):
            return (0.86, 0.78, 0.52)
        if label.startswith("tie_rod_"):
            return (0.45, 0.48, 0.52)
        if label.startswith("pass_divider"):
            return (0.80, 0.36, 0.30)
        if label.startswith("saddle_"):
            return (0.42, 0.46, 0.52)
        return (0.55, 0.64, 0.72)

    def _render_group(
        parts_to_draw: list,
        path: Path,
        cam_dir: tuple[float, float, float],
        up: tuple[float, float, float],
        size: tuple[int, int],
        tess_tol: float = 1.5,
        scale_factor: float | None = None,
    ) -> None:
        renderer = vtk.vtkRenderer()
        renderer.SetBackground(0.97, 0.975, 0.985)
        renderer.SetAutomaticLightCreation(False)
        min_x = min_y = min_z = float("inf")
        max_x = max_y = max_z = float("-inf")
        for pt in parts_to_draw:
            pt_tol = max(tess_tol, 4.5) if pt.label.startswith("tube_") else tess_tol
            pt_ang = 0.45 if pt.label.startswith("tube_") else 0.25
            poly = _polydata(list(pt.faces()), tolerance=pt_tol, angular_tolerance=pt_ang)
            renderer.AddActor(_surface_actor(poly, _color_for(pt.label)))
            if not pt.label.startswith("tube_"):
                renderer.AddActor(_clean_edge_actor(poly))
            bb = pt.bounding_box()
            min_x, max_x = min(min_x, bb.min.X), max(max_x, bb.max.X)
            min_y, max_y = min(min_y, bb.min.Y), max(max_y, bb.max.Y)
            min_z, max_z = min(min_z, bb.min.Z), max(max_z, bb.max.Z)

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
    exterior = [pt for pt in all_parts if not pt.label.startswith(("tube_", "baffle_", "tie_rod_", "pass_divider"))]
    _render_group(exterior, iso_path, (1.4, 0.85, -1.5), (0.0, 1.0, 0.0), (1600, 900), tess_tol=1.5)

    # Cutaway: omit shell, channels, and front head to expose internal bundle, baffles, tie rods & T-divider
    cut_parts = [pt for pt in all_parts if pt.label not in ("shell", "channel_front", "channel_rear", "elliptical_head_front")]
    cut_path = out_dir / "bem800_3d_cutaway.png"
    _render_group(cut_parts, cut_path, (1.5, 0.65, -1.2), (0.0, 1.0, 0.0), (1600, 900), tess_tol=2.5)

    # Place a display copy of sliding saddle B side-by-side with fixed saddle A to compare round vs slotted holes
    sad0 = parts_map["saddle_0"]
    sad1 = parts_map["saddle_1"]
    dz = sad0.bounding_box().center().Z - sad1.bounding_box().center().Z
    sad1_near = sad1.moved(Location((920.0, 0.0, dz)))
    sad1_near.label = "saddle_1"
    saddle_path = out_dir / "bem800_saddle_detail.png"
    _render_group([sad0, sad1_near], saddle_path, (0.45, 1.15, -1.35), (0.0, 1.0, 0.0), (1400, 900), tess_tol=0.8, scale_factor=0.38)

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
    mass_kg = (
        sum(
            pt.volume if pt.label.startswith(("tube_", "baffle_")) else exact_volume(pt, 1e-7)
            for pt in all_parts
        )
        * 7850e-9
    )

    sheets = [
        _build_kj_01_00(parts_map, all_parts, p, out_dir, mass_kg),
        _build_kj_01_01(parts_map, p, out_dir),
        _build_kj_01_02(parts_map, all_parts, p, out_dir),
        _build_kj_01_03(parts_map, p, out_dir),
    ]
    renders_3d = render_bem800_3d_views(all_parts, parts_map, out_dir) if render_3d else {}
    summary = {
        "model": "BEM800-0.4/0.3-136-4.5/25-4I",
        "component_count": len(all_parts),
        "steel_mass_kg": round(mass_kg, 2),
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
    print(f"Generated 4 GB/T sheets ({res['total_a0_equivalent']} A0 eq.), mass={res['steel_mass_kg']} kg")
    for s in res["sheets"]:
        print(f"  - {s['sheet']} ({s['size']}): {s['dxf']}")


if __name__ == "__main__":
    main()
