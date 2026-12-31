"""Clean-room GB/T 14692 multi-view sheet auto-layout, scale-ladder, and provenance engine.

Pure Python (`ezdxf` + `shapely`, zero OCCT dependency). Solves the missing middle stage
between 3D projection extents and 2D GB/T drafting output:

1. Joint GB/T 14689 sheet-size (A4..A0) & GB/T 14690 standard-scale ladder selection.
2. Strict GB/T 14692 first-angle (and optional third-angle) orthographic view alignment:
   - First-angle default: Top view (俯视图) below Front (主视图), Left view (左视图) right of Front.
   - Enforces exact alignment invariants (`front.cx == top.cx`, `front.cy == left.cy`) and
     zero interior overlap with title block, BOM, HG/T 20668 tables, or custom exclusions.
3. Post-layout view-gutter relaxation: expands spacing between aligned view groups toward a
   preferred gutter (default 24 mm) without changing sheet size or scale.
4. Deterministic `largest_empty_rect()` obstacle-grid sweep for placing auxiliary/section/detail
   views or technical notes in the cleanest open sheet region.
5. ISO 5457 / GB/T reference-zone grid lookup (skipping letters `I` and `O`).
6. Non-vacuous dimension provenance audit register (`source` / `calc` / `assumption` / `tbd`).
7. Atomic (`tmp -> fsync -> os.replace`) JSON sidecar and monochrome DXF preview export.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Iterable, Literal, Sequence

import ezdxf
from ezdxf.enums import TextEntityAlignment
from shapely.geometry import box as shapely_box

ProjectionSystem = Literal["first_angle", "third_angle"]
ProvenanceClass = Literal["source", "calc", "assumption", "tbd"]

# GB/T 14689-2008 standard landscape paper sizes (width_mm, height_mm)
PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (297.0, 210.0),
    "A3": (420.0, 297.0),
    "A2": (594.0, 420.0),
    "A1": (841.0, 594.0),
    "A0": (1189.0, 841.0),
}

# Ordered from smallest to largest sheet for auto-selection
SHEET_ORDER: tuple[str, ...] = ("A4", "A3", "A2", "A1", "A0")

# GB/T 14689-2008 frame margins: (a_binding, c_other, e_non_binding)
PAPER_MARGINS_MM: dict[str, tuple[float, float, float]] = {
    "A4": (25.0, 5.0, 10.0),
    "A3": (25.0, 5.0, 10.0),
    "A2": (25.0, 10.0, 10.0),
    "A1": (25.0, 10.0, 20.0),
    "A0": (25.0, 10.0, 20.0),
}

# ISO 5457 / GB/T reference zone grid divisions: (cols, rows)
ZONE_DIVISIONS: dict[str, tuple[int, int]] = {
    "A4": (6, 4),
    "A3": (8, 6),
    "A2": (12, 8),
    "A1": (16, 12),
    "A0": (24, 16),
}

# Letters for reference-zone rows (ISO 5457 skips I and O)
ZONE_ROW_LETTERS: str = "ABCDEFGHJKLMNPQRSTUVWXYZ"

# GB/T 14690-1993 standard scales (largest to smallest)
STANDARD_SCALES: tuple[tuple[str, float], ...] = (
    ("5:1", 5.0),
    ("4:1", 4.0),
    ("2.5:1", 2.5),
    ("2:1", 2.0),
    ("1:1", 1.0),
    ("1:1.5", 1.0 / 1.5),
    ("1:2", 0.5),
    ("1:2.5", 0.4),
    ("1:3", 1.0 / 3.0),
    ("1:4", 0.25),
    ("1:5", 0.2),
    ("1:10", 0.1),
    ("1:15", 1.0 / 15.0),
    ("1:20", 0.05),
    ("1:25", 0.04),
    ("1:30", 1.0 / 30.0),
    ("1:40", 0.025),
    ("1:50", 0.02),
    ("1:100", 0.01),
    ("1:200", 0.005),
    ("1:500", 0.002),
)

TITLE_BLOCK_WIDTH_MM: float = 180.0
TITLE_BLOCK_HEIGHT_MM: float = 56.0
_TBD_RE = re.compile(r"\bTBD\b", re.IGNORECASE)


@dataclass(frozen=True)
class LayoutRect:
    """Axis-aligned rectangle in paper millimeters."""

    xmin: float
    ymin: float
    xmax: float
    ymax: float
    label: str = ""

    def __post_init__(self) -> None:
        if self.xmax < self.xmin or self.ymax < self.ymin:
            raise ValueError(
                f"Invalid LayoutRect ({self.xmin}, {self.ymin}, {self.xmax}, {self.ymax})"
            )

    @property
    def width(self) -> float:
        return self.xmax - self.xmin

    @property
    def height(self) -> float:
        return self.ymax - self.ymin

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def cx(self) -> float:
        return 0.5 * (self.xmin + self.xmax)

    @property
    def cy(self) -> float:
        return 0.5 * (self.ymin + self.ymax)

    def inflated(self, pad: float) -> "LayoutRect":
        return LayoutRect(
            self.xmin - pad,
            self.ymin - pad,
            self.xmax + pad,
            self.ymax + pad,
            label=self.label,
        )

    def translated(self, dx: float, dy: float) -> "LayoutRect":
        return LayoutRect(
            self.xmin + dx,
            self.ymin + dy,
            self.xmax + dx,
            self.ymax + dy,
            label=self.label,
        )

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.xmin, self.ymin, self.xmax, self.ymax)

    def interior_overlap_area(self, other: "LayoutRect") -> float:
        b1 = shapely_box(self.xmin, self.ymin, self.xmax, self.ymax)
        b2 = shapely_box(other.xmin, other.ymin, other.xmax, other.ymax)
        return float(b1.intersection(b2).area)

    def contains(self, other: "LayoutRect", tol: float = 1e-6) -> bool:
        return (
            other.xmin >= self.xmin - tol
            and other.ymin >= self.ymin - tol
            and other.xmax <= self.xmax + tol
            and other.ymax <= self.ymax + tol
        )


@dataclass(frozen=True)
class PartExtents:
    """3D part bounding-box extents in model millimeters."""

    length_x_mm: float
    depth_y_mm: float
    height_z_mm: float

    def __post_init__(self) -> None:
        if self.length_x_mm <= 0 or self.depth_y_mm <= 0 or self.height_z_mm <= 0:
            raise ValueError("All PartExtents dimensions must be positive.")


@dataclass(frozen=True)
class PlacedView:
    """Single placed orthographic or auxiliary view on paper."""

    name: str
    geometry_box: LayoutRect
    reserved_box: LayoutRect
    scale_label: str
    scale_ratio: float
    zone: str


@dataclass(frozen=True)
class SheetLayoutPlan:
    """Complete deterministic multi-view sheet layout solution."""

    sheet_size: str
    binding: bool
    projection: ProjectionSystem
    paper_width_mm: float
    paper_height_mm: float
    inner_frame: LayoutRect
    scale_label: str
    scale_ratio: float
    views: dict[str, PlacedView]
    exclusions: list[LayoutRect]
    horizontal_gutter_mm: float
    vertical_gutter_mm: float
    auxiliary_views: dict[str, PlacedView] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "sheet_size": self.sheet_size,
            "binding": self.binding,
            "projection": self.projection,
            "paper_mm": [self.paper_width_mm, self.paper_height_mm],
            "inner_frame": asdict(self.inner_frame),
            "scale_label": self.scale_label,
            "scale_ratio": round(self.scale_ratio, 6),
            "horizontal_gutter_mm": round(self.horizontal_gutter_mm, 3),
            "vertical_gutter_mm": round(self.vertical_gutter_mm, 3),
            "views": {k: asdict(v) for k, v in self.views.items()},
            "auxiliary_views": {k: asdict(v) for k, v in self.auxiliary_views.items()},
            "exclusions": [asdict(r) for r in self.exclusions],
        }


def compute_inner_frame(sheet_size: str, binding: bool = True) -> LayoutRect:
    """Return GB/T 14689-2008 inner drawing frame in paper millimeters."""
    key = sheet_size.upper()
    if key not in PAPER_SIZES_MM:
        raise ValueError(f"Unsupported GB/T sheet size: {sheet_size!r}")
    w, h = PAPER_SIZES_MM[key]
    a, c, e = PAPER_MARGINS_MM[key]
    if binding:
        return LayoutRect(a, c, w - c, h - c, label="inner_frame")
    return LayoutRect(e, e, w - e, h - e, label="inner_frame")


def default_gbt_exclusions(
    sheet_size: str,
    binding: bool = True,
    *,
    bom_height_mm: float = 0.0,
    hgt_tables_width_mm: float = 0.0,
    hgt_tables_height_mm: float = 0.0,
    tech_notes_width_mm: float = 0.0,
    tech_notes_height_mm: float = 0.0,
) -> list[LayoutRect]:
    """Build standard GB/T 10609.1/2 and optional HG/T 20668 exclusion rectangles."""
    frame = compute_inner_frame(sheet_size, binding=binding)
    tb_w = min(TITLE_BLOCK_WIDTH_MM, frame.width * 0.65)
    tb = LayoutRect(
        frame.xmax - tb_w,
        frame.ymin,
        frame.xmax,
        frame.ymin + TITLE_BLOCK_HEIGHT_MM,
        label="title_block",
    )
    exclusions = [tb]

    if bom_height_mm > 0:
        exclusions.append(
            LayoutRect(
                tb.xmin,
                tb.ymax,
                tb.xmax,
                min(frame.ymax, tb.ymax + bom_height_mm),
                label="bom_table",
            )
        )

    if hgt_tables_width_mm > 0 and hgt_tables_height_mm > 0:
        exclusions.append(
            LayoutRect(
                max(frame.xmin, frame.xmax - hgt_tables_width_mm),
                max(frame.ymin, frame.ymax - hgt_tables_height_mm),
                frame.xmax,
                frame.ymax,
                label="hgt20668_tables",
            )
        )

    if tech_notes_width_mm > 0 and tech_notes_height_mm > 0:
        right = max(frame.xmin, tb.xmin - 8.0)
        left = max(frame.xmin, right - tech_notes_width_mm)
        if right > left:
            exclusions.append(
                LayoutRect(
                    left,
                    frame.ymin,
                    right,
                    min(frame.ymax, frame.ymin + tech_notes_height_mm),
                    label="technical_requirements",
                )
            )

    return exclusions


def map_point_to_zone(
    sheet_size: str,
    x_mm: float,
    y_mm: float,
    *,
    binding: bool = True,
) -> str:
    """Map a paper point (x, y) to its ISO 5457 / GB/T reference zone (e.g. 'B4')."""
    key = sheet_size.upper()
    frame = compute_inner_frame(key, binding=binding)
    cols, rows = ZONE_DIVISIONS[key]
    clamped_x = min(max(x_mm, frame.xmin), frame.xmax - 1e-9)
    clamped_y = min(max(y_mm, frame.ymin), frame.ymax - 1e-9)
    col_idx = min(cols - 1, max(0, int((clamped_x - frame.xmin) / frame.width * cols)))
    # Top row is 'A', increasing downward as per ISO 5457
    row_from_top = min(
        rows - 1,
        max(0, int((frame.ymax - clamped_y) / frame.height * rows)),
    )
    return f"{ZONE_ROW_LETTERS[row_from_top]}{col_idx + 1}"


def largest_empty_rect(
    drawable: LayoutRect,
    obstacles: Sequence[LayoutRect],
    *,
    target_wh: tuple[float, float] | None = None,
    margin_mm: float = 0.0,
) -> LayoutRect | None:
    """Deterministically find the best axis-aligned empty rectangle inside `drawable`.

    Sweeps over compressed unique x/y obstacle edges clipped to `drawable`.
    - When `target_wh=(tw, th)` is provided, maximizes uniform fit scale `min(w/tw, h/th)`,
      breaking ties by area.
    - Otherwise, maximizes rectangle area.
    """
    inner = LayoutRect(
        drawable.xmin + margin_mm,
        drawable.ymin + margin_mm,
        drawable.xmax - margin_mm,
        drawable.ymax - margin_mm,
        label="drawable_inner",
    )
    if inner.width <= 1e-6 or inner.height <= 1e-6:
        return None

    clipped: list[LayoutRect] = []
    xs: set[float] = {inner.xmin, inner.xmax}
    ys: set[float] = {inner.ymin, inner.ymax}

    for obs in obstacles:
        ox0 = max(inner.xmin, obs.xmin)
        oy0 = max(inner.ymin, obs.ymin)
        ox1 = min(inner.xmax, obs.xmax)
        oy1 = min(inner.ymax, obs.ymax)
        if ox1 > ox0 + 1e-6 and oy1 > oy0 + 1e-6:
            c = LayoutRect(ox0, oy0, ox1, oy1, label=obs.label)
            clipped.append(c)
            xs.add(ox0)
            xs.add(ox1)
            ys.add(oy0)
            ys.add(oy1)

    sorted_x = sorted(xs)
    sorted_y = sorted(ys)
    nx = len(sorted_x) - 1
    ny = len(sorted_y) - 1

    # Build occupancy grid (ny x nx); grid[r][c] is True when cell is free
    free = [[True] * nx for _ in range(ny)]
    for r in range(ny):
        cy0, cy1 = sorted_y[r], sorted_y[r + 1]
        for c in range(nx):
            cx0, cx1 = sorted_x[c], sorted_x[c + 1]
            for obs in clipped:
                if obs.xmin < cx1 - 1e-6 and obs.xmax > cx0 + 1e-6 and obs.ymin < cy1 - 1e-6 and obs.ymax > cy0 + 1e-6:
                    free[r][c] = False
                    break

    best_rect: LayoutRect | None = None
    best_score: tuple[float, float] = (-1.0, -1.0)

    # Sweep all free column strips [c1..c2] and track maximal contiguous free row runs
    for c1 in range(nx):
        row_ok = [True] * ny
        for c2 in range(c1, nx):
            for r in range(ny):
                row_ok[r] = row_ok[r] and free[r][c2]
            w = sorted_x[c2 + 1] - sorted_x[c1]
            r = 0
            while r < ny:
                if not row_ok[r]:
                    r += 1
                    continue
                r_start = r
                while r < ny and row_ok[r]:
                    r += 1
                h = sorted_y[r] - sorted_y[r_start]
                area = w * h
                if target_wh is not None:
                    tw, th = target_wh
                    fit_scale = min(w / tw, h / th)
                    score = (fit_scale, area)
                else:
                    score = (area, min(w, h))
                if score > best_score:
                    best_score = score
                    best_rect = LayoutRect(
                        sorted_x[c1],
                        sorted_y[r_start],
                        sorted_x[c2 + 1],
                        sorted_y[r],
                        label="largest_empty_rect",
                    )

    return best_rect


def _conflicts_any(rects: Iterable[LayoutRect], frame: LayoutRect, exclusions: Sequence[LayoutRect]) -> bool:
    for r in rects:
        if not frame.contains(r):
            return True
        for ex in exclusions:
            if r.interior_overlap_area(ex) > 1e-6:
                return True
    return False


def _build_orthographic_boxes(
    extents: PartExtents,
    scale_ratio: float,
    views: Sequence[str],
    projection: ProjectionSystem,
    origin_x: float,
    origin_y: float,
    h_gutter_mm: float,
    v_gutter_mm: float,
    halo_mm: float,
) -> dict[str, tuple[LayoutRect, LayoutRect]]:
    """Construct aligned (geometry_box, reserved_box) pairs for requested views.

    `(origin_x, origin_y)` is the lower-left corner of the overall multi-view cluster's
    reserved bounding box.
    """
    fw = extents.length_x_mm * scale_ratio
    fh = extents.height_z_mm * scale_ratio
    tw = extents.length_x_mm * scale_ratio
    th = extents.depth_y_mm * scale_ratio
    sw = extents.depth_y_mm * scale_ratio
    sh = extents.height_z_mm * scale_ratio

    has_top = "top" in views
    has_side = ("left" in views) or ("right" in views)
    side_name = "left" if "left" in views else ("right" if "right" in views else "")

    front_res_w = fw + 2.0 * halo_mm
    front_res_h = fh + 2.0 * halo_mm
    top_res_h = (th + 2.0 * halo_mm) if has_top else 0.0

    # Vertical placement
    if projection == "first_angle":
        # GB/T 14692: Top view below Front view
        top_res_y0 = origin_y
        front_res_y0 = origin_y + (top_res_h + v_gutter_mm if has_top else 0.0)
    else:
        # Third-angle: Top view above Front view
        front_res_y0 = origin_y
        top_res_y0 = origin_y + front_res_h + v_gutter_mm

    front_res = LayoutRect(
        origin_x,
        front_res_y0,
        origin_x + front_res_w,
        front_res_y0 + front_res_h,
        label="front_reserved",
    )
    front_geom = LayoutRect(
        front_res.xmin + halo_mm,
        front_res.ymin + halo_mm,
        front_res.xmax - halo_mm,
        front_res.ymax - halo_mm,
        label="front",
    )

    out: dict[str, tuple[LayoutRect, LayoutRect]] = {"front": (front_geom, front_res)}

    if has_top:
        # Exact vertical alignment: top.cx == front.cx
        top_res = LayoutRect(
            front_res.xmin,
            top_res_y0,
            front_res.xmin + tw + 2.0 * halo_mm,
            top_res_y0 + top_res_h,
            label="top_reserved",
        )
        top_geom = LayoutRect(
            top_res.xmin + halo_mm,
            top_res.ymin + halo_mm,
            top_res.xmax - halo_mm,
            top_res.ymax - halo_mm,
            label="top",
        )
        out["top"] = (top_geom, top_res)

    if has_side:
        # Exact horizontal alignment: side.cy == front.cy
        side_res_x0 = front_res.xmax + h_gutter_mm
        side_res = LayoutRect(
            side_res_x0,
            front_res.ymin,
            side_res_x0 + sw + 2.0 * halo_mm,
            front_res.ymin + sh + 2.0 * halo_mm,
            label=f"{side_name}_reserved",
        )
        side_geom = LayoutRect(
            side_res.xmin + halo_mm,
            side_res.ymin + halo_mm,
            side_res.xmax - halo_mm,
            side_res.ymax - halo_mm,
            label=side_name,
        )
        out[side_name] = (side_geom, side_res)

    return out


def _find_feasible_origin(
    extents: PartExtents,
    scale_ratio: float,
    views: Sequence[str],
    projection: ProjectionSystem,
    frame: LayoutRect,
    exclusions: Sequence[LayoutRect],
    h_gutter_mm: float,
    v_gutter_mm: float,
    halo_mm: float,
    edge_pad_mm: float,
) -> tuple[float, float] | None:
    """Find a collision-free cluster origin inside `frame` using candidate anchor coordinates."""
    probe = _build_orthographic_boxes(
        extents, scale_ratio, views, projection, 0.0, 0.0, h_gutter_mm, v_gutter_mm, halo_mm
    )
    cluster_w = max(r.xmax for _, r in probe.values())
    cluster_h = max(r.ymax for _, r in probe.values())

    usable = LayoutRect(
        frame.xmin + edge_pad_mm,
        frame.ymin + edge_pad_mm,
        frame.xmax - edge_pad_mm,
        frame.ymax - edge_pad_mm,
        label="usable_frame",
    )
    if cluster_w > usable.width + 1e-6 or cluster_h > usable.height + 1e-6:
        return None

    # Candidate x/y anchors: centered, left/top-aligned, and pushed clear of exclusions
    cand_xs = [
        usable.xmin + 0.5 * (usable.width - cluster_w),
        usable.xmin,
        usable.xmax - cluster_w,
    ]
    cand_ys = [
        usable.ymin + 0.5 * (usable.height - cluster_h),
        usable.ymax - cluster_h,
        usable.ymin,
    ]
    for ex in exclusions:
        cand_xs.append(ex.xmin - cluster_w - edge_pad_mm)
        cand_xs.append(ex.xmax + edge_pad_mm)
        cand_ys.append(ex.ymax + edge_pad_mm)
        cand_ys.append(ex.ymin - cluster_h - edge_pad_mm)

    # Filter into valid range and evaluate deterministically (prefer upper-left / balanced center)
    valid_xs = sorted({min(max(x, usable.xmin), usable.xmax - cluster_w) for x in cand_xs})
    valid_ys = sorted({min(max(y, usable.ymin), usable.ymax - cluster_h) for y in cand_ys}, reverse=True)

    target_cx = usable.cx
    target_cy = usable.cy
    candidates: list[tuple[float, float, float]] = []
    for ox in valid_xs:
        for oy in valid_ys:
            cx = ox + 0.5 * cluster_w
            cy = oy + 0.5 * cluster_h
            dist = abs(cx - target_cx) + abs(cy - target_cy)
            candidates.append((dist, ox, oy))
    candidates.sort(key=lambda t: t[0])

    for _, ox, oy in candidates:
        boxes = _build_orthographic_boxes(
            extents, scale_ratio, views, projection, ox, oy, h_gutter_mm, v_gutter_mm, halo_mm
        )
        reserved = [r for _, r in boxes.values()]
        if not _conflicts_any(reserved, usable, exclusions):
            return (ox, oy)
    return None


def solve_multiview_layout(
    extents: PartExtents,
    *,
    views: Sequence[str] = ("front", "top", "left"),
    projection: ProjectionSystem = "first_angle",
    sheet_size: str | None = None,
    allowed_sheets: Sequence[str] = SHEET_ORDER,
    binding: bool = True,
    exclusions: Sequence[LayoutRect] | None = None,
    bom_height_mm: float = 0.0,
    hgt_tables_width_mm: float = 0.0,
    hgt_tables_height_mm: float = 0.0,
    tech_notes_width_mm: float = 0.0,
    tech_notes_height_mm: float = 0.0,
    annotation_halo_mm: float = 12.0,
    min_gutter_mm: float = 12.0,
    preferred_gutter_mm: float = 24.0,
    edge_pad_mm: float = 8.0,
    prefer_enlargement: bool = False,
    auxiliary_requests: dict[str, tuple[float, float]] | None = None,
) -> SheetLayoutPlan:
    """Solve GB/T multi-view sheet size, standard scale, view placement & gutter relaxation.

    - If `sheet_size` is None, searches `allowed_sheets` from smallest to largest and picks
      the first sheet that achieves a comfortable GB/T 14690 scale (preferring >= 1:10 when
      possible, otherwise the largest feasible standard scale on the largest allowed sheet).
    - After locking sheet & scale, runs a decoupled post-layout **gutter relaxation** pass
      that expands inter-view horizontal/vertical gutters up to `preferred_gutter_mm` while
      preserving exact projection alignment and zero obstacle collisions.
    - If `auxiliary_requests` (e.g. `{"detail_A": (60.0, 45.0)}`) is provided, places each
      auxiliary/section view via `largest_empty_rect()` clear of all views and exclusions.
    """
    if "front" not in views:
        raise ValueError("'front' view is required in views.")
    if "left" in views and "right" in views:
        raise ValueError("Specify at most one side view ('left' or 'right') in standard 3-view layout.")

    candidate_sheets = [sheet_size.upper()] if sheet_size else [s.upper() for s in allowed_sheets]
    scales = STANDARD_SCALES if prefer_enlargement else tuple(
        (lbl, ratio) for lbl, ratio in STANDARD_SCALES if ratio <= 1.0
    )

    chosen: tuple[str, LayoutRect, list[LayoutRect], str, float, float, float] | None = None
    fallback: tuple[str, LayoutRect, list[LayoutRect], str, float, float, float] | None = None

    for s_name in candidate_sheets:
        frame = compute_inner_frame(s_name, binding=binding)
        sheet_exclusions = (
            list(exclusions)
            if exclusions is not None
            else default_gbt_exclusions(
                s_name,
                binding=binding,
                bom_height_mm=bom_height_mm,
                hgt_tables_width_mm=hgt_tables_width_mm,
                hgt_tables_height_mm=hgt_tables_height_mm,
                tech_notes_width_mm=tech_notes_width_mm,
                tech_notes_height_mm=tech_notes_height_mm,
            )
        )
        for s_label, s_ratio in scales:
            origin = _find_feasible_origin(
                extents,
                s_ratio,
                views,
                projection,
                frame,
                sheet_exclusions,
                min_gutter_mm,
                min_gutter_mm,
                annotation_halo_mm,
                edge_pad_mm,
            )
            if origin is not None:
                entry = (s_name, frame, sheet_exclusions, s_label, s_ratio, origin[0], origin[1])
                if sheet_size is not None:
                    chosen = entry
                    break
                # Keep best scale on larger sheets if current sheet forced excessive reduction
                if fallback is None or s_ratio > fallback[4]:
                    fallback = entry
                if s_ratio >= 0.1:
                    chosen = entry
                    break
        if chosen is not None:
            break

    if chosen is None:
        chosen = fallback
    if chosen is None:
        raise ValueError(
            "Unable to fit requested views onto any allowed GB/T sheet size with standard scales."
        )

    s_name, frame, sheet_exclusions, s_label, s_ratio, ox, oy = chosen

    # Post-layout decoupled gutter relaxation (never alters sheet size or scale)
    h_gutter = min_gutter_mm
    v_gutter = min_gutter_mm
    if preferred_gutter_mm > min_gutter_mm:
        for step in (preferred_gutter_mm, 0.5 * (preferred_gutter_mm + min_gutter_mm)):
            relaxed = _find_feasible_origin(
                extents,
                s_ratio,
                views,
                projection,
                frame,
                sheet_exclusions,
                step,
                step,
                annotation_halo_mm,
                edge_pad_mm,
            )
            if relaxed is not None:
                h_gutter = step
                v_gutter = step
                ox, oy = relaxed
                break

        # Independently relax horizontal then vertical gutter if joint step did not hit preferred
        if h_gutter < preferred_gutter_mm:
            relaxed_h = _find_feasible_origin(
                extents,
                s_ratio,
                views,
                projection,
                frame,
                sheet_exclusions,
                preferred_gutter_mm,
                v_gutter,
                annotation_halo_mm,
                edge_pad_mm,
            )
            if relaxed_h is not None:
                h_gutter = preferred_gutter_mm
                ox, oy = relaxed_h

        if v_gutter < preferred_gutter_mm:
            relaxed_v = _find_feasible_origin(
                extents,
                s_ratio,
                views,
                projection,
                frame,
                sheet_exclusions,
                h_gutter,
                preferred_gutter_mm,
                annotation_halo_mm,
                edge_pad_mm,
            )
            if relaxed_v is not None:
                v_gutter = preferred_gutter_mm
                ox, oy = relaxed_v

    raw_boxes = _build_orthographic_boxes(
        extents, s_ratio, views, projection, ox, oy, h_gutter, v_gutter, annotation_halo_mm
    )

    placed_views: dict[str, PlacedView] = {}
    for v_name, (g_box, r_box) in raw_boxes.items():
        placed_views[v_name] = PlacedView(
            name=v_name,
            geometry_box=g_box,
            reserved_box=r_box,
            scale_label=s_label,
            scale_ratio=s_ratio,
            zone=map_point_to_zone(s_name, g_box.cx, g_box.cy, binding=binding),
        )

    # Optional auxiliary / detail / section view placement via largest_empty_rect
    aux_placed: dict[str, PlacedView] = {}
    if auxiliary_requests:
        dynamic_obstacles: list[LayoutRect] = list(sheet_exclusions) + [
            pv.reserved_box for pv in placed_views.values()
        ]
        for aux_name, (req_w_mm, req_h_mm) in auxiliary_requests.items():
            best_open = largest_empty_rect(
                frame,
                dynamic_obstacles,
                target_wh=(req_w_mm + 2.0 * edge_pad_mm, req_h_mm + 2.0 * edge_pad_mm),
                margin_mm=edge_pad_mm,
            )
            if best_open is None or best_open.width < req_w_mm or best_open.height < req_h_mm:
                continue
            gx0 = best_open.cx - 0.5 * req_w_mm
            gy0 = best_open.cy - 0.5 * req_h_mm
            g_box = LayoutRect(gx0, gy0, gx0 + req_w_mm, gy0 + req_h_mm, label=aux_name)
            r_box = g_box.inflated(min(edge_pad_mm, 4.0))
            # Clamp reserved box inside best_open
            r_box = LayoutRect(
                max(best_open.xmin, r_box.xmin),
                max(best_open.ymin, r_box.ymin),
                min(best_open.xmax, r_box.xmax),
                min(best_open.ymax, r_box.ymax),
                label=f"{aux_name}_reserved",
            )
            aux_placed[aux_name] = PlacedView(
                name=aux_name,
                geometry_box=g_box,
                reserved_box=r_box,
                scale_label=s_label,
                scale_ratio=s_ratio,
                zone=map_point_to_zone(s_name, g_box.cx, g_box.cy, binding=binding),
            )
            dynamic_obstacles.append(r_box)

    pw, ph = PAPER_SIZES_MM[s_name]
    return SheetLayoutPlan(
        sheet_size=s_name,
        binding=binding,
        projection=projection,
        paper_width_mm=pw,
        paper_height_mm=ph,
        inner_frame=frame,
        scale_label=s_label,
        scale_ratio=s_ratio,
        views=placed_views,
        exclusions=sheet_exclusions,
        horizontal_gutter_mm=h_gutter,
        vertical_gutter_mm=v_gutter,
        auxiliary_views=aux_placed,
    )


def classify_provenance(raw_tag: str) -> ProvenanceClass:
    """Classify a dimension provenance string in strict priority order.

    Priority: `tbd` (word-boundary TBD) > `assumption` (`assume:` / `A:`) >
    `calc` (`calc:` / `C:`) > `source`.
    """
    tag = raw_tag.strip()
    if not tag or _TBD_RE.search(tag):
        return "tbd"
    lower = tag.lower()
    if lower.startswith(("assume:", "a:")):
        return "assumption"
    if lower.startswith(("calc:", "c:")):
        return "calc"
    return "source"


@dataclass(frozen=True)
class DimensionRecord:
    """Single audited dimension entry for machine-readable provenance tracking."""

    view: str
    label: str
    value_mm: float
    provenance: str
    provenance_class: ProvenanceClass
    zone: str = ""
    unit: str = "mm"


class ProvenanceRegister:
    """Non-vacuous dimension provenance register for engineering drawing CI gates."""

    def __init__(self) -> None:
        self._records: list[DimensionRecord] = []

    def record(
        self,
        *,
        view: str,
        label: str,
        value_mm: float,
        provenance: str,
        zone: str = "",
        unit: str = "mm",
    ) -> DimensionRecord:
        entry = DimensionRecord(
            view=view,
            label=label,
            value_mm=float(value_mm),
            provenance=provenance.strip(),
            provenance_class=classify_provenance(provenance),
            zone=zone,
            unit=unit,
        )
        self._records.append(entry)
        return entry

    @property
    def records(self) -> tuple[DimensionRecord, ...]:
        return tuple(self._records)

    def audit(self, *, fail_on_tbd: bool = True, fail_on_assumption: bool = False) -> dict[str, object]:
        """Return a non-vacuous CI audit report (`checked >= 1` required to pass)."""
        counts: dict[str, int] = {"source": 0, "calc": 0, "assumption": 0, "tbd": 0}
        for rec in self._records:
            counts[rec.provenance_class] += 1

        checked = len(self._records)
        failed_reasons: list[str] = []
        if checked == 0:
            failed_reasons.append("vacuous_audit: zero dimension records registered")
        if fail_on_tbd and counts["tbd"] > 0:
            failed_reasons.append(f"tbd_dimensions_remaining: {counts['tbd']}")
        if fail_on_assumption and counts["assumption"] > 0:
            failed_reasons.append(f"unverified_assumptions_remaining: {counts['assumption']}")

        return {
            "checked": checked,
            "counts": counts,
            "conforms": len(failed_reasons) == 0,
            "failed_reasons": failed_reasons,
            "records": [asdict(r) for r in self._records],
        }


def _atomic_write_text(target: Path, content: str) -> Path:
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return target


def export_layout_json_atomic(
    plan: SheetLayoutPlan,
    target_path: str | Path,
    *,
    provenance_audit: dict[str, object] | None = None,
) -> Path:
    """Atomically write `<drawing>.layout.json` sidecar (`tmp -> fsync -> os.replace`)."""
    payload: dict[str, object] = {"layout": plan.to_dict()}
    if provenance_audit is not None:
        payload["provenance_audit"] = provenance_audit
    return _atomic_write_text(Path(target_path), json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def export_preview_dxf_atomic(plan: SheetLayoutPlan, target_path: str | Path) -> Path:
    """Atomically export a pure-monochrome (ACI 7) DXF layout blueprint for QA/inspection."""
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    msp = doc.modelspace()

    for name, lw, lt in (
        ("LAYOUT_FRAME", 70, "Continuous"),
        ("LAYOUT_EXCLUSION", 25, "Continuous"),
        ("LAYOUT_VIEW_GEOM", 50, "Continuous"),
        ("LAYOUT_VIEW_HALO", 18, "Continuous"),
        ("LAYOUT_CENTERLINE", 25, "Continuous"),
        ("LAYOUT_TEXT", 25, "Continuous"),
    ):
        if name not in doc.layers:
            doc.layers.add(name, color=7, lineweight=lw, linetype=lt)

    def _draw_rect(r: LayoutRect, layer: str) -> None:
        pts = [
            (r.xmin, r.ymin),
            (r.xmax, r.ymin),
            (r.xmax, r.ymax),
            (r.xmin, r.ymax),
            (r.xmin, r.ymin),
        ]
        msp.add_lwpolyline(pts, dxfattribs={"layer": layer, "color": 7})

    # Paper boundary & inner frame
    _draw_rect(LayoutRect(0.0, 0.0, plan.paper_width_mm, plan.paper_height_mm), "LAYOUT_FRAME")
    _draw_rect(plan.inner_frame, "LAYOUT_FRAME")

    # Exclusions
    for ex in plan.exclusions:
        _draw_rect(ex, "LAYOUT_EXCLUSION")
        if ex.label:
            msp.add_text(
                ex.label,
                height=3.5,
                dxfattribs={"layer": "LAYOUT_TEXT", "color": 7},
            ).set_placement((ex.cx, ex.cy), align=TextEntityAlignment.MIDDLE_CENTER)

    # Placed views + auxiliary views
    for pv in list(plan.views.values()) + list(plan.auxiliary_views.values()):
        _draw_rect(pv.reserved_box, "LAYOUT_VIEW_HALO")
        _draw_rect(pv.geometry_box, "LAYOUT_VIEW_GEOM")
        # Projection centerlines
        msp.add_line(
            (pv.geometry_box.xmin - 3.0, pv.geometry_box.cy),
            (pv.geometry_box.xmax + 3.0, pv.geometry_box.cy),
            dxfattribs={"layer": "LAYOUT_CENTERLINE", "color": 7},
        )
        msp.add_line(
            (pv.geometry_box.cx, pv.geometry_box.ymin - 3.0),
            (pv.geometry_box.cx, pv.geometry_box.ymax + 3.0),
            dxfattribs={"layer": "LAYOUT_CENTERLINE", "color": 7},
        )
        caption = f"{pv.name.upper()} ({pv.scale_label}) [{pv.zone}]"
        msp.add_text(
            caption,
            height=3.5,
            dxfattribs={"layer": "LAYOUT_TEXT", "color": 7},
        ).set_placement(
            (pv.geometry_box.cx, pv.geometry_box.ymin - 5.0),
            align=TextEntityAlignment.TOP_CENTER,
        )

    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        doc.saveas(tmp_path)
        with open(tmp_path, "rb") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return target
