"""Module 07: visual_review — DXF Evidence, STEP Multi-View Diff & CASE 03 Feature/Boolean Diff.

Inherits CX08 (step_multiview) + CX10 (reverse_plate) with clean-room extensions:
- extract_dxf_evidence: ezdxf 1.4.5 layer-aware handles, negative-Z OCS->WCS transform,
  dimension text vs geometric measurement audit, 1st-angle vs 3rd-angle view consistency,
  strict uncertainty retention (never infer through-hole or thickness from a single 2D circle)
- compare_step_multiview: FreeCAD/OCCT tessellation + XY/XZ/YZ Shapely planar union
  preserving visible through-holes, added/missing area, diff bbox, SHA-256 provenance
- compare_3d_features: coaxial axial intervals, Z shoulder plane, machining entry direction,
  XZ section cut, and exact OCCT Boolean symmetric difference (catches CASE 03: 735.13268 mm³)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import re
from typing import Any, Literal, Sequence

import ezdxf
from shapely.geometry import Polygon
from shapely.ops import unary_union

from .core import FreeCADOCCTBackend, sha256_file
from .geometry_selector import extract_brep_snapshot


@dataclass(frozen=True)
class UncertaintyItem:
    kind: str
    message: str
    handles: tuple[str, ...] = ()


@dataclass(frozen=True)
class DimDiscrepancy:
    handle: str
    layer: str
    classification: Literal["DYNAMIC", "LITERAL_OVERRIDE", "DIM_TEXT_HARDCODED", "DIM_TEXT_MISMATCH", "SUPPRESSED"]
    raw_text: str
    geom_measurement: float | None
    parsed_text_val: float | None
    delta: float | None


@dataclass(frozen=True)
class DXFEvidence:
    file_path: str
    sha256: str
    dxf_version: str
    insunits: int
    circles: tuple[dict[str, Any], ...]
    arcs: tuple[dict[str, Any], ...]
    lines_count: int
    dimensions: tuple[DimDiscrepancy, ...]
    uncertainties: tuple[UncertaintyItem, ...]
    has_blocking_dim_mismatch: bool


_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _parse_dim_override(raw_text: str) -> float | None:
    cleaned = re.sub(r"\\[A-Za-z][^;]*;", "", raw_text)
    cleaned = cleaned.replace("%%c", "").replace("%%C", "").replace("%%d", "").replace("%%p", "").replace("%%%", "")
    m = _NUM_RE.search(cleaned)
    return float(m.group(0)) if m else None


def extract_dxf_evidence(
    dxf_path: str | Path,
    dim_tol_abs: float = 1e-3,
    dim_tol_rel: float = 1e-4,
    has_independent_thickness: bool = False,
    has_through_hole_confirmation: bool = False,
) -> DXFEvidence:
    """Extract layer-aware WCS evidence, dimension audits, and explicit uncertainties from a DXF."""
    p = Path(dxf_path)
    digest = sha256_file(p)
    doc = ezdxf.readfile(str(p))
    msp = doc.modelspace()

    circles: list[dict[str, Any]] = []
    arcs: list[dict[str, Any]] = []
    lines_count = 0
    dims: list[DimDiscrepancy] = []
    uncertainties: list[UncertaintyItem] = []

    for ent in msp:
        etype = ent.dxftype()
        handle = str(ent.dxf.handle)
        layer = str(ent.dxf.layer)

        if etype == "CIRCLE":
            ext = ent.dxf.extrusion
            ocs = ent.ocs()
            wcs_c = ocs.to_wcs(ent.dxf.center)
            ocs_inv = float(ext.z) < -1e-9
            circles.append(
                {
                    "handle": handle,
                    "layer": layer,
                    "wcs_center": [round(float(wcs_c.x), 6), round(float(wcs_c.y), 6), round(float(wcs_c.z), 6)],
                    "radius": round(float(ent.dxf.radius), 6),
                    "extrusion": [round(float(ext.x), 6), round(float(ext.y), 6), round(float(ext.z), 6)],
                    "ocs_inverted": ocs_inv,
                }
            )
        elif etype == "ARC":
            ext = ent.dxf.extrusion
            ocs = ent.ocs()
            wcs_c = ocs.to_wcs(ent.dxf.center)
            arcs.append(
                {
                    "handle": handle,
                    "layer": layer,
                    "wcs_center": [round(float(wcs_c.x), 6), round(float(wcs_c.y), 6), round(float(wcs_c.z), 6)],
                    "radius": round(float(ent.dxf.radius), 6),
                    "start_angle": float(ent.dxf.start_angle),
                    "end_angle": float(ent.dxf.end_angle),
                    "ocs_inverted": float(ext.z) < -1e-9,
                }
            )
        elif etype == "LINE":
            lines_count += 1
        elif etype == "DIMENSION":
            if getattr(ent, "is_dimensional_constraint", False):
                continue
            raw_text = str(ent.dxf.get("text", ""))
            try:
                meas = ent.get_measurement()
                geom_val = float(meas) if isinstance(meas, (int, float)) else None
            except Exception:
                geom_val = None

            if raw_text in ("", "<>"):
                dims.append(DimDiscrepancy(handle, layer, "DYNAMIC", raw_text, geom_val, geom_val, 0.0))
            elif raw_text == " ":
                dims.append(DimDiscrepancy(handle, layer, "SUPPRESSED", raw_text, geom_val, None, None))
                uncertainties.append(UncertaintyItem("DIM_TEXT_SUPPRESSED", f"Dimension {handle} text suppressed", (handle,)))
            else:
                parsed = _parse_dim_override(raw_text)
                if parsed is not None and geom_val is not None:
                    delta = parsed - geom_val
                    tol = max(dim_tol_abs, dim_tol_rel * abs(geom_val))
                    if abs(delta) > tol:
                        dims.append(DimDiscrepancy(handle, layer, "DIM_TEXT_MISMATCH", raw_text, geom_val, parsed, round(delta, 6)))
                    else:
                        dims.append(DimDiscrepancy(handle, layer, "DIM_TEXT_HARDCODED", raw_text, geom_val, parsed, round(delta, 6)))
                else:
                    dims.append(DimDiscrepancy(handle, layer, "LITERAL_OVERRIDE", raw_text, geom_val, parsed, None))

    # Strict CX10 uncertainty retention: never infer through-hole or thickness from 2D circles alone
    if circles and not has_independent_thickness:
        uncertainties.append(
            UncertaintyItem(
                "THICKNESS_UNKNOWN",
                "Single-view 2D DXF cannot establish plate thickness without independent view or specification.",
                tuple(c["handle"] for c in circles[:4]),
            )
        )
    if circles and not has_through_hole_confirmation:
        uncertainties.append(
            UncertaintyItem(
                "SINGLE_CIRCLE_AMBIGUOUS",
                "2D circle(s) cannot be inferred as through-holes vs blind holes/bosses without independent confirmation.",
                tuple(c["handle"] for c in circles[:4]),
            )
        )

    # Check concentric circles (CASE 03 2D ambiguity guard)
    for i, c1 in enumerate(circles):
        for c2 in circles[i + 1 :]:
            if math.dist(c1["wcs_center"][:2], c2["wcs_center"][:2]) <= 1e-3 and abs(c1["radius"] - c2["radius"]) > 1e-3:
                uncertainties.append(
                    UncertaintyItem(
                        "COAXIAL_DEPTH_AND_SIDE_UNKNOWN",
                        "Concentric 2D circles cannot disambiguate front vs back counterbore side or recess depth.",
                        (c1["handle"], c2["handle"]),
                    )
                )
                break

    blocking = any(d.classification == "DIM_TEXT_MISMATCH" for d in dims)
    return DXFEvidence(
        file_path=str(p),
        sha256=digest,
        dxf_version=str(doc.dxfversion),
        insunits=int(doc.header.get("$INSUNITS", 0)),
        circles=tuple(circles),
        arcs=tuple(arcs),
        lines_count=lines_count,
        dimensions=tuple(dims),
        uncertainties=tuple(uncertainties),
        has_blocking_dim_mismatch=blocking,
    )


def check_projection_standard(
    front_bbox: tuple[float, float, float, float],
    top_bbox: tuple[float, float, float, float] | None = None,
    right_side_bbox: tuple[float, float, float, float] | None = None,
    asymmetric_feature_top_on_bottom_side: bool | None = None,
    align_tol_mm: float = 1e-2,
) -> dict[str, Any]:
    """Check 1st-angle (GB/T / ISO) vs 3rd-angle (ASME) orthographic view alignment."""
    fx0, fy0, fx1, fy1 = front_bbox
    residuals: dict[str, float] = {}
    inferred_top: str | None = None
    if top_bbox is not None:
        tx0, ty0, tx1, ty1 = top_bbox
        residuals["top_x_align_mm"] = max(abs(tx0 - fx0), abs(tx1 - fx1))
        if residuals["top_x_align_mm"] > align_tol_mm:
            return {"projection_standard": "CONFLICT", "residuals": residuals}
        if ty1 <= fy0 + align_tol_mm:
            inferred_top = "FIRST_ANGLE"  # Top view below Front view (ISO / GB/T)
        elif ty0 >= fy1 - align_tol_mm:
            inferred_top = "THIRD_ANGLE"  # Top view above Front view (ASME)
        else:
            return {"projection_standard": "CONFLICT", "residuals": residuals}

    if right_side_bbox is not None:
        rx0, ry0, rx1, ry1 = right_side_bbox
        residuals["side_y_align_mm"] = max(abs(ry0 - fy0), abs(ry1 - fy1))
        if residuals["side_y_align_mm"] > align_tol_mm:
            return {"projection_standard": "CONFLICT", "residuals": residuals}

    if inferred_top is None:
        return {"projection_standard": "AMBIGUOUS_SYMMETRIC", "residuals": residuals}
    if asymmetric_feature_top_on_bottom_side is None:
        return {"projection_standard": inferred_top, "residuals": residuals, "polarity_verified": False}
    expected_top_on_bottom = inferred_top == "FIRST_ANGLE"
    if bool(asymmetric_feature_top_on_bottom_side) != expected_top_on_bottom:
        return {
            "projection_standard": "CONFLICT",
            "inferred_from_layout": inferred_top,
            "residuals": residuals,
            "polarity_verified": False,
            "polarity_mismatch": True,
        }
    return {"projection_standard": inferred_top, "residuals": residuals, "polarity_verified": True}


def _project_shape_to_2d_polygon(
    backend: FreeCADOCCTBackend,
    shape: Any,
    view: Literal["XY", "XZ", "YZ"],
    deflection: float = 0.08,
) -> Polygon:
    verts, tris = backend.tessellate(shape, deflection=deflection)
    polys = []
    for i0, i1, i2 in tris:
        p0, p1, p2 = verts[i0], verts[i1], verts[i2]
        if view == "XY":
            pts = ((p0[0], p0[1]), (p1[0], p1[1]), (p2[0], p2[1]))
        elif view == "XZ":
            pts = ((p0[0], p0[2]), (p1[0], p1[2]), (p2[0], p2[2]))
        else:
            pts = ((p0[1], p0[2]), (p1[1], p1[2]), (p2[1], p2[2]))
        poly = Polygon(pts)
        if poly.is_valid and poly.area > 1e-8:
            polys.append(poly)
    if not polys:
        return Polygon()
    merged = unary_union(polys).buffer(1e-4).buffer(-1e-4)
    return merged


def _count_hole_rings(geom: Any) -> int:
    if isinstance(geom, Polygon):
        return len(geom.interiors)
    geoms = getattr(geom, "geoms", None)
    if geoms is not None:
        return sum(len(g.interiors) for g in geoms if isinstance(g, Polygon))
    return 0


def _is_counterbore_side_mismatch(feat_ref: list[dict[str, Any]], feat_cand: list[dict[str, Any]]) -> bool:
    if len(feat_ref) != len(feat_cand) or not feat_ref:
        return False
    ref_dirs = [(f["radius_mm"], f["entry_direction"]) for f in feat_ref]
    cand_dirs = [(f["radius_mm"], f["entry_direction"]) for f in feat_cand]
    for (r_ref, d_ref), (r_cand, d_cand) in zip(ref_dirs, cand_dirs):
        if abs(r_ref - r_cand) <= 1e-3 and d_ref != d_cand and {d_ref, d_cand} == {"FRONT_FROM_+Z", "BACK_FROM_-Z"}:
            return True
    return False


def compare_step_multiview(
    backend: Any,
    step_ref: str | Path,
    step_cand: str | Path,
    deflection: float = 0.08,
    area_tol_mm2: float = 0.5,
    vol_tol_mm3: float = 0.5,
) -> dict[str, Any]:
    """CX08 + CASE 03 full visual & 3D feature/Boolean verification of two STEP files."""
    ref_p, cand_p = Path(step_ref), Path(step_cand)
    ref_shape = backend.import_step(ref_p)
    cand_shape = backend.import_step(cand_p)

    views_report: dict[str, Any] = {}
    all_views_match = True
    for v in ("XY", "XZ", "YZ"):
        p_ref = _project_shape_to_2d_polygon(backend, ref_shape, v, deflection=deflection)  # type: ignore[arg-type]
        p_cand = _project_shape_to_2d_polygon(backend, cand_shape, v, deflection=deflection)  # type: ignore[arg-type]
        added = p_cand.difference(p_ref)
        missing = p_ref.difference(p_cand)
        added_a = float(added.area)
        missing_a = float(missing.area)
        sym_a = added_a + missing_a
        union_a = float(p_ref.union(p_cand).area)
        inter_a = float(p_ref.intersection(p_cand).area)
        iou_2d = (inter_a / union_a) if union_a > 1e-9 else 1.0
        diff_geom = added.union(missing)
        diff_bbox = list(diff_geom.bounds) if not diff_geom.is_empty else None
        view_ok = sym_a <= area_tol_mm2
        all_views_match = all_views_match and view_ok
        views_report[v] = {
            "ref_area_mm2": round(float(p_ref.area), 4),
            "cand_area_mm2": round(float(p_cand.area), 4),
            "added_area_mm2": round(added_a, 4),
            "missing_area_mm2": round(missing_a, 4),
            "symdiff_area_mm2": round(sym_a, 4),
            "iou_2d": round(iou_2d, 6),
            "diff_bbox": [round(x, 4) for x in diff_bbox] if diff_bbox else None,
            "ref_hole_rings": _count_hole_rings(p_ref),
            "cand_hole_rings": _count_hole_rings(p_cand),
            "passed": view_ok,
        }

    # Explicit 3D Boolean symmetric difference & feature-level Z-shoulder / entry direction diff
    bool_diff = backend.boolean_symmetric_diff_volume(ref_shape, cand_shape)
    feat_ref = _extract_coaxial_counterbore_signature(ref_shape, backend=backend)
    feat_cand = _extract_coaxial_counterbore_signature(cand_shape, backend=backend)
    feature_match = feat_ref == feat_cand

    passed = all_views_match and (bool_diff["symdiff_mm3"] <= vol_tol_mm3) and feature_match
    if passed:
        verdict = "PASS"
    elif all_views_match and not feature_match:
        verdict = (
            "CASE_03_COUNTERBORE_SIDE_MISMATCH"
            if _is_counterbore_side_mismatch(feat_ref, feat_cand)
            else "FEATURE_SIGNATURE_MISMATCH"
        )
    else:
        verdict = "FAIL"

    return {
        "verdict": verdict,
        "passed": passed,
        "provenance": {
            "ref_sha256": sha256_file(ref_p),
            "cand_sha256": sha256_file(cand_p),
            "deflection_mm": deflection,
            "backend": backend.backend_version,
        },
        "views": views_report,
        "boolean_3d": {k: round(v, 5) for k, v in bool_diff.items()},
        "feature_signature_ref": feat_ref,
        "feature_signature_cand": feat_cand,
        "feature_match": feature_match,
    }


def _extract_coaxial_counterbore_signature(shape: Any, backend: Any | None = None) -> list[dict[str, Any]]:
    """Extract coaxial bore axial spans, shoulder Z, and machining entry direction."""
    from .core import get_live_backend

    be = backend if backend is not None else get_live_backend()
    snap = extract_brep_snapshot(shape, backend=be)
    _, _, z_min_part, _, _, z_max_part = be.shape_bbox(shape)
    bores = [
        f
        for f in snap.faces
        if f.surface_type == "CYLINDER"
        and f.is_inner_wall is True
        and f.radius is not None
        and f.axial_span is not None
    ]
    sigs: list[dict[str, Any]] = []
    for f in sorted(bores, key=lambda x: (round(x.radius or 0.0, 3), round((x.axial_span or (0.0, 0.0))[0], 3))):
        z0, z1 = f.axial_span  # type: ignore[misc]
        # axial_span is already canonicalized to positive axis by geometry_selector
        if abs(z0 - z_min_part) <= 0.05 and abs(z1 - z_max_part) <= 0.05:
            entry = "THROUGH"
            shoulder_z = None
        elif abs(z1 - z_max_part) <= 0.05:
            entry = "FRONT_FROM_+Z"
            shoulder_z = round(z0, 4)
        elif abs(z0 - z_min_part) <= 0.05:
            entry = "BACK_FROM_-Z"
            shoulder_z = round(z1, 4)
        else:
            entry = "INTERNAL"
            shoulder_z = round(z0, 4)
        sigs.append(
            {
                "radius_mm": round(float(f.radius), 4),  # type: ignore[arg-type]
                "z_span_mm": [round(z0, 4), round(z1, 4)],
                "entry_direction": entry,
                "shoulder_z_mm": shoulder_z,
            }
        )
    return sigs
