"""Clean-room 2D callout, leader, and dimension label collision-avoidance solver.

Pure-Python (``ezdxf`` + ``shapely`` ``STRtree``) geometric placement engine
designed for GB/T 10609.1/2 monochrome engineering drawings in
``cad-codex-workbench`` — with zero OCCT / build123d / PDF-raster dependency.

Key engineering properties:
- **Parameterized sheet geometry**: accepts any standard sheet frame (A0–A4)
  and arbitrary exclusion polygons (title block, bottom-up BOM table, spec /
  nozzle tables, view bounding boxes).
- **Paper-space millimetre normalization**: all clearances are evaluated in
  sheet millimetres (``model_coord * scale``), separating model precision
  (``1e-6 mm``) from paper readability clearances (``0.4–1.0 mm``).
- **Three placement primitives**:
  1. Part callout bubbles + leaders (GB/T 10609.2): radial/rail candidate
     generation outside view bounds with strict zero-bubble-overlap and
     minimal leader-crossing scoring + post-placement rerouting.
  2. Linear dimension lanes: tiered offset lanes, ascending witness-point
     sorting (preventing ``ezdxf`` reversed-witness outside-arrow inversion),
     nested-span ordering (shorter span strictly closer to view), and
     centered vs. outside-text placement.
  3. Radial / diameter leaders: angular ray sweep favoring ~45° rays (skipping
     0°/90°/180°/270° axes) with exact analytical circle-arrow clearance.
- **Fail-closed audit**: every unresolved placement or residual crossing is
  explicitly recorded in ``PlacementReport`` rather than silently ignored.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from typing import Any, Iterable, Sequence

import ezdxf
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon, box

MODEL_TOL_MM = 1e-6


@dataclass(frozen=True)
class Rect2D:
    """Axis-aligned 2D rectangle in sheet millimetres."""

    xmin: float
    ymin: float
    xmax: float
    ymax: float

    def to_polygon(self) -> Polygon:
        return box(self.xmin, self.ymin, self.xmax, self.ymax)

    @property
    def width(self) -> float:
        return self.xmax - self.xmin

    @property
    def height(self) -> float:
        return self.ymax - self.ymin


@dataclass(frozen=True)
class PlacerConfig:
    """Parameterized sheet clearances and scoring weights (all in sheet mm)."""

    # Readability clearances (paper mm)
    text_obstacle_margin_mm: float = 1.0
    text_ink_margin_mm: float = 0.65
    leader_text_margin_mm: float = 0.45
    bubble_gap_mm: float = 1.5
    lane_base_offset_mm: float = 10.0
    lane_pitch_mm: float = 7.0
    max_lane_steps: int = 8

    # Callout bubble defaults (GB/T 10609.2)
    default_bubble_radius_mm: float = 4.0
    default_text_height_mm: float = 3.5
    char_width_ratio: float = 0.78  # conservative width factor for mixed ASCII/symbol
    cjk_width_ratio: float = 1.05

    # Scoring weights
    weight_leader_crossing: float = 60.0
    weight_model_crossing: float = 5.0
    weight_length_per_mm: float = 0.03
    weight_angle_deviation: float = 4.0
    weight_lane_step: float = 6.0


@dataclass(frozen=True)
class CalloutRequest:
    """Part-number callout bubble + leader request (in sheet mm)."""

    item_id: str
    label: str
    anchor: tuple[float, float]
    view_rect: Rect2D
    preferred_side: str | None = None  # "top" | "bottom" | "left" | "right" | None
    bubble_radius_mm: float | None = None
    priority: int = 0


@dataclass(frozen=True)
class LinearDimRequest:
    """Linear dimension lane request (in sheet mm)."""

    item_id: str
    label: str
    p1: tuple[float, float]
    p2: tuple[float, float]
    axis: str  # "horizontal" | "vertical"
    side: str  # "top" | "bottom" | "left" | "right"
    view_rect: Rect2D
    text_height_mm: float | None = None
    priority: int = 0


@dataclass(frozen=True)
class RadialDimRequest:
    """Diameter/radius leader request (in sheet mm)."""

    item_id: str
    label: str
    center: tuple[float, float]
    radius_mm: float
    view_rect: Rect2D
    text_height_mm: float | None = None
    is_diameter: bool = True
    priority: int = 0


@dataclass(frozen=True)
class PlacedCallout:
    item_id: str
    label: str
    anchor: tuple[float, float]
    knee: tuple[float, float]
    bubble_center: tuple[float, float]
    bubble_radius_mm: float
    score: float
    leader_crossings: int
    model_crossings: int


@dataclass(frozen=True)
class PlacedLinearDim:
    item_id: str
    label: str
    p1: tuple[float, float]  # guaranteed sorted ascending along measurement axis
    p2: tuple[float, float]
    axis: str
    side: str
    lane_step: int
    dim_line_pos: float  # Y for horizontal, X for vertical
    text_center: tuple[float, float]
    text_outside: bool
    score: float
    crossings: int


@dataclass(frozen=True)
class PlacedRadialDim:
    item_id: str
    label: str
    center: tuple[float, float]
    radius_mm: float
    arrow_tip: tuple[float, float]
    elbow: tuple[float, float]
    text_center: tuple[float, float]
    angle_deg: float
    score: float
    leader_crossings: int
    model_crossings: int


@dataclass(frozen=True)
class PlacementConflict:
    item_id: str
    kind: str
    reason: str


@dataclass
class PlacementReport:
    """Structured output of a 2D label/callout placement run."""

    callouts: list[PlacedCallout] = field(default_factory=list)
    linear_dims: list[PlacedLinearDim] = field(default_factory=list)
    radial_dims: list[PlacedRadialDim] = field(default_factory=list)
    unplaced: list[PlacementConflict] = field(default_factory=list)
    residual_crossings: list[dict[str, Any]] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return len(self.unplaced) == 0 and len(self.residual_crossings) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "clean": self.clean,
            "counts": {
                "callouts": len(self.callouts),
                "linear_dims": len(self.linear_dims),
                "radial_dims": len(self.radial_dims),
                "unplaced": len(self.unplaced),
                "residual_crossings": len(self.residual_crossings),
            },
            "callouts": [asdict(c) for c in self.callouts],
            "linear_dims": [asdict(d) for d in self.linear_dims],
            "radial_dims": [asdict(r) for r in self.radial_dims],
            "unplaced": [asdict(u) for u in self.unplaced],
            "residual_crossings": list(self.residual_crossings),
        }


# ---------------------------------------------------------------------------
# Pure geometric helpers
# ---------------------------------------------------------------------------


def estimate_text_width_mm(text: str, height_mm: float, config: PlacerConfig) -> float:
    """Estimate rendered text width in sheet mm, accounting for CJK glyphs."""
    width = 0.0
    for ch in text:
        if ord(ch) > 0x2E80:
            width += height_mm * config.cjk_width_ratio
        else:
            width += height_mm * config.char_width_ratio
    return max(width, height_mm)


def circle_arrow_clears_ring(
    arrow_vertices: Sequence[tuple[float, float]],
    circle_center: tuple[float, float],
    circle_radius_mm: float,
    circle_lineweight_mm: float = 0.35,
    *,
    is_target_circle: bool = False,
) -> bool:
    """Exact analytical clearance test between an arrowhead polygon and a circle.

    Uses radial interval ``[min_dist, max_dist]`` from ``circle_center`` against
    ``circle_radius_mm ± lineweight/2`` without polygonal chord approximation.
    """
    cx, cy = circle_center
    poly = Polygon(arrow_vertices)
    min_r = poly.distance(Point(cx, cy))
    max_r = max(math.hypot(vx - cx, vy - cy) for vx, vy in arrow_vertices)
    half_lw = circle_lineweight_mm / 2.0
    eps = 32.0 * math.ulp(max(abs(cx), abs(cy), circle_radius_mm, 1.0))

    if is_target_circle:
        # Target circle's own arrow is permitted to touch the circle only at its tip.
        tip_dist = math.hypot(arrow_vertices[0][0] - cx, arrow_vertices[0][1] - cy)
        if abs(tip_dist - circle_radius_mm) <= half_lw + 1e-3:
            # Verify the body of the arrow lies strictly outside or strictly inside.
            tail_dists = [math.hypot(vx - cx, vy - cy) for vx, vy in arrow_vertices[1:]]
            return all(d >= circle_radius_mm - eps for d in tail_dists) or all(
                d <= circle_radius_mm + eps for d in tail_dists
            )
    # Non-target circle: radial interval must not overlap [r - half_lw, r + half_lw].
    return (max_r < circle_radius_mm - half_lw - eps) or (min_r > circle_radius_mm + half_lw + eps)


def sort_witness_points(
    p1: tuple[float, float], p2: tuple[float, float], axis: str
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Sort linear witness points ascending along measurement axis.

    Prevents ``ezdxf`` / AutoCAD reversed-witness outside-arrow inversion.
    """
    if axis == "horizontal":
        return (p1, p2) if p1[0] <= p2[0] else (p2, p1)
    if axis == "vertical":
        return (p1, p2) if p1[1] <= p2[1] else (p2, p1)
    raise ValueError(f"Unsupported linear axis {axis!r}; expected 'horizontal' or 'vertical'.")


def _segment_strictly_crosses(a: LineString, b: LineString) -> bool:
    if not a.crosses(b):
        return False
    inter = a.intersection(b)
    if inter.is_empty:
        return False
    # Ignore shared endpoints
    if inter.geom_type == "Point":
        if inter.distance(a.boundary) <= 1e-5 or inter.distance(b.boundary) <= 1e-5:
            return False
    return True


# ---------------------------------------------------------------------------
# Main solver class
# ---------------------------------------------------------------------------


class LabelPlacer:
    """Stateful 2D sheet layout solver with STRtree collision indexing."""

    def __init__(
        self,
        sheet_frame: Rect2D,
        *,
        exclusions: Sequence[Rect2D] = (),
        model_lines: Sequence[tuple[tuple[float, float], tuple[float, float]]] = (),
        model_circles: Sequence[tuple[tuple[float, float], float, float]] = (),
        config: PlacerConfig | None = None,
    ) -> None:
        self.sheet_poly: Polygon = sheet_frame.to_polygon()
        self.sheet_frame = sheet_frame
        self.config = config or PlacerConfig()

        # Static obstacle polygons (views, title block, BOM, existing text)
        self._occupied: list[Polygon] = [r.to_polygon() for r in exclusions]
        self._model_lines: list[LineString] = [
            LineString([a, b]) for a, b in model_lines if math.hypot(b[0] - a[0], b[1] - a[1]) > MODEL_TOL_MM
        ]
        self._model_circles: list[tuple[tuple[float, float], float, float]] = list(model_circles)

        # Dynamic placed geometry
        self._placed_leaders: list[tuple[str, LineString]] = []
        self._placed_linear_spans: dict[tuple[str, str], list[tuple[float, float, float]]] = {}
        # key: (axis, side) -> list of (lo, hi, lane_offset)

        self._model_tree: STRtree | None = STRtree(self._model_lines) if self._model_lines else None

    def _hits_occupied(self, geom: Polygon | LineString, margin: float) -> bool:
        if not self._occupied:
            return False
        probe = geom.buffer(margin) if margin > 0.0 else geom
        tree = STRtree(self._occupied)
        return len(tree.query(probe, predicate="intersects")) > 0

    def _count_model_crossings(self, line: LineString) -> int:
        if self._model_tree is None:
            return 0
        hits = self._model_tree.query(line, predicate="intersects")
        return sum(1 for idx in hits if _segment_strictly_crosses(line, self._model_lines[int(idx)]))

    def _count_leader_crossings(self, line: LineString, *, ignore_id: str | None = None) -> int:
        count = 0
        for item_id, existing in self._placed_leaders:
            if ignore_id is not None and item_id == ignore_id:
                continue
            if _segment_strictly_crosses(line, existing):
                count += 1
        return count

    # ------------------------------------------------------------------
    # 1. Part callout bubbles + leaders (GB/T 10609.2)
    # ------------------------------------------------------------------

    def _callout_candidates(self, req: CalloutRequest) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
        """Generate (knee, bubble_center, base_cost) candidates around view_rect."""
        r = req.bubble_radius_mm or self.config.default_bubble_radius_mm
        ax, ay = req.anchor
        v = req.view_rect
        sides = (
            [req.preferred_side]
            if req.preferred_side in ("top", "bottom", "left", "right")
            else ["top", "right", "bottom", "left"]
        )
        tiers = [self.config.lane_base_offset_mm + s * self.config.lane_pitch_mm for s in range(self.config.max_lane_steps)]
        lateral_shifts = (0.0, 8.0, -8.0, 16.0, -16.0, 24.0, -24.0, 32.0, -32.0)

        out: list[tuple[tuple[float, float], tuple[float, float], float]] = []
        for side_rank, side in enumerate(sides):
            for tier_idx, dist in enumerate(tiers):
                for shift in lateral_shifts:
                    if side == "top":
                        bx, by = ax + shift, v.ymax + dist + r
                        knee = (ax + shift * 0.5, v.ymax + dist * 0.6)
                    elif side == "bottom":
                        bx, by = ax + shift, v.ymin - dist - r
                        knee = (ax + shift * 0.5, v.ymin - dist * 0.6)
                    elif side == "right":
                        bx, by = v.xmax + dist + r, ay + shift
                        knee = (v.xmax + dist * 0.6, ay + shift * 0.5)
                    else:  # left
                        bx, by = v.xmin - dist - r, ay + shift
                        knee = (v.xmin - dist * 0.6, ay + shift * 0.5)

                    base_cost = side_rank * 4.0 + tier_idx * self.config.weight_lane_step + abs(shift) * 0.12
                    out.append((knee, (bx, by), base_cost))
        return out

    def _evaluate_callout(
        self,
        req: CalloutRequest,
        knee: tuple[float, float],
        bubble_center: tuple[float, float],
        base_cost: float,
        *,
        ignore_id: str | None = None,
    ) -> tuple[float, int, int] | None:
        r = req.bubble_radius_mm or self.config.default_bubble_radius_mm
        bubble_poly = Point(bubble_center).buffer(r)
        if not self.sheet_poly.contains(bubble_poly):
            return None
        leader = LineString([req.anchor, knee, bubble_center])
        if not self.sheet_poly.covers(leader):
            return None
        if self._hits_occupied(bubble_poly, self.config.bubble_gap_mm):
            return None

        # Leader must not cut through other placed text/bubbles (outside own view_rect)
        # Check against non-view occupied boxes would be ideal; here we ensure bubble clears all occupied.
        leader_x = self._count_leader_crossings(leader, ignore_id=ignore_id)
        model_x = self._count_model_crossings(leader)
        score = (
            base_cost
            + leader_x * self.config.weight_leader_crossing
            + model_x * self.config.weight_model_crossing
            + leader.length * self.config.weight_length_per_mm
        )
        return (score, leader_x, model_x)

    def place_callouts(self, requests: Sequence[CalloutRequest], report: PlacementReport) -> None:
        ordered = sorted(requests, key=lambda r: (r.priority, r.anchor[0], r.anchor[1]))
        placed_map: dict[str, tuple[CalloutRequest, PlacedCallout, Polygon, LineString]] = {}

        for req in ordered:
            r = req.bubble_radius_mm or self.config.default_bubble_radius_mm
            best: tuple[float, int, int, tuple[float, float], tuple[float, float]] | None = None
            for knee, center, base_cost in self._callout_candidates(req):
                if best is not None and base_cost >= best[0]:
                    continue
                res = self._evaluate_callout(req, knee, center, base_cost)
                if res is None:
                    continue
                score, lx, mx = res
                if best is None or score < best[0]:
                    best = (score, lx, mx, knee, center)

            if best is None:
                report.unplaced.append(
                    PlacementConflict(
                        item_id=req.item_id,
                        kind="callout",
                        reason="No collision-free bubble position found within sheet frame.",
                    )
                )
                continue

            score, lx, mx, knee, center = best
            placed = PlacedCallout(
                item_id=req.item_id,
                label=req.label,
                anchor=req.anchor,
                knee=knee,
                bubble_center=center,
                bubble_radius_mm=r,
                score=round(score, 4),
                leader_crossings=lx,
                model_crossings=mx,
            )
            b_poly = Point(center).buffer(r)
            l_str = LineString([req.anchor, knee, center])
            self._occupied.append(b_poly)
            self._placed_leaders.append((req.item_id, l_str))
            placed_map[req.item_id] = (req, placed, b_poly, l_str)

        # Single repair pass for any callout with leader crossings
        for item_id, (req, placed, old_poly, old_line) in list(placed_map.items()):
            if placed.leader_crossings == 0:
                continue
            # Temporarily remove old bubble from occupied
            self._occupied.remove(old_poly)
            best_fix: tuple[float, int, int, tuple[float, float], tuple[float, float]] | None = None
            for knee, center, base_cost in self._callout_candidates(req):
                res = self._evaluate_callout(req, knee, center, base_cost, ignore_id=item_id)
                if res is None:
                    continue
                score, lx, mx = res
                if lx < placed.leader_crossings and (best_fix is None or score < best_fix[0]):
                    best_fix = (score, lx, mx, knee, center)

            if best_fix is not None:
                score, lx, mx, knee, center = best_fix
                r = placed.bubble_radius_mm
                new_poly = Point(center).buffer(r)
                new_line = LineString([req.anchor, knee, center])
                self._occupied.append(new_poly)
                self._placed_leaders = [
                    (cid, new_line if cid == item_id else line) for cid, line in self._placed_leaders
                ]
                placed_map[item_id] = (
                    req,
                    PlacedCallout(
                        item_id=req.item_id,
                        label=req.label,
                        anchor=req.anchor,
                        knee=knee,
                        bubble_center=center,
                        bubble_radius_mm=r,
                        score=round(score, 4),
                        leader_crossings=lx,
                        model_crossings=mx,
                    ),
                    new_poly,
                    new_line,
                )
            else:
                self._occupied.append(old_poly)

        for _, (_, placed, _, _) in placed_map.items():
            report.callouts.append(placed)

    # ------------------------------------------------------------------
    # 2. Linear dimension lane solver (with nested-span ordering)
    # ------------------------------------------------------------------

    def _nested_order_valid(self, axis: str, side: str, lo: float, hi: float, offset: float) -> bool:
        for o_lo, o_hi, o_off in self._placed_linear_spans.get((axis, side), ()):
            # Strictly nested inside existing wider span -> must sit strictly closer
            if o_lo <= lo + MODEL_TOL_MM and hi <= o_hi + MODEL_TOL_MM and (hi - lo) < (o_hi - o_lo) - MODEL_TOL_MM:
                if offset >= o_off - MODEL_TOL_MM:
                    return False
            # Strictly encloses existing narrower span -> must sit strictly farther
            if lo <= o_lo + MODEL_TOL_MM and o_hi <= hi + MODEL_TOL_MM and (o_hi - o_lo) < (hi - lo) - MODEL_TOL_MM:
                if offset <= o_off + MODEL_TOL_MM:
                    return False
        return True

    def place_linear_dims(self, requests: Sequence[LinearDimRequest], report: PlacementReport) -> None:
        # Place shorter spans before wider overall spans on the same side so nested ordering succeeds cleanly
        def sort_key(req: LinearDimRequest) -> tuple[int, float]:
            p1, p2 = sort_witness_points(req.p1, req.p2, req.axis)
            span = (p2[0] - p1[0]) if req.axis == "horizontal" else (p2[1] - p1[1])
            return (req.priority, span)

        for req in sorted(requests, key=sort_key):
            p1, p2 = sort_witness_points(req.p1, req.p2, req.axis)
            th = req.text_height_mm or self.config.default_text_height_mm
            tw = estimate_text_width_mm(req.label, th, self.config)
            lo = p1[0] if req.axis == "horizontal" else p1[1]
            hi = p2[0] if req.axis == "horizontal" else p2[1]
            span = hi - lo
            v = req.view_rect

            best: tuple[float, int, float, tuple[float, float], bool, int, Polygon, LineString] | None = None
            for step in range(self.config.max_lane_steps):
                offset = self.config.lane_base_offset_mm + step * self.config.lane_pitch_mm
                if not self._nested_order_valid(req.axis, req.side, lo, hi, offset):
                    continue

                if req.axis == "horizontal":
                    pos = (v.ymax + offset) if req.side == "top" else (v.ymin - offset)
                    dim_line = LineString([(lo, pos), (hi, pos)])
                    text_candidates: list[tuple[tuple[float, float], bool, float]] = []
                    if span >= tw + 4.0:
                        text_candidates.append((((lo + hi) / 2.0, pos + th * 0.65), False, 0.0))
                    # Outside-text fallbacks on right/left
                    text_candidates.append(((hi + tw / 2.0 + 3.0, pos + th * 0.65), True, 8.0))
                    text_candidates.append(((lo - tw / 2.0 - 3.0, pos + th * 0.65), True, 10.0))
                else:
                    pos = (v.xmax + offset) if req.side == "right" else (v.xmin - offset)
                    dim_line = LineString([(pos, lo), (pos, hi)])
                    text_candidates = []
                    if span >= tw + 4.0:
                        text_candidates.append(((pos - th * 0.65, (lo + hi) / 2.0), False, 0.0))
                    text_candidates.append(((pos - th * 0.65, hi + tw / 2.0 + 3.0), True, 8.0))
                    text_candidates.append(((pos - th * 0.65, lo - tw / 2.0 - 3.0), True, 10.0))

                if not self.sheet_poly.covers(dim_line):
                    continue

                for tc, outside, t_pen in text_candidates:
                    if req.axis == "horizontal":
                        tbox = box(tc[0] - tw / 2.0, tc[1] - th / 2.0, tc[0] + tw / 2.0, tc[1] + th / 2.0)
                    else:
                        tbox = box(tc[0] - th / 2.0, tc[1] - tw / 2.0, tc[0] + th / 2.0, tc[1] + tw / 2.0)
                    if not self.sheet_poly.contains(tbox):
                        continue
                    if self._hits_occupied(tbox, self.config.text_obstacle_margin_mm):
                        continue
                    crossings = self._count_leader_crossings(dim_line) + self._count_model_crossings(dim_line)
                    score = step * self.config.weight_lane_step + t_pen + crossings * self.config.weight_model_crossing
                    if best is None or score < best[0]:
                        best = (score, step, pos, tc, outside, crossings, tbox, dim_line)

            if best is None:
                report.unplaced.append(
                    PlacementConflict(
                        item_id=req.item_id,
                        kind="linear_dim",
                        reason="No valid collision-free dimension lane found.",
                    )
                )
                continue

            score, step, pos, tc, outside, crossings, tbox, dim_line = best
            offset = self.config.lane_base_offset_mm + step * self.config.lane_pitch_mm
            self._occupied.append(tbox)
            self._placed_leaders.append((req.item_id, dim_line))
            self._placed_linear_spans.setdefault((req.axis, req.side), []).append((lo, hi, offset))
            report.linear_dims.append(
                PlacedLinearDim(
                    item_id=req.item_id,
                    label=req.label,
                    p1=p1,
                    p2=p2,
                    axis=req.axis,
                    side=req.side,
                    lane_step=step,
                    dim_line_pos=round(pos, 4),
                    text_center=(round(tc[0], 4), round(tc[1], 4)),
                    text_outside=outside,
                    score=round(score, 4),
                    crossings=crossings,
                )
            )

    # ------------------------------------------------------------------
    # 3. Radial / diameter leader solver (with analytical circle clearance)
    # ------------------------------------------------------------------

    def place_radial_dims(self, requests: Sequence[RadialDimRequest], report: PlacementReport) -> None:
        angles = [a for a in range(15, 360, 15) if a % 90 != 0]
        stretches = (8.0, 14.0, 22.0, 32.0)

        for req in sorted(requests, key=lambda r: (r.priority, r.radius_mm)):
            th = req.text_height_mm or self.config.default_text_height_mm
            tw = estimate_text_width_mm(req.label, th, self.config)
            cx, cy = req.center
            r = req.radius_mm

            best: tuple[float, int, int, tuple[float, float], tuple[float, float], tuple[float, float], float, Polygon, LineString] | None = None
            for deg in angles:
                rad = math.radians(deg)
                ux, uy = math.cos(rad), math.sin(rad)
                tip = (cx + r * ux, cy + r * uy)

                # Build 3-vertex closed arrow polygon (4 mm length, 1.2 mm width) pointing at circle
                a_len, a_half = 4.0, 0.6
                px, py = -uy, ux
                arrow_verts = [
                    tip,
                    (tip[0] + a_len * ux + a_half * px, tip[1] + a_len * uy + a_half * py),
                    (tip[0] + a_len * ux - a_half * px, tip[1] + a_len * uy - a_half * py),
                ]
                # Analytical clearance check against all model circles
                blocked = False
                for mc_center, mc_r, mc_lw in self._model_circles:
                    is_self = math.hypot(mc_center[0] - cx, mc_center[1] - cy) <= 1e-4 and abs(mc_r - r) <= 1e-4
                    if not circle_arrow_clears_ring(arrow_verts, mc_center, mc_r, mc_lw, is_target_circle=is_self):
                        blocked = True
                        break
                if blocked:
                    continue

                # Compute ray exit distance from view_rect so text clears the view envelope
                v = req.view_rect
                tx = ((v.xmax - cx) / ux) if ux > 1e-9 else (((v.xmin - cx) / ux) if ux < -1e-9 else float("inf"))
                ty = ((v.ymax - cy) / uy) if uy > 1e-9 else (((v.ymin - cy) / uy) if uy < -1e-9 else float("inf"))
                exit_from_tip = max(0.0, min(tx, ty) - r)
                for stretch in stretches:
                    ray_len = exit_from_tip + stretch
                    elbow = (tip[0] + ray_len * ux, tip[1] + ray_len * uy)
                    sign_x = 1.0 if ux >= 0.0 else -1.0
                    shelf_end = (elbow[0] + sign_x * (tw + 2.0), elbow[1])
                    tc = (elbow[0] + sign_x * (tw / 2.0 + 1.0), elbow[1] + th * 0.65)
                    tbox = box(tc[0] - tw / 2.0, tc[1] - th / 2.0, tc[0] + tw / 2.0, tc[1] + th / 2.0)
                    leader = LineString([tip, elbow, shelf_end])

                    if not self.sheet_poly.contains(tbox) or not self.sheet_poly.covers(leader):
                        continue
                    if self._hits_occupied(tbox, self.config.text_obstacle_margin_mm):
                        continue

                    lx = self._count_leader_crossings(leader)
                    mx = self._count_model_crossings(leader)
                    # Favor ~45° diagonal rays
                    angle_pen = abs(abs(ux) - math.sqrt(0.5)) * self.config.weight_angle_deviation
                    score = (
                        stretch * 0.25
                        + angle_pen
                        + lx * self.config.weight_leader_crossing
                        + mx * self.config.weight_model_crossing
                    )
                    if best is None or score < best[0]:
                        best = (score, lx, mx, tip, elbow, tc, float(deg), tbox, leader)

            if best is None:
                report.unplaced.append(
                    PlacementConflict(
                        item_id=req.item_id,
                        kind="radial_dim",
                        reason="No clear radial ray found (blocked by obstacles or concentric rings).",
                    )
                )
                continue

            score, lx, mx, tip, elbow, tc, deg, tbox, leader = best
            self._occupied.append(tbox)
            self._placed_leaders.append((req.item_id, leader))
            report.radial_dims.append(
                PlacedRadialDim(
                    item_id=req.item_id,
                    label=req.label,
                    center=req.center,
                    radius_mm=r,
                    arrow_tip=(round(tip[0], 4), round(tip[1], 4)),
                    elbow=(round(elbow[0], 4), round(elbow[1], 4)),
                    text_center=(round(tc[0], 4), round(tc[1], 4)),
                    angle_deg=deg,
                    score=round(score, 4),
                    leader_crossings=lx,
                    model_crossings=mx,
                )
            )

    def audit_residual_crossings(self, report: PlacementReport) -> None:
        """Record any remaining pairwise leader-leader crossings after placement."""
        report.residual_crossings.clear()
        for i in range(len(self._placed_leaders)):
            id_a, line_a = self._placed_leaders[i]
            for j in range(i + 1, len(self._placed_leaders)):
                id_b, line_b = self._placed_leaders[j]
                if _segment_strictly_crosses(line_a, line_b):
                    report.residual_crossings.append({"a": id_a, "b": id_b})


def solve_sheet_labels(
    sheet_frame: Rect2D,
    *,
    exclusions: Sequence[Rect2D] = (),
    model_lines: Sequence[tuple[tuple[float, float], tuple[float, float]]] = (),
    model_circles: Sequence[tuple[tuple[float, float], float, float]] = (),
    callouts: Sequence[CalloutRequest] = (),
    linear_dims: Sequence[LinearDimRequest] = (),
    radial_dims: Sequence[RadialDimRequest] = (),
    config: PlacerConfig | None = None,
) -> PlacementReport:
    """High-level entry point: places linear dims, radial dims, then callout bubbles."""
    placer = LabelPlacer(
        sheet_frame,
        exclusions=exclusions,
        model_lines=model_lines,
        model_circles=model_circles,
        config=config,
    )
    report = PlacementReport()
    placer.place_linear_dims(linear_dims, report)
    placer.place_radial_dims(radial_dims, report)
    placer.place_callouts(callouts, report)
    placer.audit_residual_crossings(report)
    return report


def emit_callouts_to_dxf(
    msp: Any,
    callouts: Iterable[PlacedCallout],
    *,
    layer: str = "CALLOUTS",
    text_height_mm: float = 3.5,
) -> list[str]:
    """Render placed GB/T 10609.2 part callout bubbles and leaders into an ``ezdxf`` modelspace."""
    doc = msp.doc
    if layer not in doc.layers:
        doc.layers.add(layer, color=7)  # monochrome white/black
    handles: list[str] = []
    for c in callouts:
        l1 = msp.add_line(c.anchor, c.knee, dxfattribs={"layer": layer})
        # Stop leader at bubble circumference rather than center
        dx = c.bubble_center[0] - c.knee[0]
        dy = c.bubble_center[1] - c.knee[1]
        dist = math.hypot(dx, dy)
        if dist > c.bubble_radius_mm + MODEL_TOL_MM:
            end_pt = (
                c.bubble_center[0] - dx / dist * c.bubble_radius_mm,
                c.bubble_center[1] - dy / dist * c.bubble_radius_mm,
            )
            l2 = msp.add_line(c.knee, end_pt, dxfattribs={"layer": layer})
            handles.append(l2.dxf.handle)
        circle = msp.add_circle(c.bubble_center, c.bubble_radius_mm, dxfattribs={"layer": layer})
        txt = msp.add_text(
            c.label,
            dxfattribs={"layer": layer, "height": text_height_mm},
        )
        txt.set_placement(c.bubble_center, align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        handles.extend([l1.dxf.handle, circle.dxf.handle, txt.dxf.handle])
    return handles
