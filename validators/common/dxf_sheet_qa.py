"""Pure-ezdxf 2D DXF sheet-layout, text-overlap, and GB/T drafting-basics QA gate.

Designed as a lightweight, OCCT-free 2D counterpart to ``step_acceptance/``:
it audits paper-space layouts for hard geometric invariants (frame containment,
degenerate entities, finite coordinates) and calibrated drafting-standard
checks (GB/T 14689 binding margin, GB/T 10609.1 title-block geometry,
GB/T 14691 minimum text height, placeholder leaks, and approximate text
overlaps).

CLI usage::

    python3 -m validators.common.dxf_sheet_qa path/to/drawing.dxf --profile gbt --json
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import re
import sys
from typing import Any

import ezdxf


PLACEHOLDER_RE = re.compile(r"(?:\bTBD\b|\bTODO\b|\bXXX\b|待定|待补)", re.IGNORECASE)

# Standard GB/T 14689-2008 / GB/T 10609.1-2008 / GB/T 14691-1993 baselines (mm)
GBT_LEFT_BINDING_MARGIN_MM = 25.0
GBT_MIN_TEXT_HEIGHT_MM = 2.5
GBT_TITLE_BLOCK_WIDTH_MM = 180.0
GBT_TITLE_BLOCK_HEIGHT_MM = 56.0


@dataclass(frozen=True)
class Finding:
    severity: str  # "error" | "warning"
    code: str
    layout: str
    message: str
    details: dict[str, Any] | None = None


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0x3000 <= code <= 0x303F
        or 0xFF00 <= code <= 0xFFEF
    )


def _strip_mtext_codes(raw: str) -> str:
    # Remove common DXF MTEXT formatting escapes such as \P (newline), \H...;, \f...;
    text = raw.replace("\\P", "\n").replace("\\p", "\n")
    text = re.sub(r"\\[A-Za-z][^;]*;", "", text)
    text = text.replace("{", "").replace("}", "")
    return text.strip()


def _estimate_text_bbox(
    entity,
    *,
    ascii_width_factor: float = 0.62,
    cjk_width_factor: float = 1.0,
) -> tuple[str, tuple[float, float, float, float]] | None:
    """Estimate an axis-aligned 2D bounding box (x0, y0, x1, y1) for TEXT/MTEXT."""
    kind = entity.dxftype()
    if kind == "TEXT":
        raw = str(entity.dxf.text or "").strip()
        if not raw:
            return None
        height = float(entity.dxf.height or 0.0)
        insert = entity.dxf.insert
        x, y = float(insert.x), float(insert.y)
        rotation_deg = float(getattr(entity.dxf, "rotation", 0.0) or 0.0)
        lines = [raw]
    elif kind == "MTEXT":
        raw = _strip_mtext_codes(entity.plain_text() if hasattr(entity, "plain_text") else str(entity.text))
        if not raw:
            return None
        height = float(getattr(entity.dxf, "char_height", 0.0) or 0.0)
        insert = entity.dxf.insert
        x, y = float(insert.x), float(insert.y)
        rotation_deg = float(getattr(entity.dxf, "rotation", 0.0) or 0.0)
        lines = [ln for ln in raw.splitlines() if ln.strip()] or [raw]
    else:
        return None

    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(height)) or height <= 0:
        return None

    max_line_w = 0.0
    for ln in lines:
        w = sum(cjk_width_factor if _is_cjk(ch) else ascii_width_factor for ch in ln) * height
        if w > max_line_w:
            max_line_w = w
    total_h = height * (len(lines) + 0.35 * (len(lines) - 1))

    # Local corners relative to insertion point (MTEXT grows downward from top-left by default)
    if kind == "MTEXT":
        corners = [(0.0, 0.0), (max_line_w, 0.0), (max_line_w, -total_h), (0.0, -total_h)]
    else:
        halign = int(getattr(entity.dxf, "halign", 0) or 0)
        if halign == 1:  # center
            x_off = -max_line_w / 2.0
        elif halign == 2:  # right
            x_off = -max_line_w
        else:
            x_off = 0.0
        corners = [
            (x_off, 0.0),
            (x_off + max_line_w, 0.0),
            (x_off + max_line_w, total_h),
            (x_off, total_h),
        ]

    rad = math.radians(rotation_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    world_pts = [(x + cx * ca - cy * sa, y + cx * sa + cy * ca) for cx, cy in corners]
    xs = [pt[0] for pt in world_pts]
    ys = [pt[1] for pt in world_pts]
    return (raw, (min(xs), min(ys), max(xs), max(ys)))


def _closed_rect_bounds(entity) -> tuple[float, float, float, float] | None:
    """Return (x0, y0, x1, y1) if entity is a closed axis-aligned 4-vertex LWPOLYLINE."""
    if entity.dxftype() != "LWPOLYLINE" or not entity.closed:
        return None
    pts = [(float(p[0]), float(p[1])) for p in entity.get_points("xy")]
    if len(pts) < 4:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    if (x1 - x0) < 1e-3 or (y1 - y0) < 1e-3:
        return None
    # Verify vertices lie on the rectangle boundary
    for px, py in pts:
        on_x = abs(px - x0) < 1e-2 or abs(px - x1) < 1e-2
        on_y = abs(py - y0) < 1e-2 or abs(py - y1) < 1e-2
        if not (on_x and on_y):
            return None
    return (x0, y0, x1, y1)


def _detect_sheet_frame(layout) -> tuple[tuple[float, float, float, float] | None, tuple[float, float] | None]:
    """Detect (inner_frame_bbox, paper_size) from closed rectangular LWPOLYLINEs."""
    rects: list[tuple[float, float, float, float]] = []
    for entity in layout.query("LWPOLYLINE"):
        r = _closed_rect_bounds(entity)
        if r is not None:
            rects.append(r)

    if not rects:
        return None, None

    # Sort descending by area
    rects.sort(key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), reverse=True)
    largest = rects[0]
    w0, h0 = largest[2] - largest[0], largest[3] - largest[1]

    # Case 1: Both outer trim border (at ~0,0) and inner drawing frame exist
    if abs(largest[0]) < 1.0 and abs(largest[1]) < 1.0 and len(rects) >= 2:
        for cand in rects[1:]:
            cw, ch = cand[2] - cand[0], cand[3] - cand[1]
            if (
                cand[0] > largest[0] + 5.0
                and cand[1] > largest[1] + 2.0
                and cand[2] < largest[2] - 2.0
                and cand[3] < largest[3] - 2.0
                and cw > 0.75 * w0
                and ch > 0.75 * h0
            ):
                return cand, (w0, h0)

    # Case 2: Only inner drawing frame is drawn (e.g. cooler_drawing.py draws box(20, 10, 1159, 821))
    paper_size: tuple[float, float] | None = None
    try:
        pw = float(layout.dxf.paper_width)
        ph = float(layout.dxf.paper_height)
        if pw > 100 and ph > 100:
            paper_size = (pw, ph)
    except Exception:
        paper_size = None
    return largest, paper_size


def audit_layout(
    layout,
    *,
    profile: str = "gbt",
    frame_tol_mm: float = 0.5,
    overlap_tol_mm: float = 0.8,
) -> dict[str, Any]:
    """Run sheet-layout & drafting-basics QA checks on a single DXF layout."""
    findings: list[Finding] = []
    name = layout.name

    frame, paper_size = _detect_sheet_frame(layout)
    if frame is None:
        findings.append(
            Finding(
                severity="error",
                code="MISSING_SHEET_FRAME",
                layout=name,
                message="No closed rectangular sheet border LWPOLYLINE detected.",
            )
        )
    else:
        fx0, fy0, fx1, fy1 = frame
        # Check GB/T 14689 left binding margin (25 mm)
        if fx0 < GBT_LEFT_BINDING_MARGIN_MM - 0.1:
            findings.append(
                Finding(
                    severity="error" if profile == "gbt" else "warning",
                    code="LEFT_BINDING_MARGIN",
                    layout=name,
                    message=(
                        f"Left binding margin is {fx0:.1f} mm; "
                        f"GB/T 14689-2008 requires >= {GBT_LEFT_BINDING_MARGIN_MM:.0f} mm."
                    ),
                    details={"measured_mm": round(fx0, 2), "required_mm": GBT_LEFT_BINDING_MARGIN_MM},
                )
            )

        # Detect bottom-right title block candidate flush with (fx1, fy0)
        tb_rects = []
        for entity in layout.query("LWPOLYLINE"):
            r = _closed_rect_bounds(entity)
            if r is None or r == frame:
                continue
            if abs(r[2] - fx1) <= 1.0 and abs(r[1] - fy0) <= 1.0:
                rw, rh = r[2] - r[0], r[3] - r[1]
                if 100.0 <= rw <= 450.0 and 30.0 <= rh <= 120.0:
                    tb_rects.append((rw, rh, r))
        if tb_rects:
            # Smallest flush bottom-right envelope above 100x30 is the title block
            tb_rects.sort(key=lambda item: item[0] * item[1])
            tb_w, tb_h, _ = tb_rects[0]
            if (
                abs(tb_w - GBT_TITLE_BLOCK_WIDTH_MM) > 2.0
                or abs(tb_h - GBT_TITLE_BLOCK_HEIGHT_MM) > 2.0
            ):
                findings.append(
                    Finding(
                        severity="warning",
                        code="NONSTANDARD_TITLE_BLOCK",
                        layout=name,
                        message=(
                            f"Title block is {tb_w:.1f} x {tb_h:.1f} mm; "
                            f"GB/T 10609.1-2008 standard is {GBT_TITLE_BLOCK_WIDTH_MM:.0f} x {GBT_TITLE_BLOCK_HEIGHT_MM:.0f} mm."
                        ),
                        details={"width_mm": round(tb_w, 2), "height_mm": round(tb_h, 2)},
                    )
                )

    # 1. Check degenerate zero-length LINEs & non-finite coordinates
    zero_lines = 0
    for line in layout.query("LINE"):
        s, e = line.dxf.start, line.dxf.end
        coords = (s.x, s.y, e.x, e.y)
        if not all(math.isfinite(c) for c in coords):
            findings.append(
                Finding(
                    severity="error",
                    code="NON_FINITE_GEOMETRY",
                    layout=name,
                    message="LINE entity contains non-finite coordinates.",
                )
            )
            continue
        if math.hypot(e.x - s.x, e.y - s.y) < 1e-6:
            zero_lines += 1
    if zero_lines:
        findings.append(
            Finding(
                severity="error",
                code="ZERO_LENGTH_LINE",
                layout=name,
                message=f"Found {zero_lines} degenerate zero-length LINE entity(ies).",
                details={"count": zero_lines},
            )
        )

    # 2. Text checks: containment, min height, placeholder leaks, approximate overlap
    text_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    placeholder_hits: list[str] = []
    undersized_hits: list[dict[str, Any]] = []
    out_of_frame_hits: list[dict[str, Any]] = []

    for entity in layout.query("TEXT MTEXT"):
        est = _estimate_text_bbox(entity)
        if est is None:
            continue
        txt, (x0, y0, x1, y1) = est
        text_boxes.append((txt, (x0, y0, x1, y1)))

        h = float(
            entity.dxf.height
            if entity.dxftype() == "TEXT"
            else getattr(entity.dxf, "char_height", 0.0)
        )
        if h < GBT_MIN_TEXT_HEIGHT_MM - 1e-6:
            undersized_hits.append({"text": txt[:30], "height_mm": round(h, 2)})

        if PLACEHOLDER_RE.search(txt):
            placeholder_hits.append(txt[:40])

        if frame is not None:
            fx0, fy0, fx1, fy1 = frame
            if (
                x0 < fx0 - frame_tol_mm
                or x1 > fx1 + frame_tol_mm
                or y0 < fy0 - frame_tol_mm
                or y1 > fy1 + frame_tol_mm
            ):
                out_of_frame_hits.append(
                    {"text": txt[:30], "bbox": [round(v, 1) for v in (x0, y0, x1, y1)]}
                )

    if out_of_frame_hits:
        findings.append(
            Finding(
                severity="error",
                code="TEXT_OUT_OF_FRAME",
                layout=name,
                message=f"{len(out_of_frame_hits)} text entity(ies) extend outside the inner drawing frame.",
                details={"samples": out_of_frame_hits[:5], "count": len(out_of_frame_hits)},
            )
        )

    if undersized_hits:
        findings.append(
            Finding(
                severity="error" if profile == "gbt" else "warning",
                code="UNDERSIZED_TEXT",
                layout=name,
                message=(
                    f"{len(undersized_hits)} text entity(ies) have height < {GBT_MIN_TEXT_HEIGHT_MM:.1f} mm "
                    "(GB/T 14691-1993 minimum)."
                ),
                details={"samples": undersized_hits[:5], "count": len(undersized_hits)},
            )
        )

    if placeholder_hits:
        findings.append(
            Finding(
                severity="error" if profile == "gbt" else "warning",
                code="PLACEHOLDER_TEXT",
                layout=name,
                message=f"Found {len(placeholder_hits)} unreplaced placeholder text(s) (e.g. TBD/TODO/待定).",
                details={"samples": placeholder_hits[:5], "count": len(placeholder_hits)},
            )
        )

    # Pairwise calibrated text-overlap sweep (warning by default to avoid font-metric false positives)
    overlaps: list[dict[str, Any]] = []
    for i in range(len(text_boxes)):
        t1, (ax0, ay0, ax1, ay1) = text_boxes[i]
        for j in range(i + 1, len(text_boxes)):
            t2, (bx0, by0, bx1, by1) = text_boxes[j]
            ix = min(ax1, bx1) - max(ax0, bx0)
            iy = min(ay1, by1) - max(ay0, by0)
            if ix > overlap_tol_mm and iy > overlap_tol_mm:
                overlaps.append(
                    {"a": t1[:24], "b": t2[:24], "overlap_mm": [round(ix, 1), round(iy, 1)]}
                )
    if overlaps:
        findings.append(
            Finding(
                severity="warning",
                code="TEXT_OVERLAP",
                layout=name,
                message=f"Detected {len(overlaps)} estimated text-overlap pair(s) (> {overlap_tol_mm:g} mm).",
                details={"samples": overlaps[:5], "count": len(overlaps)},
            )
        )

    return {
        "layout": name,
        "frame_mm": [round(v, 2) for v in frame] if frame else None,
        "paper_size_mm": [round(v, 2) for v in paper_size] if paper_size else None,
        "text_count": len(text_boxes),
        "error_count": sum(1 for f in findings if f.severity == "error"),
        "warning_count": sum(1 for f in findings if f.severity == "warning"),
        "findings": [asdict(f) for f in findings],
    }


def audit_dxf_sheets(
    dxf_path: Path | str,
    *,
    profile: str = "gbt",
    include_model: bool = False,
    frame_tol_mm: float = 0.5,
    overlap_tol_mm: float = 0.8,
) -> dict[str, Any]:
    """Audit all paper-space layouts in a DXF file and return a structured QA report."""
    path = Path(dxf_path)
    if not path.exists():
        raise FileNotFoundError(f"DXF file not found: {path}")
    doc = ezdxf.readfile(str(path))
    insunits = int(doc.header.get("$INSUNITS", 0))

    doc_findings: list[Finding] = []
    if insunits != 4:
        doc_findings.append(
            Finding(
                severity="error",
                code="INVALID_UNITS",
                layout="DOCUMENT",
                message=f"DXF $INSUNITS is {insunits}; expected 4 (millimetres).",
            )
        )

    paper_layouts = [l for l in doc.layouts if l.name != "Model"]
    has_populated_sheet = any(len(l) > 0 for l in paper_layouts)

    layout_reports: list[dict[str, Any]] = []
    for layout in doc.layouts:
        if layout.name == "Model" and not include_model:
            continue
        # Ignore ezdxf's default empty "Layout1" tab when real populated sheets exist
        if layout.name == "Layout1" and len(layout) == 0 and has_populated_sheet:
            continue
        layout_reports.append(
            audit_layout(
                layout,
                profile=profile,
                frame_tol_mm=frame_tol_mm,
                overlap_tol_mm=overlap_tol_mm,
            )
        )

    if not layout_reports:
        doc_findings.append(
            Finding(
                severity="warning",
                code="NO_PAPERSPACE_LAYOUTS",
                layout="DOCUMENT",
                message="No paper-space layouts found; pass include_model=True to audit Model space.",
            )
        )

    total_errors = sum(1 for f in doc_findings if f.severity == "error") + sum(
        r["error_count"] for r in layout_reports
    )
    total_warnings = sum(1 for f in doc_findings if f.severity == "warning") + sum(
        r["warning_count"] for r in layout_reports
    )

    return {
        "file": str(path),
        "profile": profile,
        "insunits": insunits,
        "layout_count": len(layout_reports),
        "error_count": total_errors,
        "warning_count": total_warnings,
        "passed": total_errors == 0,
        "strict_passed": total_errors == 0 and total_warnings == 0,
        "document_findings": [asdict(f) for f in doc_findings],
        "layouts": layout_reports,
    }


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit 2D DXF paper-space layouts for frame containment, text overlap, and GB/T basics."
    )
    parser.add_argument("dxf_path", type=Path, help="Path to the .dxf file to audit")
    parser.add_argument(
        "--profile",
        choices=("gbt", "review"),
        default="gbt",
        help="Validation profile: 'gbt' enforces GB/T margins/text height/placeholders as errors; 'review' treats them as warnings.",
    )
    parser.add_argument("--include-model", action="store_true", help="Also audit Model space.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any warnings are present.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print structured JSON report.")
    args = parser.parse_args(argv)

    report = audit_dxf_sheets(
        args.dxf_path,
        profile=args.profile,
        include_model=args.include_model,
    )
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if (report["strict_passed"] if args.strict else report["passed"]) else "FAIL"
        print(
            f"[{status}] {report['file']} (profile={report['profile']}, "
            f"layouts={report['layout_count']}, errors={report['error_count']}, warnings={report['warning_count']})"
        )
        for item in report["document_findings"]:
            print(f"  - [{item['severity'].upper()}] {item['code']}: {item['message']}")
        for lr in report["layouts"]:
            print(f"  Layout '{lr['layout']}': texts={lr['text_count']}, errors={lr['error_count']}, warnings={lr['warning_count']}")
            for item in lr["findings"]:
                print(f"    * [{item['severity'].upper()}] {item['code']}: {item['message']}")

    ok = report["strict_passed"] if args.strict else report["passed"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_cli())
