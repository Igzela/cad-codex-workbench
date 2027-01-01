"""Module 04: assembly_solver — Named Ports, Deterministic Constraint/DOF Solver & CX01 v2 / CX05.

Inherits CX01 v2 (tube-to-bore dual-end-plane clearance on real STEP) and CX05 (grounded circular-plate mates):
- Named mating ports (axis/plane/point/bore/shaft) & typed mates (ground, coincident_axes, concentric, face_mate, face_gap, bolt_pattern_align)
- Deterministic SVD-based DOF, redundancy, and conflict diagnostics
- Closed-loop multi-baffle tube constraint checks
- Grounded circular-plate translation solver & disjoint axial layer overlap verification
- Dual-end-plane tube-to-bore relative radial clearance verifier (CASE 02 + 8,512-pair BEM vectorized batch)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
from typing import Any, Literal, Mapping, Sequence

import numpy as np

from .core import canonical_float

PortKind = Literal["axis", "plane", "point", "bore", "shaft"]
MateType = Literal["ground", "coincident_axes", "concentric", "face_mate", "face_gap", "bolt_pattern_align"]


class SolverStatus(str, Enum):
    WELL_CONSTRAINED = "WELL_CONSTRAINED"
    UNDER_CONSTRAINED = "UNDER_CONSTRAINED"
    OVER_CONSTRAINED = "OVER_CONSTRAINED"
    CONFLICTING = "CONFLICTING"
    ORIENTATION_MISMATCH = "ORIENTATION_MISMATCH"


@dataclass(frozen=True)
class Port:
    part_id: str
    name: str
    kind: PortKind
    origin: tuple[float, float, float]
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    x_dir: tuple[float, float, float] | None = None
    radius: float | None = None
    depth: float | None = None
    evidence_status: Literal["VERIFIED", "MISSING", "FAILED"] = "VERIFIED"


@dataclass(frozen=True)
class Mate:
    mate_id: str
    mate_type: MateType
    part_a: str
    port_a: str
    part_b: str | None = None
    port_b: str | None = None
    gap_mm: float = 0.0
    align: Literal["same", "opposite"] = "opposite"
    target_translation: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class AssemblySolveResult:
    status: SolverStatus
    exit_code: int
    translations_mm: dict[str, tuple[float, float, float]]
    dof: int
    rank: int
    equation_count: int
    redundant_count: int
    max_residual_mm: float
    conflicting_mates: tuple[str, ...] = ()
    redundant_mates: tuple[str, ...] = ()
    ungrounded_parts: tuple[str, ...] = ()
    diagnostics: dict[str, Any] = field(default_factory=dict)


def solve_translation_mates(
    parts: Sequence[str],
    ports: Sequence[Port],
    mates: Sequence[Mate],
    tol_mm: float = 1e-6,
) -> AssemblySolveResult:
    """Deterministic linear/SVD solver for 3D translational mates (CX05 + closed-loop multi-baffle).

    Handles:
    - ground: locks (tx, ty, tz) = target_translation (3 eqs)
    - coincident_axes / concentric: locks radial components perp to axis (2 eqs)
    - face_mate / face_gap: locks signed gap along base port outward normal d_a:
          d_a · ((t_b + o_b) - (t_a + o_a)) = gap_mm (1 eq)
    - bolt_pattern_align: locks full 3D relative position + signed gap (3 eqs)
    """
    sorted_parts = sorted(set(parts))
    part_idx = {p: i for i, p in enumerate(sorted_parts)}
    port_map = {(pt.part_id, pt.name): pt for pt in ports}
    n_var = 3 * len(sorted_parts)

    rows_a: list[np.ndarray] = []
    rows_b: list[float] = []
    row_mate_ids: list[str] = []
    misaligned_mates: list[dict[str, Any]] = []

    def _unit(v: tuple[float, float, float]) -> np.ndarray:
        arr = np.array([float(canonical_float(c)) for c in v], dtype=np.float64)
        n = float(np.linalg.norm(arr))
        if n < 1e-12:
            raise ValueError(f"Zero axis vector: {v}")
        return arr / n

    def _perp_basis(u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        ref = np.array([0.0, 0.0, 1.0]) if abs(u[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        e1 = np.cross(u, ref)
        e1 = e1 / np.linalg.norm(e1)
        e2 = np.cross(u, e1)
        return e1, e2

    for mate in sorted(mates, key=lambda m: m.mate_id):
        if mate.part_a not in part_idx:
            raise ValueError(f"Unknown part_a {mate.part_a}")
        pa = port_map[(mate.part_a, mate.port_a)]
        ia = part_idx[mate.part_a]
        oa = np.array(pa.origin, dtype=np.float64)
        da = _unit(pa.axis)

        if mate.mate_type == "ground":
            tgt = np.array([float(canonical_float(c)) for c in mate.target_translation], dtype=np.float64)
            for k in range(3):
                row = np.zeros(n_var, dtype=np.float64)
                row[3 * ia + k] = 1.0
                rows_a.append(row)
                rows_b.append(float(tgt[k]))
                row_mate_ids.append(mate.mate_id)
            continue

        if mate.part_b is None or mate.port_b is None or mate.part_b not in part_idx:
            raise ValueError(f"Mate {mate.mate_id} requires valid part_b/port_b")
        if mate.part_a == mate.part_b:
            raise ValueError(f"Self-mate forbidden: {mate.mate_id}")
        pb = port_map[(mate.part_b, mate.port_b)]
        ib = part_idx[mate.part_b]
        ob = np.array(pb.origin, dtype=np.float64)
        db = _unit(pb.axis)

        dot = float(np.clip(np.dot(da, db), -1.0, 1.0))
        if mate.align == "same":
            aligned = dot >= 1.0 - 1e-4
            ang_err_deg = math.degrees(math.acos(dot))
        elif mate.align == "opposite":
            aligned = dot <= -1.0 + 1e-4
            ang_err_deg = math.degrees(math.acos(-dot))
        else:
            raise ValueError(f"Unsupported mate.align: {mate.align!r}")
        if not aligned:
            misaligned_mates.append(
                {
                    "mate_id": mate.mate_id,
                    "align": mate.align,
                    "dot": round(dot, 6),
                    "angular_error_deg": round(ang_err_deg, 6),
                }
            )

        if mate.mate_type in ("coincident_axes", "concentric"):
            e1, e2 = _perp_basis(da)
            for ek in (e1, e2):
                row = np.zeros(n_var, dtype=np.float64)
                row[3 * ib : 3 * ib + 3] = ek
                row[3 * ia : 3 * ia + 3] = -ek
                rhs = float(np.dot(ek, oa - ob))
                rows_a.append(row)
                rows_b.append(rhs)
                row_mate_ids.append(mate.mate_id)
        elif mate.mate_type in ("face_mate", "face_gap"):
            g = float(canonical_float(mate.gap_mm)) if mate.mate_type == "face_gap" else 0.0
            row = np.zeros(n_var, dtype=np.float64)
            row[3 * ib : 3 * ib + 3] = da
            row[3 * ia : 3 * ia + 3] = -da
            rhs = g + float(np.dot(da, oa - ob))
            rows_a.append(row)
            rows_b.append(rhs)
            row_mate_ids.append(mate.mate_id)
        elif mate.mate_type == "bolt_pattern_align":
            g = float(canonical_float(mate.gap_mm))
            for k in range(3):
                row = np.zeros(n_var, dtype=np.float64)
                row[3 * ib + k] = 1.0
                row[3 * ia + k] = -1.0
                rhs = float(oa[k] - ob[k] + g * da[k])
                rows_a.append(row)
                rows_b.append(rhs)
                row_mate_ids.append(mate.mate_id)
        else:
            raise ValueError(f"Unsupported mate_type: {mate.mate_type}")

    if misaligned_mates:
        return AssemblySolveResult(
            status=SolverStatus.ORIENTATION_MISMATCH,
            exit_code=1,
            translations_mm={p: (0.0, 0.0, 0.0) for p in sorted_parts},
            dof=n_var,
            rank=0,
            equation_count=len(rows_a),
            redundant_count=0,
            max_residual_mm=0.0,
            conflicting_mates=tuple(m["mate_id"] for m in misaligned_mates),
            diagnostics={"misaligned_mates": misaligned_mates},
        )

    if not rows_a:
        return AssemblySolveResult(
            status=SolverStatus.UNDER_CONSTRAINED,
            exit_code=1,
            translations_mm={p: (0.0, 0.0, 0.0) for p in sorted_parts},
            dof=n_var,
            rank=0,
            equation_count=0,
            redundant_count=0,
            max_residual_mm=0.0,
            ungrounded_parts=tuple(sorted_parts),
        )

    A = np.vstack(rows_a)
    b = np.array(rows_b, dtype=np.float64)
    U, s, Vt = np.linalg.svd(A, full_matrices=False)
    s_max = float(s[0]) if len(s) > 0 else 0.0
    eps_rank = max(1e-10, 1e-8 * s_max)
    rank = int(np.sum(s > eps_rank))
    dof = n_var - rank
    m = A.shape[0]
    n_redundant = m - rank

    # Minimum-norm least-squares solution via SVD
    s_inv = np.array([1.0 / sv if sv > eps_rank else 0.0 for sv in s], dtype=np.float64)
    x = Vt.T @ (s_inv * (U.T @ b))
    residuals = np.abs(A @ x - b)
    max_res = float(np.max(residuals)) if len(residuals) else 0.0
    is_consistent = max_res <= tol_mm

    conflicting = sorted({row_mate_ids[i] for i in range(m) if residuals[i] > tol_mm})

    # Identify redundant mates via sequential row rank test (deterministic)
    redundant_mates: list[str] = []
    if n_redundant > 0:
        cur_rows: list[np.ndarray] = []
        cur_rank = 0
        for i in range(m):
            cand = np.vstack(cur_rows + [A[i : i + 1]]) if cur_rows else A[i : i + 1]
            r_new = int(np.linalg.matrix_rank(cand, tol=eps_rank))
            if r_new == cur_rank:
                if row_mate_ids[i] not in redundant_mates:
                    redundant_mates.append(row_mate_ids[i])
            else:
                cur_rows.append(A[i : i + 1])
                cur_rank = r_new

    if not is_consistent:
        status = SolverStatus.CONFLICTING
        exit_code = 1
    elif dof > 0:
        status = SolverStatus.UNDER_CONSTRAINED
        exit_code = 1
    elif n_redundant > 0:
        status = SolverStatus.OVER_CONSTRAINED
        exit_code = 0
    else:
        status = SolverStatus.WELL_CONSTRAINED
        exit_code = 0

    translations = {
        p: (float(x[3 * i]), float(x[3 * i + 1]), float(x[3 * i + 2]))
        for i, p in enumerate(sorted_parts)
    }
    return AssemblySolveResult(
        status=status,
        exit_code=exit_code,
        translations_mm=translations,
        dof=dof,
        rank=rank,
        equation_count=m,
        redundant_count=n_redundant,
        max_residual_mm=max_res,
        conflicting_mates=tuple(conflicting),
        redundant_mates=tuple(sorted(redundant_mates)),
    )


def check_disjoint_axial_layers(
    layers: Sequence[tuple[str, float, float]],
    touch_tol_mm: float = 1e-6,
) -> dict[str, Any]:
    """CX05 disjoint axial layer check: verifies sorted [z_min, z_max] intervals do not penetrate."""
    ordered = sorted(layers, key=lambda item: (item[1], item[2], item[0]))
    overlaps: list[dict[str, Any]] = []
    for (name_a, lo_a, hi_a), (name_b, lo_b, hi_b) in zip(ordered, ordered[1:]):
        if lo_a >= hi_a or lo_b >= hi_b:
            overlaps.append({"parts": [name_a, name_b], "reason": "DEGENERATE_INTERVAL"})
            continue
        penetration = hi_a - lo_b
        if penetration > touch_tol_mm:
            overlaps.append(
                {
                    "parts": [name_a, name_b],
                    "penetration_mm": round(penetration, 6),
                    "reason": "AXIAL_LAYER_OVERLAP",
                }
            )
    return {"passed": len(overlaps) == 0, "layer_count": len(ordered), "overlaps": overlaps}


# --- CX01 v2: Real STEP Dual-End-Plane Tube-to-Bore Clearance (CASE 02 + 8,512-pair BEM) ---

@dataclass(frozen=True)
class TubeBorePair:
    site_id: str
    part_name: str
    tube_origin: tuple[float, float, float] | None
    tube_axis: tuple[float, float, float] | None
    tube_od: float | None
    bore_origin_z0: tuple[float, float, float] | None
    bore_origin_z1: tuple[float, float, float] | None
    bore_axis: tuple[float, float, float] | None
    bore_diameter: float | None


@dataclass(frozen=True)
class TubeBoreClearanceResult:
    site_id: str
    part_name: str
    status: Literal["PASS", "INTERFERENCE", "REVERSED_AXIS", "TILT_EXCEEDED", "MISSING_EVIDENCE", "FAIL_NON_FINITE"]
    clearance_z0_mm: float | None
    clearance_z1_mm: float | None
    min_clearance_mm: float | None
    eccentricity_z0_mm: float | None
    eccentricity_z1_mm: float | None
    tilt_deg: float | None
    axis_reversed: bool = False


def check_tube_bore_pair(
    pair: TubeBorePair,
    require_same_polarity: bool = True,
    max_tilt_deg: float = 5.0,
) -> TubeBoreClearanceResult:
    """CX01 v2 dual-end-plane relative radial clearance check.

    Evaluates exact tube intersection with BOTH end planes (z0, z1) of the bore:
      c_k = r_bore - (e_k + r_tube / cos(theta))
    where e_k = || q_k - p_{b,k} ||_2.
    """
    if (
        pair.tube_origin is None
        or pair.tube_axis is None
        or pair.tube_od is None
        or pair.bore_origin_z0 is None
        or pair.bore_origin_z1 is None
        or pair.bore_axis is None
        or pair.bore_diameter is None
    ):
        return TubeBoreClearanceResult(
            site_id=pair.site_id,
            part_name=pair.part_name,
            status="MISSING_EVIDENCE",
            clearance_z0_mm=None,
            clearance_z1_mm=None,
            min_clearance_mm=None,
            eccentricity_z0_mm=None,
            eccentricity_z1_mm=None,
            tilt_deg=None,
        )

    pt0 = np.array(pair.tube_origin, dtype=np.float64)
    ut = np.array(pair.tube_axis, dtype=np.float64)
    pb0 = np.array(pair.bore_origin_z0, dtype=np.float64)
    pb1 = np.array(pair.bore_origin_z1, dtype=np.float64)
    ub = np.array(pair.bore_axis, dtype=np.float64)
    tube_od_f = float(pair.tube_od)
    bore_d_f = float(pair.bore_diameter)

    if not (
        np.isfinite(tube_od_f)
        and tube_od_f > 0.0
        and np.isfinite(bore_d_f)
        and bore_d_f > 0.0
        and np.all(np.isfinite(pt0))
        and np.all(np.isfinite(ut))
        and np.all(np.isfinite(pb0))
        and np.all(np.isfinite(pb1))
        and np.all(np.isfinite(ub))
    ):
        return TubeBoreClearanceResult(
            site_id=pair.site_id,
            part_name=pair.part_name,
            status="FAIL_NON_FINITE",
            clearance_z0_mm=None,
            clearance_z1_mm=None,
            min_clearance_mm=None,
            eccentricity_z0_mm=None,
            eccentricity_z1_mm=None,
            tilt_deg=None,
        )

    nt, nb = float(np.linalg.norm(ut)), float(np.linalg.norm(ub))
    if nt < 1e-12 or nb < 1e-12:
        return TubeBoreClearanceResult(
            site_id=pair.site_id,
            part_name=pair.part_name,
            status="MISSING_EVIDENCE",
            clearance_z0_mm=None,
            clearance_z1_mm=None,
            min_clearance_mm=None,
            eccentricity_z0_mm=None,
            eccentricity_z1_mm=None,
            tilt_deg=None,
        )
    ut /= nt
    ub /= nb

    cos_raw = float(np.dot(ut, ub))
    axis_reversed = cos_raw < 0.0
    cos_abs = min(1.0, abs(cos_raw))
    if cos_abs < 0.1:
        return TubeBoreClearanceResult(
            site_id=pair.site_id,
            part_name=pair.part_name,
            status="TILT_EXCEEDED",
            clearance_z0_mm=None,
            clearance_z1_mm=None,
            min_clearance_mm=None,
            eccentricity_z0_mm=None,
            eccentricity_z1_mm=None,
            tilt_deg=math.degrees(math.acos(cos_abs)),
            axis_reversed=axis_reversed,
        )

    tilt_deg = math.degrees(math.acos(cos_abs))
    r_tube = tube_od_f / 2.0
    r_bore = bore_d_f / 2.0
    r_eff = r_tube / cos_abs

    s0 = float(np.dot(pb0 - pt0, ub) / cos_raw)
    q0 = pt0 + s0 * ut
    e0 = float(np.linalg.norm(q0 - pb0))
    c0 = r_bore - (e0 + r_eff)

    s1 = float(np.dot(pb1 - pt0, ub) / cos_raw)
    q1 = pt0 + s1 * ut
    e1 = float(np.linalg.norm(q1 - pb1))
    c1 = r_bore - (e1 + r_eff)

    c_min = min(c0, c1)

    if axis_reversed and require_same_polarity:
        status: Literal["PASS", "INTERFERENCE", "REVERSED_AXIS", "TILT_EXCEEDED", "MISSING_EVIDENCE", "FAIL_NON_FINITE"] = "REVERSED_AXIS"
    elif tilt_deg > max_tilt_deg:
        status = "TILT_EXCEEDED"
    elif c_min < 0.0:
        status = "INTERFERENCE"
    else:
        status = "PASS"

    return TubeBoreClearanceResult(
        site_id=pair.site_id,
        part_name=pair.part_name,
        status=status,
        clearance_z0_mm=round(c0, 6),
        clearance_z1_mm=round(c1, 6),
        min_clearance_mm=round(c_min, 6),
        eccentricity_z0_mm=round(e0, 6),
        eccentricity_z1_mm=round(e1, 6),
        tilt_deg=round(tilt_deg, 6),
        axis_reversed=axis_reversed,
    )


def check_tube_bore_batch_vectorized(
    tube_xy: np.ndarray,
    bore_xy: np.ndarray,
    tube_od: float | np.ndarray | Sequence[float],
    bore_diameter: float | np.ndarray | Sequence[float],
    valid_mask: np.ndarray | None = None,
) -> dict[str, Any]:
    """Vectorized high-scale batch check (e.g., 8,512-pair BEM bundle reference)."""
    t_xy = np.asarray(tube_xy, dtype=np.float64)
    b_xy = np.asarray(bore_xy, dtype=np.float64)
    n = int(t_xy.shape[0])
    if valid_mask is None:
        valid_mask = np.ones(n, dtype=bool)
    else:
        valid_mask = np.asarray(valid_mask, dtype=bool)

    def _to_pair_array(val: float | np.ndarray | Sequence[float], name: str) -> np.ndarray:
        arr = np.asarray(val, dtype=np.float64)
        if arr.ndim == 0:
            return np.full(n, float(arr), dtype=np.float64)
        if arr.ndim == 1:
            if arr.shape[0] != n:
                raise ValueError(f"{name} length {arr.shape[0]} does not match pair count {n}")
            return arr
        raise ValueError(f"{name} must be a scalar or 1D sequence of length {n}, got shape {arr.shape}")

    t_od_arr = _to_pair_array(tube_od, "tube_od")
    b_dia_arr = _to_pair_array(bore_diameter, "bore_diameter")

    finite_mask = (
        np.all(np.isfinite(t_xy), axis=1)
        & np.all(np.isfinite(b_xy), axis=1)
        & np.isfinite(t_od_arr)
        & np.isfinite(b_dia_arr)
        & (t_od_arr > 0.0)
        & (b_dia_arr > 0.0)
    )
    missing_mask = ~valid_mask
    non_finite_mask = valid_mask & (~finite_mask)
    eval_mask = valid_mask & finite_mask

    missing = int(np.sum(missing_mask))
    non_finite = int(np.sum(non_finite_mask))

    if np.any(eval_mask):
        offsets = np.linalg.norm(t_xy[eval_mask] - b_xy[eval_mask], axis=1)
        pair_nominal_gaps = (b_dia_arr[eval_mask] - t_od_arr[eval_mask]) / 2.0
        clearances = pair_nominal_gaps - offsets
        interfering = int(np.sum(clearances < 0.0))
        passed = int(np.sum(clearances >= 0.0))
        nominal_gap_out: float | None = round(float(np.min(pair_nominal_gaps)), 6)
        min_c: float | None = round(float(np.min(clearances)), 6)
    else:
        interfering = 0
        passed = 0
        nominal_gap_out = None
        min_c = None

    accounted_total = passed + interfering + missing + non_finite
    return {
        "total_pairs": n,
        "passed": passed,
        "interfering": interfering,
        "missing_evidence": missing,
        "non_finite": non_finite,
        "accounted_total": accounted_total,
        "nominal_gap_mm": nominal_gap_out,
        "min_clearance_mm": min_c,
        "all_clear": (
            interfering == 0
            and missing == 0
            and non_finite == 0
            and accounted_total == n
        ),
    }
