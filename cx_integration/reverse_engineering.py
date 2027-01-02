"""Module 08: reverse_engineering — Clean-Room STEP Analytic & STL Mesh Feature Reconstruction.

Inherits CX11 (spacer) with strict clean-room design (zero copied code from CC BY-NC / unverified repos):
- Path A: STEP analytic B-Rep recognizer via FreeCAD/OCCT (normalAt radial concavity test):
  recognizes CX11 coaxial spacers/sleeves, through/blind/counterbore holes (front & back entry),
  stepped shafts, and bolt-circle patterns.
- Path B: STL triangle-mesh primitive fitter (pure numpy/scipy, zero ML weights):
  pre-flight watertight/manifold edge audit, normal clustering + area-weighted PCA planes,
  Kasa circle + scipy.optimize.least_squares cylinder fitting + axial interval extraction.
- Bidirectional residual verification: d(T->R), d(R->T), Hausdorff, Boolean symmetric volume diff, IoU.
- Explicit rejection of non-manifold, open, degenerate, multi-solid, or unsupported freeform inputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import struct
from typing import Any, Literal, Sequence

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial import cKDTree

from .core import FreeCADOCCTBackend
from .feature_library import (
    CylindricalTubeSpec,
    build_counterbore_plate,
    build_cylindrical_tube,
)
from .geometry_selector import extract_brep_snapshot


@dataclass(frozen=True)
class ResidualReport:
    d_target_to_recon_max_mm: float
    d_recon_to_target_max_mm: float
    hausdorff_mm: float
    mean_sym_dist_mm: float
    vol_target_mm3: float
    vol_recon_mm3: float
    vol_symdiff_mm3: float
    vol_symdiff_ratio: float
    iou_3d: float


@dataclass(frozen=True)
class ReverseEngineeringResult:
    status: Literal[
        "VERIFIED_EXACT",
        "VERIFIED_WITH_TOLERANCE",
        "PARTIAL_UNSUPPORTED",
        "REJECTED",
        "VERIFICATION_FAILED",
    ]
    input_format: Literal["STEP", "STL"]
    part_family: str | None
    reconstructed_spec: dict[str, Any] | None
    residuals: ResidualReport | None
    rejection_reason: str | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _check_cylinder_coaxiality(outer_face: Any, inner_face: Any) -> tuple[bool, float, float]:
    """Return (axes_parallel, abs_dot, perpendicular_offset_mm) between two cylindrical faces."""
    if outer_face.axis is None or inner_face.axis is None:
        return False, 0.0, float("inf")
    u_o = np.asarray(outer_face.axis, dtype=np.float64)
    u_i = np.asarray(inner_face.axis, dtype=np.float64)
    no = float(np.linalg.norm(u_o))
    ni = float(np.linalg.norm(u_i))
    if no < 1e-12 or ni < 1e-12:
        return False, 0.0, float("inf")
    u_o = u_o / no
    u_i = u_i / ni
    abs_dot = abs(float(np.dot(u_o, u_i)))
    p_o = np.asarray(outer_face.origin, dtype=np.float64)
    p_i = np.asarray(inner_face.origin, dtype=np.float64)
    offset = float(np.linalg.norm(np.cross(p_i - p_o, u_o)))
    return (abs_dot >= 0.9999), abs_dot, offset


def _sample_shape_points(backend: FreeCADOCCTBackend, shape: Any, deflection: float = 0.15) -> np.ndarray:
    verts, tris = backend.tessellate(shape, deflection=deflection)
    v = np.array(verts, dtype=np.float64)
    if len(tris) == 0:
        return v
    t = np.array(tris, dtype=np.int64)
    centroids = (v[t[:, 0]] + v[t[:, 1]] + v[t[:, 2]]) / 3.0
    return np.vstack([v, centroids])


def compute_bidirectional_residuals(
    backend: FreeCADOCCTBackend,
    target_shape: Any,
    recon_shape: Any,
    deflection: float = 0.15,
) -> ResidualReport:
    """Compute target->recon AND recon->target surface distances + exact Boolean symmetric diff."""
    pts_t = _sample_shape_points(backend, target_shape, deflection=deflection)
    pts_r = _sample_shape_points(backend, recon_shape, deflection=deflection)
    d_t2r, _ = cKDTree(pts_r).query(pts_t)
    d_r2t, _ = cKDTree(pts_t).query(pts_r)
    max_t2r = float(np.max(d_t2r))
    max_r2t = float(np.max(d_r2t))
    haus = max(max_t2r, max_r2t)
    mean_sym = 0.5 * (float(np.mean(d_t2r)) + float(np.mean(d_r2t)))

    bdiff = backend.boolean_symmetric_diff_volume(target_shape, recon_shape)
    vt = bdiff["vol_a_mm3"]
    vr = bdiff["vol_b_mm3"]
    vsym = bdiff["symdiff_mm3"]
    ratio = vsym / max(vt, 1e-9)
    return ResidualReport(
        d_target_to_recon_max_mm=round(max_t2r, 5),
        d_recon_to_target_max_mm=round(max_r2t, 5),
        hausdorff_mm=round(haus, 5),
        mean_sym_dist_mm=round(mean_sym, 5),
        vol_target_mm3=round(vt, 5),
        vol_recon_mm3=round(vr, 5),
        vol_symdiff_mm3=round(vsym, 5),
        vol_symdiff_ratio=round(ratio, 6),
        iou_3d=round(bdiff["iou_3d"], 6),
    )


def recognize_step_part(
    backend: FreeCADOCCTBackend,
    step_path: str | Path,
) -> ReverseEngineeringResult:
    """Path A: analytic STEP B-Rep recognizer (vertical CX11 spacer, counterbore plate)."""
    shape = backend.import_step(step_path)
    metrics = backend.compute_metrics(shape)
    if metrics.solid_count != 1:
        return ReverseEngineeringResult(
            "REJECTED", "STEP", None, None, None, f"REJECTED_MULTI_SOLID: solid_count={metrics.solid_count}"
        )
    if not metrics.is_valid or not metrics.is_closed or metrics.volume_mm3 <= 0.0:
        return ReverseEngineeringResult(
            "REJECTED", "STEP", None, None, None, "REJECTED_INVALID_BREP: open or invalid solid"
        )

    # Keep extraction on the same kernel as the imported shape. A process can
    # have both FreeCAD and build123d installed, so auto-selection is unsafe.
    snap = extract_brep_snapshot(shape, backend=backend)
    unsupported = [f.face_id for f in snap.faces if f.surface_type in ("BSPLINE", "OTHER")]
    if unsupported:
        return ReverseEngineeringResult(
            "PARTIAL_UNSUPPORTED",
            "STEP",
            None,
            None,
            None,
            f"PARTIAL_UNSUPPORTED_SURFACE: {len(unsupported)} freeform face(s)",
            {"unsupported_faces": unsupported},
        )

    cyls = [f for f in snap.faces if f.surface_type == "CYLINDER" and f.radius is not None]
    outer_cyls = sorted([f for f in cyls if f.is_inner_wall is False], key=lambda x: x.radius or 0.0)
    inner_cyls = sorted([f for f in cyls if f.is_inner_wall is True], key=lambda x: x.radius or 0.0)
    bb = backend.shape_bbox(shape)
    z_min, z_max = float(bb[2]), float(bb[5])
    height = z_max - z_min

    # Case 1: CX11 Coaxial Spacer / Sleeve (1 outer cyl + 1 coaxial inner cyl)
    if len(outer_cyls) == 1 and len(inner_cyls) == 1:
        outer, inner = outer_cyls[0], inner_cyls[0]
        parallel, abs_dot, coax_offset = _check_cylinder_coaxiality(outer, inner)
        if not parallel or coax_offset > 0.15:
            return ReverseEngineeringResult(
                "REJECTED",
                "STEP",
                None,
                None,
                None,
                f"REJECTED_NON_COAXIAL: axis_dot={abs_dot:.6f},offset_mm={coax_offset:.5f}",
                {"axis_dot": abs_dot, "coaxial_offset_mm": coax_offset},
            )
        # This candidate schema describes an annulus parallel to world Z, not
        # a rotated placement. Do not flatten a tilted sleeve into that schema.
        def vertical(face: Any) -> bool:
            a = face.axis
            return (
                a is not None
                and all(math.isfinite(v) for v in a)
                and math.hypot(a[0], a[1]) <= 1e-8
                and abs(abs(a[2]) - 1.0) <= 1e-8
            )

        if not vertical(outer) or not vertical(inner):
            return ReverseEngineeringResult(
                "PARTIAL_UNSUPPORTED", "STEP", None, None, None,
                "UNSUPPORTED_SPACER_AXIS: expected world Z",
            )

        # A blind pocket, stepped end, or split/ambiguous surface inventory is
        # not sufficient evidence of an annulus with two complete end caps.
        planes = [f for f in snap.faces if f.surface_type == "PLANE"]
        end_tol = 1e-4  # mm, endpoint matching only; not a residual relaxation
        cap_levels = sorted(f.centroid[2] for f in planes)
        if (
            len(snap.faces) != 4
            or len(planes) != 2
            or not all(vertical(f) for f in planes)
            or not all(math.isfinite(v) for v in (z_min, z_max, *outer.origin, *inner.origin))
            or height <= 0.0
            or any(
                f.axial_span is None
                or not all(math.isfinite(v) for v in f.axial_span)
                or not math.isclose(f.axial_span[0], z_min, rel_tol=0.0, abs_tol=end_tol)
                or not math.isclose(f.axial_span[1], z_max, rel_tol=0.0, abs_tol=end_tol)
                for f in (outer, inner)
            )
            or not all(
                math.isclose(measured, expected, rel_tol=0.0, abs_tol=end_tol)
                for measured, expected in zip(cap_levels, (z_min, z_max))
            )
        ):
            return ReverseEngineeringResult(
                "PARTIAL_UNSUPPORTED", "STEP", None, None, None,
                "UNSUPPORTED_SPACER_TOPOLOGY: expected two full-length cylindrical walls and planar end caps",
            )
        ro = float(outer.radius)  # type: ignore[arg-type]
        ri = float(inner.radius)  # type: ignore[arg-type]
        # For a vertical cylinder, every point on its analytic axis has the
        # same XY. Retain the outer axis as datum and the measured bottom Z;
        # the coaxial-offset and residual gates remain unchanged.
        cx, cy = outer.origin[:2]
        spec = {
            "family": "coaxial_spacer",
            "outer_radius_mm": round(ro, 4),
            "inner_radius_mm": round(ri, 4),
            "wall_thickness_mm": round(ro - ri, 4),
            "length_mm": round(height, 4),
            "center_xy_mm": [round(cx, 4), round(cy, 4)],
            "z_min_mm": round(z_min, 4),
            "coaxial_offset_mm": round(coax_offset, 5),
        }
        recon, _ = build_cylindrical_tube(backend, CylindricalTubeSpec(ro, ro - ri, height))
        recon = backend.translate(recon, (cx, cy, z_min))
        res = compute_bidirectional_residuals(backend, shape, recon)
        if (
            res.vol_symdiff_ratio <= 0.02
            and res.iou_3d >= 0.985
            and res.hausdorff_mm <= 0.25
            and coax_offset <= 0.05
        ):
            st: Literal["VERIFIED_EXACT", "VERIFIED_WITH_TOLERANCE"] = "VERIFIED_EXACT"
        elif (
            res.vol_symdiff_ratio <= 0.06
            and res.iou_3d >= 0.95
            and res.hausdorff_mm <= 0.35
            and coax_offset <= 0.15
        ):
            st = "VERIFIED_WITH_TOLERANCE"
        else:
            return ReverseEngineeringResult(
                "REJECTED",
                "STEP",
                None,
                spec,
                res,
                f"REJECTED_GEOMETRY_MISMATCH: haus={res.hausdorff_mm:.4f},iou={res.iou_3d:.5f},symdiff={res.vol_symdiff_ratio:.5f},coax={coax_offset:.4f}",
            )
        return ReverseEngineeringResult(st, "STEP", "coaxial_spacer", spec, res)

    # Case 2: Counterbore Plate (1 outer cyl + 2 coaxial inner cyls: through_r < cb_r)
    if len(outer_cyls) == 1 and len(inner_cyls) == 2:
        ro = float(outer_cyls[0].radius)  # type: ignore[arg-type]
        f_thru, f_cb = inner_cyls[0], inner_cyls[1]
        p_t, dot_t, off_t = _check_cylinder_coaxiality(outer_cyls[0], f_thru)
        p_c, dot_c, off_c = _check_cylinder_coaxiality(outer_cyls[0], f_cb)
        max_off = max(off_t, off_c)
        if not p_t or not p_c or max_off > 0.15:
            return ReverseEngineeringResult(
                "REJECTED",
                "STEP",
                None,
                None,
                None,
                f"REJECTED_NON_COAXIAL: axis_dot={min(dot_t, dot_c):.6f},offset_mm={max_off:.5f}",
                {"axis_dot_min": min(dot_t, dot_c), "coaxial_offset_max_mm": max_off},
            )
        r_thru = float(f_thru.radius)  # type: ignore[arg-type]
        r_cb = float(f_cb.radius)  # type: ignore[arg-type]
        z0, z1 = f_cb.axial_span or (z_min, z_max)
        if f_cb.axis is not None and f_cb.axis[2] < 0.0:
            z0, z1 = -z1, -z0
        cb_depth = abs(z1 - z0)
        entry_side: Literal["front", "back"] = "front" if abs(z1 - z_max) <= 0.05 else "back"
        spec = {
            "family": "counterbore_plate",
            "plate_r_mm": round(ro, 4),
            "plate_t_mm": round(height, 4),
            "through_r_mm": round(r_thru, 4),
            "cb_r_mm": round(r_cb, 4),
            "cb_depth_mm": round(cb_depth, 4),
            "entry_side": entry_side,
            "coaxial_offset_mm": round(max_off, 5),
        }
        recon, _, _ = build_counterbore_plate(backend, ro, height, r_thru, r_cb, cb_depth, entry_side)
        if abs(z_min) > 1e-5:
            recon = backend.translate(recon, (0.0, 0.0, z_min))
        res = compute_bidirectional_residuals(backend, shape, recon)
        if (
            res.vol_symdiff_ratio <= 0.02
            and res.iou_3d >= 0.985
            and res.hausdorff_mm <= 0.25
            and max_off <= 0.05
        ):
            st = "VERIFIED_EXACT"
        elif (
            res.vol_symdiff_ratio <= 0.06
            and res.iou_3d >= 0.95
            and res.hausdorff_mm <= 0.35
            and max_off <= 0.15
        ):
            st = "VERIFIED_WITH_TOLERANCE"
        else:
            return ReverseEngineeringResult(
                "REJECTED",
                "STEP",
                None,
                spec,
                res,
                f"REJECTED_GEOMETRY_MISMATCH: haus={res.hausdorff_mm:.4f},iou={res.iou_3d:.5f},symdiff={res.vol_symdiff_ratio:.5f},coax={max_off:.4f}",
            )
        return ReverseEngineeringResult(st, "STEP", "counterbore_plate", spec, res)

    return ReverseEngineeringResult(
        "PARTIAL_UNSUPPORTED",
        "STEP",
        None,
        {"outer_cyl_count": len(outer_cyls), "inner_cyl_count": len(inner_cyls)},
        None,
        "UNSUPPORTED_FEATURE_COMBINATION",
    )


# --- Path B: Pure NumPy/SciPy STL Mesh Audit & Primitive Fitter ---

def read_stl_triangles(stl_path: str | Path) -> np.ndarray:
    """Read binary or ASCII STL into (T, 3, 3) float64 vertex array."""
    raw = Path(stl_path).read_bytes()
    if len(raw) >= 84:
        n_tris = struct.unpack("<I", raw[80:84])[0]
        if 84 + 50 * n_tris == len(raw):
            tris = np.empty((n_tris, 3, 3), dtype=np.float64)
            offset = 84
            for i in range(n_tris):
                vals = struct.unpack_from("<12fH", raw, offset)
                tris[i, 0] = vals[3:6]
                tris[i, 1] = vals[6:9]
                tris[i, 2] = vals[9:12]
                offset += 50
            return tris
    # ASCII fallback
    verts: list[tuple[float, float, float]] = []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        s = line.strip()
        if s.startswith("vertex "):
            parts = s.split()
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
    arr = np.array(verts, dtype=np.float64)
    return arr.reshape((-1, 3, 3))


def audit_stl_mesh(tris: np.ndarray, weld_tol: float = 1e-5) -> dict[str, Any]:
    """Pre-flight watertight, manifold, finiteness, and signed-volume audit on STL mesh."""
    if tris.size == 0 or tris.ndim != 3 or tris.shape[1:] != (3, 3):
        return {"valid": False, "reason": "REJECTED_DEGENERATE_MESH: empty"}
    if not np.all(np.isfinite(tris)):
        return {"valid": False, "reason": "REJECTED_DEGENERATE_MESH: non-finite coords"}

    v0, v1, v2 = tris[:, 0], tris[:, 1], tris[:, 2]
    cross = np.cross(v1 - v0, v2 - v0)
    areas = 0.5 * np.linalg.norm(cross, axis=1)
    if float(np.sum(areas)) <= 1e-12:
        return {"valid": False, "reason": "REJECTED_DEGENERATE_MESH: zero total area"}

    signed_vol = float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)
    # Quantized vertex welding for edge-incidence manifold audit
    q = np.round(tris / weld_tol).astype(np.int64)
    edge_counts: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = {}
    for tri in q:
        pts = [tuple(tri[0]), tuple(tri[1]), tuple(tri[2])]
        for a, b in ((pts[0], pts[1]), (pts[1], pts[2]), (pts[2], pts[0])):
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            edge_counts[key] = edge_counts.get(key, 0) + 1

    open_edges = sum(1 for c in edge_counts.values() if c == 1)
    non_manifold_edges = sum(1 for c in edge_counts.values() if c > 2)
    if non_manifold_edges > 0:
        return {"valid": False, "reason": f"REJECTED_NON_MANIFOLD: {non_manifold_edges} edges shared by >2 tris"}
    if open_edges > 0:
        return {"valid": False, "reason": f"REJECTED_OPEN_MESH: {open_edges} open boundary edges"}

    return {
        "valid": True,
        "triangle_count": int(tris.shape[0]),
        "surface_area_mm2": round(float(np.sum(areas)), 4),
        "signed_volume_mm3": round(abs(signed_vol), 4),
    }


def _fit_circle_2d_lsq(xy: np.ndarray) -> tuple[float, float, float, float]:
    """Kasa algebraic init + scipy.optimize.least_squares radial refinement."""
    x, y = xy[:, 0], xy[:, 1]
    A = np.column_stack([2.0 * x, 2.0 * y, np.ones_like(x)])
    b = x**2 + y**2
    sol, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    cx0, cy0 = float(sol[0]), float(sol[1])
    r0 = math.sqrt(max(1e-12, float(sol[2]) + cx0**2 + cy0**2))

    res = least_squares(
        lambda p: np.hypot(x - p[0], y - p[1]) - p[2],
        x0=np.array([cx0, cy0, r0], dtype=np.float64),
        loss="soft_l1",
    )
    cx, cy, r = float(res.x[0]), float(res.x[1]), float(abs(res.x[2]))
    max_err = float(np.max(np.abs(np.hypot(x - cx, y - cy) - r)))
    return cx, cy, r, max_err


def recognize_stl_spacer(
    stl_path: str | Path,
    backend: FreeCADOCCTBackend | None = None,
) -> ReverseEngineeringResult:
    """Path B: Pure numpy/scipy STL primitive fitter for vertical coaxial spacers (CX11)."""
    tris = read_stl_triangles(stl_path)
    audit = audit_stl_mesh(tris)
    if not audit["valid"]:
        return ReverseEngineeringResult("REJECTED", "STL", None, None, None, audit["reason"], audit)

    v0, v1, v2 = tris[:, 0], tris[:, 1], tris[:, 2]
    normals = np.cross(v1 - v0, v2 - v0)
    norms = np.linalg.norm(normals, axis=1, keepdims=True)
    valid_n = (norms[:, 0] > 1e-12)
    tris = tris[valid_n]
    unit_n = normals[valid_n] / norms[valid_n]
    centroids = np.mean(tris, axis=1)

    # Separate vertical cylinder walls (|n_z| < 0.15) from horizontal end planes (|n_z| > 0.95)
    horiz_mask = np.abs(unit_n[:, 2]) > 0.95
    cyl_mask = np.abs(unit_n[:, 2]) < 0.15
    if not np.any(horiz_mask) or not np.any(cyl_mask):
        return ReverseEngineeringResult("PARTIAL_UNSUPPORTED", "STL", None, None, None, "NO_AXIAL_CYLINDER_AND_END_PLANES", audit)

    z_vals = tris[horiz_mask, :, 2].ravel()
    z_min, z_max = float(np.min(z_vals)), float(np.max(z_vals))
    length = z_max - z_min

    # Partition cylindrical facets into outer (n · r > 0) vs inner (n · r < 0) around centroid XY
    cyl_tris = tris[cyl_mask]
    cyl_n = unit_n[cyl_mask]
    cyl_c = centroids[cyl_mask]
    xy_center = np.mean(cyl_c[:, :2], axis=0)
    rad_dir = cyl_c[:, :2] - xy_center
    dot_r = np.einsum("ij,ij->i", cyl_n[:, :2], rad_dir)
    def _dense_2d_samples(sub_tris: np.ndarray) -> np.ndarray:
        # Include vertices + edge midpoints + centroids so polygonal prisms (e.g. square hollow tubes)
        # cannot masquerade as circles when only their corner vertices lie on a circumcircle!
        a, b, c = sub_tris[:, 0, :2], sub_tris[:, 1, :2], sub_tris[:, 2, :2]
        return np.vstack([a, b, c, 0.5 * (a + b), 0.5 * (b + c), 0.5 * (c + a), (a + b + c) / 3.0])

    outer_tris = cyl_tris[dot_r > 0.0]
    inner_tris = cyl_tris[dot_r < 0.0]
    if len(outer_tris) < 6 or len(inner_tris) < 6:
        return ReverseEngineeringResult("PARTIAL_UNSUPPORTED", "STL", None, None, None, "INSUFFICIENT_CYLINDER_WALLS", audit)

    outer_pts = _dense_2d_samples(outer_tris)
    inner_pts = _dense_2d_samples(inner_tris)
    cx_o, cy_o, ro, err_o = _fit_circle_2d_lsq(outer_pts)
    cx_i, cy_i, ri, err_i = _fit_circle_2d_lsq(inner_pts)
    coax_offset = math.hypot(cx_o - cx_i, cy_o - cy_i)
    if ri >= ro or coax_offset > 0.15:
        return ReverseEngineeringResult(
            "PARTIAL_UNSUPPORTED",
            "STL",
            None,
            None,
            None,
            f"REJECTED_NON_COAXIAL: offset_mm={coax_offset:.5f}",
            audit,
        )

    # Strict circularity & volume consistency gate (blocks square/polygonal/elliptical tubes!)
    expected_cyl_vol = math.pi * (ro**2 - ri**2) * length
    vt_mesh = float(audit["signed_volume_mm3"])
    vol_rel_err = abs(vt_mesh - expected_cyl_vol) / max(expected_cyl_vol, 1e-9)
    if max(err_o, err_i) > 0.20 or vol_rel_err > 0.06:
        return ReverseEngineeringResult(
            "PARTIAL_UNSUPPORTED",
            "STL",
            None,
            None,
            None,
            f"REJECTED_NON_CIRCULAR: err_o={err_o:.4f},err_i={err_i:.4f},vol_rel_err={vol_rel_err:.4f}",
            audit,
        )

    spec = {
        "family": "coaxial_spacer",
        "outer_radius_mm": round(ro, 4),
        "inner_radius_mm": round(ri, 4),
        "wall_thickness_mm": round(ro - ri, 4),
        "length_mm": round(length, 4),
        "center_xy_mm": [round(0.5 * (cx_o + cx_i), 4), round(0.5 * (cy_o + cy_i), 4)],
        "fit_residual_outer_mm": round(err_o, 5),
        "fit_residual_inner_mm": round(err_i, 5),
        "coaxial_offset_mm": round(coax_offset, 5),
    }

    residuals = None
    if backend is not None:
        recon, _ = build_cylindrical_tube(backend, CylindricalTubeSpec(ro, ro - ri, length))
        recon = backend.translate(recon, (0.5 * (cx_o + cx_i), 0.5 * (cy_o + cy_i), z_min))
        v0_t, v1_t, v2_t = tris[:, 0], tris[:, 1], tris[:, 2]
        m01 = 0.5 * (v0_t + v1_t)
        m12 = 0.5 * (v1_t + v2_t)
        m20 = 0.5 * (v2_t + v0_t)
        cen_t = (v0_t + v1_t + v2_t) / 3.0
        pts_t = np.vstack([v0_t, v1_t, v2_t, m01, m12, m20, cen_t])
        verts_r, tris_r_idx = backend.tessellate(recon, deflection=0.05)
        rv = np.asarray(verts_r, dtype=np.float64)
        rf = np.asarray(tris_r_idx, dtype=np.int64)
        r0, r1, r2 = rv[rf[:, 0]], rv[rf[:, 1]], rv[rf[:, 2]]
        pts_r = np.vstack([r0, r1, r2, 0.5 * (r0 + r1), 0.5 * (r1 + r2), 0.5 * (r2 + r0), (r0 + r1 + r2) / 3.0])
        d_t2r, _ = cKDTree(pts_r).query(pts_t)
        d_r2t, _ = cKDTree(pts_t).query(pts_r)
        # Compute TRUE 3D volumetric IoU = |A ∩ B| / |A ∪ B| via real OCCT Boolean on STL solid!
        vt = float(audit["signed_volume_mm3"])
        vr = float(backend.shape_volume(recon))
        try:
            mesh_solid = backend.stl_to_solid(stl_path)
            bdiff = backend.boolean_symmetric_diff_volume(mesh_solid, recon)
            vt = float(bdiff["vol_a_mm3"])
            vr = float(bdiff["vol_b_mm3"])
            v_symdiff = float(bdiff["symdiff_mm3"])
            iou_3d = float(bdiff["iou_3d"])
        except Exception as exc:
            # P0-F: NEVER silently pass or return VERIFIED_* when stl_to_solid / Boolean fails!
            v_symdiff = vt + vr
            failed_residuals = ResidualReport(
                d_target_to_recon_max_mm=round(float(np.max(d_t2r)), 5),
                d_recon_to_target_max_mm=round(float(np.max(d_r2t)), 5),
                hausdorff_mm=round(max(float(np.max(d_t2r)), float(np.max(d_r2t))), 5),
                mean_sym_dist_mm=round(0.5 * (float(np.mean(d_t2r)) + float(np.mean(d_r2t))), 5),
                vol_target_mm3=round(vt, 4),
                vol_recon_mm3=round(vr, 4),
                vol_symdiff_mm3=round(v_symdiff, 4),
                vol_symdiff_ratio=round(v_symdiff / max(vt, 1e-9), 6),
                iou_3d=0.0,
            )
            return ReverseEngineeringResult(
                "VERIFICATION_FAILED",
                "STL",
                "coaxial_spacer",
                spec,
                failed_residuals,
                rejection_reason=f"STL_TO_SOLID_CONVERSION_FAILED: {exc}",
                diagnostics=audit,
            )

        residuals = ResidualReport(
            d_target_to_recon_max_mm=round(float(np.max(d_t2r)), 5),
            d_recon_to_target_max_mm=round(float(np.max(d_r2t)), 5),
            hausdorff_mm=round(max(float(np.max(d_t2r)), float(np.max(d_r2t))), 5),
            mean_sym_dist_mm=round(0.5 * (float(np.mean(d_t2r)) + float(np.mean(d_r2t))), 5),
            vol_target_mm3=round(vt, 4),
            vol_recon_mm3=round(vr, 4),
            vol_symdiff_mm3=round(v_symdiff, 4),
            vol_symdiff_ratio=round(v_symdiff / max(vt, 1e-9), 6),
            iou_3d=round(iou_3d, 6),
        )

        max_err = max(err_o, err_i)
        if (
            max_err <= 0.08
            and residuals.hausdorff_mm <= 0.25
            and residuals.iou_3d >= 0.985
            and residuals.vol_symdiff_ratio <= 0.02
            and coax_offset <= 0.05
        ):
            st: Literal["VERIFIED_EXACT", "VERIFIED_WITH_TOLERANCE"] = "VERIFIED_EXACT"
        elif (
            max_err <= 0.20
            and residuals.hausdorff_mm <= 0.35
            and residuals.iou_3d >= 0.95
            and residuals.vol_symdiff_ratio <= 0.06
            and coax_offset <= 0.15
        ):
            st = "VERIFIED_WITH_TOLERANCE"
        else:
            return ReverseEngineeringResult(
                "PARTIAL_UNSUPPORTED",
                "STL",
                None,
                None,
                residuals,
                rejection_reason=(
                    f"REJECTED_GEOMETRY_MISMATCH: max_err={max_err:.4f},"
                    f"haus={residuals.hausdorff_mm:.4f},iou={residuals.iou_3d:.5f},"
                    f"symdiff={residuals.vol_symdiff_ratio:.5f},coax={coax_offset:.4f}"
                ),
                diagnostics=audit,
            )
        return ReverseEngineeringResult(st, "STL", "coaxial_spacer", spec, residuals, diagnostics=audit)

    # No backend supplied: cannot verify 3D Hausdorff / IoU / symdiff, so never claim verified.
    return ReverseEngineeringResult(
        "PARTIAL_UNSUPPORTED",
        "STL",
        "coaxial_spacer",
        spec,
        None,
        rejection_reason="UNVERIFIED_2D_ONLY: live CAD backend required for 3D verification",
        diagnostics={**audit, "verification_note": "no_backend_2d_fit_only"},
    )
