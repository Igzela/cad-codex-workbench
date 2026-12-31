"""Clean-room DXF structural & ink-crossing linter + multiplicity-preserving geometric diff.

Pure Python (`ezdxf` + `shapely`, zero OCCT dependency). Provides two composable CI gates:

1. `lint_dxf(...)` — Fail-closed rendered-entity linter anchored in model-space `float64`
   coordinates with SHA-256 input digest:
   - `unit-assumed`: `$INSUNITS == 0` (unspecified drawing units).
   - `layer-zero`: geometry placed directly on default layer `"0"`.
   - `empty-geometry`: zero-length lines, non-positive radii, or degenerate polylines.
   - `unclosed-polyline`: open `LWPOLYLINE` with start/end gap <= `unclosed_gap_tol_mm`.
   - `duplicate-geometry`: duplicate/overlapping `LINE`, `CIRCLE`, `ARC`, or `LWPOLYLINE`
     detected via `STRtree` + Euclidean/Hausdorff tolerance.
   - `annotation-ink-overlap`: line segments running >= `min_ink_overlap_mm` (default 0.5 mm)
     through `TEXT`/`MTEXT` bounding polygons.
   - `leader-centerline-overlap`: collinear overlap > 0.5 mm with centerline entities
     (transverse crossings are intentionally ignored).
   - Fail-closed `metric_errors` channel: any rule exception records a failure and never
     silently passes.

2. `diff_dxf(before, after, ...)` — Multiplicity-preserving geometric DXF revision diff:
   - Expands `INSERT` blocks via `virtual_entities()` and fails closed (`complete=False`)
     when unsupported entities or external XREFs are present.
   - Matches entities geometrically first using Euclidean tolerance (eliminating rounding-
     boundary drift) while preserving duplicate multiplicity.
   - Supports a 7-bit appearance bitmask (`color`, `layer`, `linetype`, `ltscale`,
     `lineweight`, `transparency`, `thickness`).
   - Uses DXF `handle` strictly as a secondary hint to pair removed + added items into
     `modified` records.
   - Clusters changed bounding boxes into oriented revision-cloud polygons (CCW exterior,
     CW interior holes) via `shapely.ops.unary_union`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any, Callable, Iterable, Literal, Sequence

import ezdxf
from ezdxf import recover
from ezdxf.document import Drawing
from shapely.geometry import LineString, MultiPolygon, Polygon, box as shapely_box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.strtree import STRtree

Severity = Literal["error", "warning", "advisory"]

# 7-bit appearance comparison bitmask
APPEARANCE_COLOR: int = 1
APPEARANCE_LAYER: int = 2
APPEARANCE_LTYPE: int = 4
APPEARANCE_LTSCALE: int = 8
APPEARANCE_LWEIGHT: int = 16
APPEARANCE_TRANSPARENCY: int = 32
APPEARANCE_THICKNESS: int = 64
APPEARANCE_ALL: int = 127

SUPPORTED_GEOM_TYPES: frozenset[str] = frozenset(
    {"LINE", "CIRCLE", "ARC", "LWPOLYLINE", "POLYLINE", "TEXT", "MTEXT"}
)


@dataclass(frozen=True)
class LintFinding:
    """Single lint defect anchored strictly in model-space float64 coordinates."""

    rule_id: str
    severity: Severity
    message: str
    layer: str
    handle: str
    anchor_xy: tuple[float, float]
    bbox: tuple[float, float, float, float]


@dataclass(frozen=True)
class CloudPolygon:
    """Oriented revision-cloud / defect-cluster polygon (CCW exterior, CW holes)."""

    exterior: list[tuple[float, float]]
    holes: list[list[tuple[float, float]]]
    area: float
    bbox: tuple[float, float, float, float]


@dataclass(frozen=True)
class LintReport:
    """Structured fail-closed DXF lint result."""

    source_path: str | None
    sha256: str | None
    entity_count: int
    recover_errors: int
    conforms: bool
    findings: list[LintFinding]
    advisories: list[LintFinding]
    metric_errors: list[str]
    defect_clouds: list[CloudPolygon]

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "warning")

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "sha256": self.sha256,
            "entity_count": self.entity_count,
            "recover_errors": self.recover_errors,
            "conforms": self.conforms,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "findings": [asdict(f) for f in self.findings],
            "advisories": [asdict(a) for a in self.advisories],
            "metric_errors": list(self.metric_errors),
            "defect_clouds": [asdict(c) for c in self.defect_clouds],
        }


@dataclass(frozen=True)
class DiffItem:
    """Single added, removed, or modified entity in a geometric DXF diff."""

    status: Literal["added", "removed", "modified"]
    dxftype: str
    handle: str
    layer: str
    bbox: tuple[float, float, float, float]
    detail: str = ""


@dataclass(frozen=True)
class DiffReport:
    """Multiplicity-preserving geometric + appearance DXF revision diff report."""

    before_sha256: str | None
    after_sha256: str | None
    complete: bool
    identical: bool
    matched_count: int
    added: list[DiffItem]
    removed: list[DiffItem]
    modified: list[DiffItem]
    unsupported_entities: list[str]
    revision_clouds: list[CloudPolygon]

    def to_dict(self) -> dict[str, Any]:
        return {
            "before_sha256": self.before_sha256,
            "after_sha256": self.after_sha256,
            "complete": self.complete,
            "identical": self.identical,
            "matched_count": self.matched_count,
            "added": [asdict(i) for i in self.added],
            "removed": [asdict(i) for i in self.removed],
            "modified": [asdict(i) for i in self.modified],
            "unsupported_entities": list(self.unsupported_entities),
            "revision_clouds": [asdict(c) for c in self.revision_clouds],
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_doc(source: str | Path | Drawing) -> tuple[Drawing, int, str | None, str | None]:
    if isinstance(source, Drawing):
        return source, 0, None, None
    p = Path(source)
    digest = _sha256_file(p)
    doc, auditor = recover.readfile(p)
    return doc, len(auditor.errors), str(p), digest


def _iter_visible_entities(doc: Drawing) -> tuple[list[Any], list[str]]:
    """Expand modelspace entities including non-XREF INSERT blocks; flag unsupported ones."""
    entities: list[Any] = []
    unsupported: list[str] = []

    def _visit(entity: Any, depth: int = 0) -> None:
        if depth > 8:
            unsupported.append(f"DEEP_INSERT:{entity.dxf.get('handle', '')}")
            return
        etype = entity.dxftype()
        if etype == "INSERT":
            blk_name = entity.dxf.get("name", "")
            blk = doc.blocks.get(blk_name)
            if blk is None or getattr(blk, "is_xref", False):
                unsupported.append(f"XREF_OR_MISSING_BLOCK:{blk_name}")
                return
            for child in entity.virtual_entities():
                _visit(child, depth + 1)
            return
        if etype in SUPPORTED_GEOM_TYPES:
            entities.append(entity)
        else:
            unsupported.append(f"{etype}:{entity.dxf.get('handle', '')}")

    for e in doc.modelspace():
        _visit(e)
    return entities, unsupported


def _estimate_text_polygon(entity: Any) -> Polygon | None:
    """Estimate a conservative model-space bounding polygon for TEXT / MTEXT."""
    etype = entity.dxftype()
    if etype == "TEXT":
        raw = str(entity.dxf.get("text", "") or "").strip()
        if not raw:
            return None
        h = max(float(entity.dxf.get("height", 2.5) or 2.5), 0.5)
        ins = entity.dxf.get("insert", (0.0, 0.0, 0.0))
        x0, y0 = float(ins[0]), float(ins[1])
        # CJK characters ~1.0h wide, ASCII ~0.65h wide
        width = sum(1.0 * h if ord(ch) > 127 else 0.65 * h for ch in raw)
        return shapely_box(x0, y0, x0 + max(width, h * 0.5), y0 + h)
    if etype == "MTEXT":
        raw = str(entity.plain_text() if hasattr(entity, "plain_text") else entity.text or "").strip()
        if not raw:
            return None
        h = max(float(entity.dxf.get("char_height", 2.5) or 2.5), 0.5)
        ins = entity.dxf.get("insert", (0.0, 0.0, 0.0))
        x0, y0 = float(ins[0]), float(ins[1])
        lines = [ln for ln in raw.splitlines() if ln.strip()] or [raw]
        max_w = max(sum(1.0 * h if ord(ch) > 127 else 0.65 * h for ch in ln) for ln in lines)
        total_h = len(lines) * h * 1.35
        return shapely_box(x0, y0 - total_h, x0 + max(max_w, h * 0.5), y0)
    return None


def _entity_to_linestring(entity: Any) -> LineString | None:
    etype = entity.dxftype()
    if etype == "LINE":
        s, e = entity.dxf.start, entity.dxf.end
        p0, p1 = (float(s.x), float(s.y)), (float(e.x), float(e.y))
        if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 1e-9:
            return None
        return LineString([p0, p1])
    if etype == "LWPOLYLINE":
        pts = [(float(p[0]), float(p[1])) for p in entity.get_points("xy")]
        if len(pts) < 2:
            return None
        if entity.closed and pts[0] != pts[-1]:
            pts.append(pts[0])
        ls = LineString(pts)
        return ls if ls.length > 1e-9 else None
    if etype == "CIRCLE":
        c = entity.dxf.center
        r = float(entity.dxf.radius)
        if r <= 1e-9:
            return None
        pts = [
            (float(c.x) + r * math.cos(2.0 * math.pi * i / 36.0), float(c.y) + r * math.sin(2.0 * math.pi * i / 36.0))
            for i in range(37)
        ]
        return LineString(pts)
    if etype == "ARC":
        c = entity.dxf.center
        r = float(entity.dxf.radius)
        if r <= 1e-9:
            return None
        a0 = math.radians(float(entity.dxf.start_angle))
        a1 = math.radians(float(entity.dxf.end_angle))
        if a1 <= a0:
            a1 += 2.0 * math.pi
        steps = max(8, int(math.ceil((a1 - a0) / (math.pi / 18.0))))
        pts = [
            (
                float(c.x) + r * math.cos(a0 + (a1 - a0) * i / steps),
                float(c.y) + r * math.sin(a0 + (a1 - a0) * i / steps),
            )
            for i in range(steps + 1)
        ]
        return LineString(pts)
    return None


def _entity_bbox(entity: Any) -> tuple[float, float, float, float]:
    etype = entity.dxftype()
    if etype in ("TEXT", "MTEXT"):
        poly = _estimate_text_polygon(entity)
        if poly is not None:
            return tuple(float(v) for v in poly.bounds)  # type: ignore[return-value]
    ls = _entity_to_linestring(entity)
    if ls is not None:
        return tuple(float(v) for v in ls.bounds)  # type: ignore[return-value]
    return (0.0, 0.0, 0.0, 0.0)


def _bbox_center(b: tuple[float, float, float, float]) -> tuple[float, float]:
    return (0.5 * (b[0] + b[2]), 0.5 * (b[1] + b[3]))


def _is_centerline(entity: Any) -> bool:
    layer = str(entity.dxf.get("layer", "")).upper()
    ltype = str(entity.dxf.get("linetype", "")).upper()
    return ("CENTER" in layer) or ("CENTRE" in layer) or ("CENTER" in ltype)


def build_revision_clouds(
    bboxes: Sequence[tuple[float, float, float, float]],
    *,
    margin_mm: float = 5.0,
) -> list[CloudPolygon]:
    """Merge margin-expanded bounding boxes into oriented revision-cloud polygons.

    Returns polygons with CCW exterior rings and CW interior hole rings.
    """
    if not bboxes:
        return []
    boxes = [
        shapely_box(b[0] - margin_mm, b[1] - margin_mm, b[2] + margin_mm, b[3] + margin_mm)
        for b in bboxes
    ]
    merged = unary_union(boxes)
    polys: list[Polygon] = []
    if isinstance(merged, Polygon):
        polys = [merged]
    elif isinstance(merged, MultiPolygon):
        polys = list(merged.geoms)
    else:
        polys = [g for g in getattr(merged, "geoms", []) if isinstance(g, Polygon)]

    clouds: list[CloudPolygon] = []
    for poly in polys:
        # orient(poly, sign=1.0) guarantees CCW exterior and CW holes
        oriented = orient(poly, sign=1.0)
        ext = [(round(float(x), 4), round(float(y), 4)) for x, y in oriented.exterior.coords]
        holes = [
            [(round(float(x), 4), round(float(y), 4)) for x, y in ring.coords]
            for ring in oriented.interiors
        ]
        b = tuple(round(float(v), 4) for v in oriented.bounds)
        clouds.append(
            CloudPolygon(
                exterior=ext,
                holes=holes,
                area=round(float(oriented.area), 4),
                bbox=b,  # type: ignore[arg-type]
            )
        )
    clouds.sort(key=lambda c: (c.bbox[0], c.bbox[1], -c.area))
    return clouds


def _geoms_duplicate(e1: Any, e2: Any, tol_mm: float) -> bool:
    """Euclidean-tolerance geometric equivalence check for two DXF entities."""
    t1, t2 = e1.dxftype(), e2.dxftype()
    if t1 != t2:
        return False
    if t1 == "CIRCLE":
        c1, c2 = e1.dxf.center, e2.dxf.center
        return (
            math.hypot(float(c1.x) - float(c2.x), float(c1.y) - float(c2.y)) <= tol_mm
            and abs(float(e1.dxf.radius) - float(e2.dxf.radius)) <= tol_mm
        )
    if t1 == "LINE":
        a0, a1 = (float(e1.dxf.start.x), float(e1.dxf.start.y)), (float(e1.dxf.end.x), float(e1.dxf.end.y))
        b0, b1 = (float(e2.dxf.start.x), float(e2.dxf.start.y)), (float(e2.dxf.end.x), float(e2.dxf.end.y))
        direct = math.hypot(a0[0] - b0[0], a0[1] - b0[1]) <= tol_mm and math.hypot(a1[0] - b1[0], a1[1] - b1[1]) <= tol_mm
        rev = math.hypot(a0[0] - b1[0], a0[1] - b1[1]) <= tol_mm and math.hypot(a1[0] - b0[0], a1[1] - b0[1]) <= tol_mm
        return direct or rev
    if t1 in ("TEXT", "MTEXT"):
        s1 = str(e1.dxf.get("text", "") if t1 == "TEXT" else (e1.plain_text() if hasattr(e1, "plain_text") else e1.text))
        s2 = str(e2.dxf.get("text", "") if t2 == "TEXT" else (e2.plain_text() if hasattr(e2, "plain_text") else e2.text))
        if s1.strip() != s2.strip():
            return False
        p1, p2 = e1.dxf.get("insert", (0.0, 0.0)), e2.dxf.get("insert", (0.0, 0.0))
        return math.hypot(float(p1[0]) - float(p2[0]), float(p1[1]) - float(p2[1])) <= tol_mm

    ls1 = _entity_to_linestring(e1)
    ls2 = _entity_to_linestring(e2)
    if ls1 is None or ls2 is None:
        return False
    return float(ls1.hausdorff_distance(ls2)) <= tol_mm


def lint_dxf(
    source: str | Path | Drawing,
    *,
    dup_tol_mm: float = 1e-3,
    unclosed_gap_tol_mm: float = 0.5,
    min_ink_overlap_mm: float = 0.5,
    min_centerline_overlap_mm: float = 0.5,
    cloud_margin_mm: float = 5.0,
    strict_warnings: bool = False,
) -> LintReport:
    """Run deterministic structural & ink-crossing QA checks on a DXF file or Drawing."""
    doc, recover_errors, src_path, digest = _load_doc(source)
    entities, unsupported = _iter_visible_entities(doc)

    findings: list[LintFinding] = []
    advisories: list[LintFinding] = []
    metric_errors: list[str] = []

    if unsupported:
        advisories.append(
            LintFinding(
                rule_id="unsupported-entities",
                severity="advisory",
                message=f"Found {len(unsupported)} non-primitive or XREF entities skipped by geometric rules.",
                layer="",
                handle="",
                anchor_xy=(0.0, 0.0),
                bbox=(0.0, 0.0, 0.0, 0.0),
            )
        )

    def _run_rule(name: str, fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception as exc:  # fail-closed: never silently skip a broken rule
            metric_errors.append(f"{name}: {type(exc).__name__}: {exc}")

    # Rule 1: unit-assumed
    def _check_units() -> None:
        insunits = int(doc.header.get("$INSUNITS", 0) or 0)
        if insunits == 0:
            findings.append(
                LintFinding(
                    rule_id="unit-assumed",
                    severity="warning",
                    message="$INSUNITS is 0 (unitless); GB/T drawings require explicit millimeters ($INSUNITS=4).",
                    layer="",
                    handle="",
                    anchor_xy=(0.0, 0.0),
                    bbox=(0.0, 0.0, 0.0, 0.0),
                )
            )

    # Rule 2: layer-zero & Rule 3: empty-geometry & Rule 4: unclosed-polyline
    def _check_entity_basics() -> None:
        for e in entities:
            etype = e.dxftype()
            layer = str(e.dxf.get("layer", "0"))
            handle = str(e.dxf.get("handle", ""))
            bbox = _entity_bbox(e)
            anchor = _bbox_center(bbox)

            if layer == "0":
                findings.append(
                    LintFinding(
                        rule_id="layer-zero",
                        severity="warning",
                        message=f"{etype} placed directly on layer '0'; assign a semantic engineering layer.",
                        layer=layer,
                        handle=handle,
                        anchor_xy=anchor,
                        bbox=bbox,
                    )
                )

            if etype == "LINE":
                s, end = e.dxf.start, e.dxf.end
                if math.hypot(float(end.x) - float(s.x), float(end.y) - float(s.y)) <= 1e-6:
                    findings.append(
                        LintFinding(
                            rule_id="empty-geometry",
                            severity="error",
                            message="Zero-length LINE entity.",
                            layer=layer,
                            handle=handle,
                            anchor_xy=(float(s.x), float(s.y)),
                            bbox=(float(s.x), float(s.y), float(s.x), float(s.y)),
                        )
                    )
            elif etype in ("CIRCLE", "ARC"):
                if float(e.dxf.radius) <= 1e-6:
                    c = e.dxf.center
                    findings.append(
                        LintFinding(
                            rule_id="empty-geometry",
                            severity="error",
                            message=f"Non-positive radius {etype} entity.",
                            layer=layer,
                            handle=handle,
                            anchor_xy=(float(c.x), float(c.y)),
                            bbox=(float(c.x), float(c.y), float(c.x), float(c.y)),
                        )
                    )
            elif etype == "LWPOLYLINE":
                pts = [(float(p[0]), float(p[1])) for p in e.get_points("xy")]
                if len(pts) < 2:
                    findings.append(
                        LintFinding(
                            rule_id="empty-geometry",
                            severity="error",
                            message="Degenerate LWPOLYLINE with fewer than 2 vertices.",
                            layer=layer,
                            handle=handle,
                            anchor_xy=anchor,
                            bbox=bbox,
                        )
                    )
                elif not e.closed and len(pts) >= 3:
                    gap = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1])
                    if gap <= unclosed_gap_tol_mm:
                        findings.append(
                            LintFinding(
                                rule_id="unclosed-polyline",
                                severity="warning",
                                message=f"Near-closed LWPOLYLINE (endpoint gap {gap:.4f} mm) is not marked closed.",
                                layer=layer,
                                handle=handle,
                                anchor_xy=pts[0],
                                bbox=bbox,
                            )
                        )

    # Rule 5: duplicate-geometry (STRtree accelerated)
    def _check_duplicates() -> None:
        geom_items: list[tuple[Any, Any]] = []
        for e in entities:
            if e.dxftype() in ("LINE", "CIRCLE", "ARC", "LWPOLYLINE"):
                ls = _entity_to_linestring(e)
                if ls is not None:
                    geom_items.append((e, ls))
        if len(geom_items) < 2:
            return
        tree = STRtree([g for _, g in geom_items])
        seen_pairs: set[tuple[int, int]] = set()
        for idx, (e1, g1) in enumerate(geom_items):
            candidates = tree.query(g1.buffer(dup_tol_mm))
            for cand_idx in candidates:
                j = int(cand_idx)
                if j <= idx or (idx, j) in seen_pairs:
                    continue
                seen_pairs.add((idx, j))
                e2, _ = geom_items[j]
                if _geoms_duplicate(e1, e2, dup_tol_mm):
                    bbox = _entity_bbox(e2)
                    findings.append(
                        LintFinding(
                            rule_id="duplicate-geometry",
                            severity="error",
                            message=f"Duplicate overlapping {e2.dxftype()} on layer '{e2.dxf.get('layer', '0')}'.",
                            layer=str(e2.dxf.get("layer", "0")),
                            handle=str(e2.dxf.get("handle", "")),
                            anchor_xy=_bbox_center(bbox),
                            bbox=bbox,
                        )
                    )

    # Rule 6: annotation-ink-overlap (strokes >= min_ink_overlap_mm cutting through text)
    def _check_ink_overlap() -> None:
        text_polys: list[tuple[Any, Polygon]] = []
        strokes: list[tuple[Any, LineString]] = []
        for e in entities:
            if e.dxftype() in ("TEXT", "MTEXT"):
                poly = _estimate_text_polygon(e)
                if poly is not None:
                    text_polys.append((e, poly))
            elif e.dxftype() in ("LINE", "LWPOLYLINE"):
                ls = _entity_to_linestring(e)
                if ls is not None:
                    strokes.append((e, ls))
        if not text_polys or not strokes:
            return
        stroke_tree = STRtree([ls for _, ls in strokes])
        for te, tpoly in text_polys:
            for s_idx in stroke_tree.query(tpoly):
                se, sls = strokes[int(s_idx)]
                inter = sls.intersection(tpoly)
                if inter.is_empty:
                    continue
                if float(inter.length) >= min_ink_overlap_mm:
                    b = tuple(float(v) for v in tpoly.bounds)
                    findings.append(
                        LintFinding(
                            rule_id="annotation-ink-overlap",
                            severity="error",
                            message=(
                                f"Linework ({se.dxftype()} on '{se.dxf.get('layer', '0')}') crosses "
                                f"through text by {inter.length:.2f} mm (>= {min_ink_overlap_mm:.2f} mm)."
                            ),
                            layer=str(te.dxf.get("layer", "0")),
                            handle=str(te.dxf.get("handle", "")),
                            anchor_xy=_bbox_center(b),  # type: ignore[arg-type]
                            bbox=b,  # type: ignore[arg-type]
                        )
                    )

    # Rule 7: leader-centerline-overlap (collinear > 0.5 mm only; ignore transverse crossings)
    def _check_centerline_overlap() -> None:
        centerlines: list[tuple[Any, LineString]] = []
        other_lines: list[tuple[Any, LineString]] = []
        for e in entities:
            if e.dxftype() != "LINE":
                continue
            ls = _entity_to_linestring(e)
            if ls is None:
                continue
            if _is_centerline(e):
                centerlines.append((e, ls))
            else:
                other_lines.append((e, ls))
        if not centerlines or not other_lines:
            return
        cl_tree = STRtree([ls for _, ls in centerlines])
        for oe, ols in other_lines:
            for c_idx in cl_tree.query(ols.buffer(0.05)):
                ce, cls = centerlines[int(c_idx)]
                # Check collinearity via buffered intersection length
                inter = ols.intersection(cls.buffer(0.05))
                if float(inter.length) > min_centerline_overlap_mm:
                    b = tuple(float(v) for v in inter.bounds)
                    findings.append(
                        LintFinding(
                            rule_id="leader-centerline-overlap",
                            severity="warning",
                            message=(
                                f"Line on '{oe.dxf.get('layer', '0')}' runs collinearly along centerline "
                                f"'{ce.dxf.get('layer', '0')}' for {inter.length:.2f} mm."
                            ),
                            layer=str(oe.dxf.get("layer", "0")),
                            handle=str(oe.dxf.get("handle", "")),
                            anchor_xy=_bbox_center(b),  # type: ignore[arg-type]
                            bbox=b,  # type: ignore[arg-type]
                        )
                    )

    _run_rule("unit-assumed", _check_units)
    _run_rule("entity-basics", _check_entity_basics)
    _run_rule("duplicate-geometry", _check_duplicates)
    _run_rule("annotation-ink-overlap", _check_ink_overlap)
    _run_rule("leader-centerline-overlap", _check_centerline_overlap)

    defect_boxes = [f.bbox for f in findings if f.bbox != (0.0, 0.0, 0.0, 0.0)]
    clouds = build_revision_clouds(defect_boxes, margin_mm=cloud_margin_mm)

    has_hard_fail = (
        recover_errors > 0
        or len(metric_errors) > 0
        or any(f.severity == "error" for f in findings)
        or (strict_warnings and any(f.severity == "warning" for f in findings))
    )

    return LintReport(
        source_path=src_path,
        sha256=digest,
        entity_count=len(entities),
        recover_errors=recover_errors,
        conforms=not has_hard_fail,
        findings=findings,
        advisories=advisories,
        metric_errors=metric_errors,
        defect_clouds=clouds,
    )


def _appearance_key(entity: Any, mask: int) -> tuple[Any, ...]:
    vals: list[Any] = []
    if mask & APPEARANCE_COLOR:
        vals.append(int(entity.dxf.get("color", 256)))
    if mask & APPEARANCE_LAYER:
        vals.append(str(entity.dxf.get("layer", "0")))
    if mask & APPEARANCE_LTYPE:
        vals.append(str(entity.dxf.get("linetype", "BYLAYER")).upper())
    if mask & APPEARANCE_LTSCALE:
        vals.append(round(float(entity.dxf.get("ltscale", 1.0) or 1.0), 4))
    if mask & APPEARANCE_LWEIGHT:
        vals.append(int(entity.dxf.get("lineweight", -1)))
    if mask & APPEARANCE_TRANSPARENCY:
        vals.append(entity.dxf.get("transparency", 0))
    if mask & APPEARANCE_THICKNESS:
        vals.append(round(float(entity.dxf.get("thickness", 0.0) or 0.0), 4))
    return tuple(vals)


def diff_dxf(
    before: str | Path | Drawing,
    after: str | Path | Drawing,
    *,
    tol_mm: float = 1e-3,
    appearance_mask: int = APPEARANCE_ALL,
    cloud_margin_mm: float = 5.0,
) -> DiffReport:
    """Multiplicity-preserving geometric + appearance diff between two DXF drawings.

    - Matches entities geometrically first (within `tol_mm`), preserving duplicate multiplicity.
    - Respects 7-bit `appearance_mask` when determining exact matches.
    - Uses DXF `handle` strictly as a secondary hint to pair unmatched removed + added items
      into `modified` records.
    - Fails closed (`complete=False`) if unsupported entities or XREFs appear in either file.
    """
    doc_a, _, _, sha_a = _load_doc(before)
    doc_b, _, _, sha_b = _load_doc(after)
    ents_a, unsup_a = _iter_visible_entities(doc_a)
    ents_b, unsup_b = _iter_visible_entities(doc_b)
    unsupported = [f"before:{u}" for u in unsup_a] + [f"after:{u}" for u in unsup_b]

    # Spatial index over `after` entities for fast Euclidean geometric matching
    b_boxes = [shapely_box(*_entity_bbox(e)).buffer(max(tol_mm, 1e-4)) for e in ents_b]
    b_tree = STRtree(b_boxes) if b_boxes else None
    b_used = [False] * len(ents_b)
    a_matched = [False] * len(ents_a)
    matched_count = 0

    # Pass 1: Exact geometry + appearance match (preserving multiplicity!)
    if b_tree is not None:
        for i, ea in enumerate(ents_a):
            qa = shapely_box(*_entity_bbox(ea)).buffer(max(tol_mm, 1e-4))
            app_a = _appearance_key(ea, appearance_mask)
            for j_raw in b_tree.query(qa):
                j = int(j_raw)
                if b_used[j]:
                    continue
                eb = ents_b[j]
                if _geoms_duplicate(ea, eb, tol_mm) and _appearance_key(eb, appearance_mask) == app_a:
                    a_matched[i] = True
                    b_used[j] = True
                    matched_count += 1
                    break

    modified: list[DiffItem] = []

    # Pass 2: Same geometry, changed appearance -> modified
    if b_tree is not None:
        for i, ea in enumerate(ents_a):
            if a_matched[i]:
                continue
            qa = shapely_box(*_entity_bbox(ea)).buffer(max(tol_mm, 1e-4))
            for j_raw in b_tree.query(qa):
                j = int(j_raw)
                if b_used[j]:
                    continue
                eb = ents_b[j]
                if _geoms_duplicate(ea, eb, tol_mm):
                    a_matched[i] = True
                    b_used[j] = True
                    modified.append(
                        DiffItem(
                            status="modified",
                            dxftype=eb.dxftype(),
                            handle=str(eb.dxf.get("handle", "")),
                            layer=str(eb.dxf.get("layer", "0")),
                            bbox=_entity_bbox(eb),
                            detail="appearance_changed",
                        )
                    )
                    break

    # Pass 3: Secondary handle hint pairing remaining removed + added of same type -> modified
    rem_by_handle: dict[str, list[int]] = {}
    for i, ea in enumerate(ents_a):
        if not a_matched[i]:
            h = str(ea.dxf.get("handle", ""))
            if h:
                rem_by_handle.setdefault(h, []).append(i)

    for j, eb in enumerate(ents_b):
        if b_used[j]:
            continue
        h = str(eb.dxf.get("handle", ""))
        if h and rem_by_handle.get(h):
            cand_i = rem_by_handle[h][0]
            if ents_a[cand_i].dxftype() == eb.dxftype():
                rem_by_handle[h].pop(0)
                a_matched[cand_i] = True
                b_used[j] = True
                modified.append(
                    DiffItem(
                        status="modified",
                        dxftype=eb.dxftype(),
                        handle=h,
                        layer=str(eb.dxf.get("layer", "0")),
                        bbox=_entity_bbox(eb),
                        detail="geometry_changed_by_handle",
                    )
                )

    removed = [
        DiffItem(
            status="removed",
            dxftype=ea.dxftype(),
            handle=str(ea.dxf.get("handle", "")),
            layer=str(ea.dxf.get("layer", "0")),
            bbox=_entity_bbox(ea),
        )
        for i, ea in enumerate(ents_a)
        if not a_matched[i]
    ]
    added = [
        DiffItem(
            status="added",
            dxftype=eb.dxftype(),
            handle=str(eb.dxf.get("handle", "")),
            layer=str(eb.dxf.get("layer", "0")),
            bbox=_entity_bbox(eb),
        )
        for j, eb in enumerate(ents_b)
        if not b_used[j]
    ]

    change_boxes = [item.bbox for item in (added + removed + modified)]
    clouds = build_revision_clouds(change_boxes, margin_mm=cloud_margin_mm)
    complete = len(unsupported) == 0
    identical = complete and (len(added) == 0 and len(removed) == 0 and len(modified) == 0)

    return DiffReport(
        before_sha256=sha_a,
        after_sha256=sha_b,
        complete=complete,
        identical=identical,
        matched_count=matched_count,
        added=added,
        removed=removed,
        modified=modified,
        unsupported_entities=unsupported,
        revision_clouds=clouds,
    )


def export_report_json_atomic(report: LintReport | DiffReport, target_path: str | Path) -> Path:
    """Atomically write a LintReport or DiffReport JSON file (`tmp -> fsync -> os.replace`)."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return target
