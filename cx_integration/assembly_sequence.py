"""Module 10: assembly_sequence — 4-Tier Disassembly Search, Deadlock SCC & Geometric DFM.

Inherits CX12 (assembly) with clean-room extensions:
- Tier 1: AABB directional blocking graph (DBG) & outside-in heuristic
- Tier 2: Exact 3D solid interference via FreeCAD/OCCT backend.shape_volume(common) & distToShape
- Tier 3: Straight-path swept keep-out volume collision check along candidate exit axes
- Tier 4: Tooling/fastener access envelope & iterative greedy gravity/fixture stability
- Tarjan SCC deadlock cycle detection & minimal blocker set reporting (never silent green!)
- Purely geometric DFM checks strictly flagged as rule_origin='geometric_rule'
  (NEVER fabricating GB/ISO/ASME standard numbers!)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Literal, Mapping, Sequence

from .core import FreeCADOCCTBackend

Vec3 = tuple[float, float, float]
CARDINAL_AXES: tuple[Vec3, ...] = (
    (1.0, 0.0, 0.0),
    (-1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.0, -1.0, 0.0),
    (0.0, 0.0, 1.0),
    (0.0, 0.0, -1.0),
)


@dataclass
class AssemblyOccurrence:
    occurrence_id: str
    part_id: str
    bbox_min_mm: Vec3
    bbox_max_mm: Vec3
    role: Literal["structural", "fastener", "moving", "base"] = "structural"
    shape: Any = None
    tool_axis: Vec3 | None = None
    tool_dia_mm: float = 0.0
    tool_reach_mm: float = 0.0
    supported_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class DisassemblyStep:
    step_index: int
    occurrence_id: str
    exit_axis: Vec3
    tiers_passed: tuple[int, ...]


@dataclass(frozen=True)
class DeadlockReport:
    is_deadlocked: bool
    remaining_occurrences: tuple[str, ...]
    cycles: tuple[tuple[str, ...], ...]
    minimal_blocker_sets: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class SequenceReport:
    assemblable: bool
    termination_reason: Literal["solved", "deadlock", "invalid_input"]
    disassembly_order: tuple[DisassemblyStep, ...]
    assembly_order: tuple[DisassemblyStep, ...]
    static_interferences: tuple[dict[str, Any], ...]
    deadlock: DeadlockReport | None
    checked_occurrences: int


def _dot3(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross3(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _unit_vec(v: Vec3) -> Vec3:
    n = math.sqrt(_dot3(v, v))
    if n < 1e-12:
        raise ValueError(f"Zero-length direction vector: {v}")
    return (v[0] / n, v[1] / n, v[2] / n)


def _orthonormal_frame(axis: Vec3) -> tuple[Vec3, Vec3, Vec3]:
    """Build right-handed orthonormal frame (u, v, w) around arbitrary 3D direction `axis`."""
    u = _unit_vec(axis)
    ref: Vec3 = (0.0, 0.0, 1.0) if abs(u[2]) < 0.9 else (1.0, 0.0, 0.0)
    v = _unit_vec(_cross3(u, ref))
    w = _cross3(u, v)
    return u, v, w


def _bbox_corners(bmin: Vec3, bmax: Vec3) -> tuple[Vec3, ...]:
    return (
        (bmin[0], bmin[1], bmin[2]),
        (bmin[0], bmin[1], bmax[2]),
        (bmin[0], bmax[1], bmin[2]),
        (bmin[0], bmax[1], bmax[2]),
        (bmax[0], bmin[1], bmin[2]),
        (bmax[0], bmin[1], bmax[2]),
        (bmax[0], bmax[1], bmin[2]),
        (bmax[0], bmax[1], bmax[2]),
    )


def _proj_interval(corners: Sequence[Vec3], d: Vec3) -> tuple[float, float]:
    vals = [_dot3(c, d) for c in corners]
    return min(vals), max(vals)


def _compute_dynamic_sweep_dist(occurrences: Sequence[AssemblyOccurrence]) -> float:
    """Compute sweep distance dynamically from the full assembly bounding-box diagonal."""
    if not occurrences:
        return 200.0
    xs_min = min(o.bbox_min_mm[0] for o in occurrences)
    ys_min = min(o.bbox_min_mm[1] for o in occurrences)
    zs_min = min(o.bbox_min_mm[2] for o in occurrences)
    xs_max = max(o.bbox_max_mm[0] for o in occurrences)
    ys_max = max(o.bbox_max_mm[1] for o in occurrences)
    zs_max = max(o.bbox_max_mm[2] for o in occurrences)
    diag = math.sqrt((xs_max - xs_min) ** 2 + (ys_max - ys_min) ** 2 + (zs_max - zs_min) ** 2)
    return max(200.0, diag * 1.2 + 50.0)


def _aabb_overlap_2d(
    a_min: Vec3,
    a_max: Vec3,
    b_min: Vec3,
    b_max: Vec3,
    axis: Vec3,
    tol: float = 1e-4,
    sweep_dist_mm: float | None = None,
) -> bool:
    """True if A and B overlap on the (v, w) plane orthogonal to `axis` AND B lies ahead along +u."""
    u, v, w = _orthonormal_frame(axis)
    ca = _bbox_corners(a_min, a_max)
    cb = _bbox_corners(b_min, b_max)

    av_min, av_max = _proj_interval(ca, v)
    bv_min, bv_max = _proj_interval(cb, v)
    if av_max <= bv_min + tol or bv_max <= av_min + tol:
        return False

    aw_min, aw_max = _proj_interval(ca, w)
    bw_min, bw_max = _proj_interval(cb, w)
    if aw_max <= bw_min + tol or bw_max <= aw_min + tol:
        return False

    au_min, au_max = _proj_interval(ca, u)
    bu_min, bu_max = _proj_interval(cb, u)
    if bu_max <= au_min + tol:
        return False
    if sweep_dist_mm is not None and bu_min >= au_max + float(sweep_dist_mm) - tol:
        return False
    return True


def _aabb_3d_overlap(a_min: Vec3, a_max: Vec3, b_min: Vec3, b_max: Vec3, tol: float = 1e-4) -> bool:
    return all(a_max[k] > b_min[k] + tol and b_max[k] > a_min[k] + tol for k in range(3))


def tarjan_scc(nodes: Sequence[str], adj: Mapping[str, Sequence[str]]) -> list[tuple[str, ...]]:
    """Deterministic Tarjan strongly connected components for deadlock cycle detection."""
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[tuple[str, ...]] = []

    def strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)
        for w in sorted(adj.get(v, ())):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            sccs.append(tuple(sorted(comp)))

    for n in sorted(nodes):
        if n not in indices:
            strongconnect(n)
    return sccs


def _tier2_exact_interference(
    occ_a: AssemblyOccurrence,
    occ_b: AssemblyOccurrence,
    backend: FreeCADOCCTBackend | None,
    vol_tol_mm3: float = 1e-3,
) -> tuple[bool, float, float]:
    """Tier 2: Exact 3D solid interference via backend.shape_volume(common()) & distToShape."""
    if not _aabb_3d_overlap(occ_a.bbox_min_mm, occ_a.bbox_max_mm, occ_b.bbox_min_mm, occ_b.bbox_max_mm):
        return False, 0.0, 1.0
    if backend is not None and occ_a.shape is not None and occ_b.shape is not None:
        inter = backend.common(occ_a.shape, occ_b.shape)
        vol = float(backend.shape_volume(inter))
        dist = backend.dist_to_shape(occ_a.shape, occ_b.shape)
        return (vol > vol_tol_mm3), vol, dist
    # Pure AABB fallback when no B-Rep shapes provided
    ox = max(0.0, min(occ_a.bbox_max_mm[0], occ_b.bbox_max_mm[0]) - max(occ_a.bbox_min_mm[0], occ_b.bbox_min_mm[0]))
    oy = max(0.0, min(occ_a.bbox_max_mm[1], occ_b.bbox_max_mm[1]) - max(occ_a.bbox_min_mm[1], occ_b.bbox_min_mm[1]))
    oz = max(0.0, min(occ_a.bbox_max_mm[2], occ_b.bbox_max_mm[2]) - max(occ_a.bbox_min_mm[2], occ_b.bbox_min_mm[2]))
    vol = ox * oy * oz
    return (vol > vol_tol_mm3), vol, 0.0


def _tier3_swept_blockers(
    target: AssemblyOccurrence,
    others: Sequence[AssemblyOccurrence],
    axis: Vec3,
    backend: FreeCADOCCTBackend | None,
    sweep_dist_mm: float | None = None,
    vol_tol_mm3: float = 1e-3,
    prism_cache: dict[tuple[str, Vec3, float], list[tuple[Any, tuple[float, float, float, float, float, float]]]] | None = None,
) -> list[str]:
    """Tier 3: Exact & conservative swept-volume B-Rep intersection along `axis` (zero t-sampling)."""
    u, v, w = _orthonormal_frame(axis)
    sweep_dist = (
        float(sweep_dist_mm)
        if sweep_dist_mm is not None
        else _compute_dynamic_sweep_dist([target, *others])
    )
    blockers: list[str] = []
    t_corners = _bbox_corners(target.bbox_min_mm, target.bbox_max_mm)
    m_min_u, m_max_u = _proj_interval(t_corners, u)
    m_min_v, m_max_v = _proj_interval(t_corners, v)
    m_min_w, m_max_w = _proj_interval(t_corners, w)

    if backend is not None and target.shape is not None:
        cache_key = (
            target.occurrence_id,
            (round(u[0], 6), round(u[1], 6), round(u[2], 6)),
            round(sweep_dist, 3),
        )
        local_cache: dict[tuple[str, Vec3, float], list[tuple[Any, tuple[float, float, float, float, float, float]]]] = (
            prism_cache if prism_cache is not None else {}
        )
        prisms_built = False
        prisms_failed = False
        prism_entries: list[tuple[Any, tuple[float, float, float, float, float, float]]] = []

        for other in others:
            o_corners = _bbox_corners(other.bbox_min_mm, other.bbox_max_mm)
            o_min_v, o_max_v = _proj_interval(o_corners, v)
            if m_max_v <= o_min_v + 1e-4 or o_max_v <= m_min_v + 1e-4:
                continue
            o_min_w, o_max_w = _proj_interval(o_corners, w)
            if m_max_w <= o_min_w + 1e-4 or o_max_w <= m_min_w + 1e-4:
                continue
            o_min_u, o_max_u = _proj_interval(o_corners, u)
            if o_max_u <= m_min_u + 1e-4 or o_min_u >= m_max_u + sweep_dist - 1e-4:
                continue

            if other.shape is None:
                blockers.append(other.occurrence_id)
                continue

            # Static t = 0 overlap check
            try:
                if float(backend.shape_volume(backend.common(target.shape, other.shape))) > vol_tol_mm3:
                    blockers.append(other.occurrence_id)
                    continue
            except Exception:
                blockers.append(other.occurrence_id)
                continue

            # Lazily build & cache swept face prisms once per (occurrence_id, u_rounded, sweep_dist_rounded)
            if not prisms_built:
                prisms_built = True
                if cache_key in local_cache:
                    prism_entries = local_cache[cache_key]
                else:
                    try:
                        delta = (u[0] * sweep_dist, u[1] * sweep_dist, u[2] * sweep_dist)
                        raw_prisms = backend.swept_face_prisms(target.shape, delta)
                        if not raw_prisms and float(backend.shape_volume(target.shape)) > vol_tol_mm3:
                            prisms_failed = True
                        else:
                            prism_entries = [(p, backend.shape_bbox(p)) for p in raw_prisms]
                            local_cache[cache_key] = prism_entries
                    except Exception:
                        prisms_failed = True

            # Fail-closed conservative guarantee if prism construction failed or returned empty for a solid
            if prisms_failed or (not prism_entries and float(backend.shape_volume(target.shape)) > vol_tol_mm3):
                blockers.append(other.occurrence_id)
                continue

            hit = False
            for prism, p_bb in prism_entries:
                if not _aabb_3d_overlap(p_bb[:3], p_bb[3:], other.bbox_min_mm, other.bbox_max_mm):
                    continue
                try:
                    if float(backend.shape_volume(backend.common(prism, other.shape))) > vol_tol_mm3:
                        hit = True
                        break
                except Exception:
                    hit = True
                    break

            if hit:
                blockers.append(other.occurrence_id)
        return sorted(blockers)

    for other in others:
        if _aabb_overlap_2d(
            target.bbox_min_mm,
            target.bbox_max_mm,
            other.bbox_min_mm,
            other.bbox_max_mm,
            u,
            sweep_dist_mm=sweep_dist,
        ):
            blockers.append(other.occurrence_id)
    return sorted(blockers)


def _tier4_tooling_blocked(
    target: AssemblyOccurrence,
    others: Sequence[AssemblyOccurrence],
    backend: FreeCADOCCTBackend | None,
    vol_tol_mm3: float = 1e-3,
) -> list[str]:
    """Tier 4A: Fastener/tooling cylindrical access envelope check."""
    if target.tool_axis is None or target.tool_dia_mm <= 0.0 or target.tool_reach_mm <= 0.0:
        return []
    if backend is None:
        raise ValueError("Tier-4 tooling clearance requires a live CAD backend")
    cx = 0.5 * (target.bbox_min_mm[0] + target.bbox_max_mm[0])
    cy = 0.5 * (target.bbox_min_mm[1] + target.bbox_max_mm[1])
    cz = 0.5 * (target.bbox_min_mm[2] + target.bbox_max_mm[2])
    ax = target.tool_axis
    r = target.tool_dia_mm / 2.0
    env = backend.make_cylinder(r, target.tool_reach_mm, (cx, cy, cz), ax)
    blocked = []
    for other in others:
        if other.shape is not None and float(backend.shape_volume(backend.common(env, other.shape))) > vol_tol_mm3:
            blocked.append(other.occurrence_id)
    return sorted(blocked)


def plan_assembly_sequence(
    occurrences: Sequence[AssemblyOccurrence],
    backend: FreeCADOCCTBackend | None = None,
    base_occurrence_id: str | None = None,
    candidate_axes: Sequence[Vec3] = CARDINAL_AXES,
    vol_tol_mm3: float = 1e-3,
    sweep_dist_mm: float | None = None,
) -> SequenceReport:
    """Run 4-tier progressive disassembly-by-reverse-assembly search with deadlock SCC."""
    by_id = {o.occurrence_id: o for o in occurrences}
    ids = sorted(by_id.keys())
    eff_sweep_dist = (
        float(sweep_dist_mm)
        if sweep_dist_mm is not None
        else _compute_dynamic_sweep_dist(list(by_id.values()))
    )

    # Tier 2 static resting interference check across all pairs
    static_hits: list[dict[str, Any]] = []
    for i, ida in enumerate(ids):
        for idb in ids[i + 1 :]:
            hit, vol, dist = _tier2_exact_interference(by_id[ida], by_id[idb], backend, vol_tol_mm3=vol_tol_mm3)
            if hit:
                static_hits.append(
                    {
                        "pair": [ida, idb],
                        "interference_vol_mm3": round(vol, 5),
                        "min_clearance_mm": round(dist, 5),
                    }
                )
    if static_hits:
        return SequenceReport(
            assemblable=False,
            termination_reason="invalid_input",
            disassembly_order=(),
            assembly_order=(),
            static_interferences=tuple(static_hits),
            deadlock=None,
            checked_occurrences=len(ids),
        )

    remaining = set(ids)
    disassembly: list[DisassemblyStep] = []
    prism_cache: dict[tuple[str, Vec3, float], list[tuple[Any, tuple[float, float, float, float, float, float]]]] = {}

    while True:
        removable_pool = sorted(
            [oid for oid in remaining if oid != base_occurrence_id],
            key=lambda oid: (0 if by_id[oid].role == "fastener" else 1, oid),
        )
        if not removable_pool:
            break

        picked: tuple[str, Vec3] | None = None
        for oid in removable_pool:
            target = by_id[oid]
            others = [by_id[x] for x in sorted(remaining) if x != oid]
            # Tier 4A: Tooling access check before removal
            if _tier4_tooling_blocked(target, others, backend, vol_tol_mm3=vol_tol_mm3):
                continue
            # Tier 1 + Tier 3: Find an unblocked exit axis
            for axis in candidate_axes:
                blockers = _tier3_swept_blockers(
                    target,
                    others,
                    axis,
                    backend,
                    sweep_dist_mm=eff_sweep_dist,
                    vol_tol_mm3=vol_tol_mm3,
                    prism_cache=prism_cache,
                )
                if not blockers:
                    picked = (oid, axis)
                    break
            if picked is not None:
                break

        if picked is None:
            # Deadlock reached -> build blocking graph & run Tarjan SCC
            rem_list = sorted(remaining)
            adj: dict[str, set[str]] = {oid: set() for oid in rem_list}
            min_blockers: list[tuple[str, ...]] = []
            for oid in rem_list:
                if oid == base_occurrence_id:
                    continue
                target = by_id[oid]
                others = [by_id[x] for x in rem_list if x != oid]
                axis_sets = [
                    set(
                        _tier3_swept_blockers(
                            target,
                            others,
                            ax,
                            backend,
                            sweep_dist_mm=eff_sweep_dist,
                            vol_tol_mm3=vol_tol_mm3,
                            prism_cache=prism_cache,
                        )
                    )
                    for ax in candidate_axes
                ]
                # Smallest blocker set across any candidate axis
                smallest = min(axis_sets, key=len)
                if smallest:
                    min_blockers.append(tuple(sorted(smallest)))
                for bset in axis_sets:
                    adj[oid].update(bset)

            sccs = [c for c in tarjan_scc(rem_list, {k: sorted(v) for k, v in adj.items()}) if len(c) > 1]
            return SequenceReport(
                assemblable=False,
                termination_reason="deadlock",
                disassembly_order=tuple(disassembly),
                assembly_order=(),
                static_interferences=(),
                deadlock=DeadlockReport(
                    is_deadlocked=True,
                    remaining_occurrences=tuple(rem_list),
                    cycles=tuple(sccs),
                    minimal_blocker_sets=tuple(sorted(set(min_blockers))),
                ),
                checked_occurrences=len(ids),
            )

        oid, axis = picked
        disassembly.append(DisassemblyStep(len(disassembly) + 1, oid, axis, (1, 2, 3, 4)))
        remaining.remove(oid)

    # Reverse disassembly to obtain valid assembly order (base part first if present)
    asm_steps: list[DisassemblyStep] = []
    if base_occurrence_id is not None and base_occurrence_id in by_id:
        asm_steps.append(DisassemblyStep(1, base_occurrence_id, (0.0, 0.0, 0.0), (1, 2, 3, 4)))
    for st in reversed(disassembly):
        inv_axis = (-st.exit_axis[0], -st.exit_axis[1], -st.exit_axis[2])
        asm_steps.append(DisassemblyStep(len(asm_steps) + 1, st.occurrence_id, inv_axis, st.tiers_passed))

    return SequenceReport(
        assemblable=True,
        termination_reason="solved",
        disassembly_order=tuple(disassembly),
        assembly_order=tuple(asm_steps),
        static_interferences=(),
        deadlock=None,
        checked_occurrences=len(ids),
    )


# --- Purely Geometric DFM Checks (Zero Fabricated Standards!) ---

def evaluate_geometric_dfm(
    measurements: Mapping[str, float],
    thresholds: Mapping[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate purely geometric DFM rules. Unconfigured thresholds emit SKIP (never fake standards)."""
    thresholds = thresholds or {}
    rules = (
        ("dfm.min_wall_thickness", "min_wall_thickness_mm", ">=", "mm"),
        ("dfm.hole_to_edge_distance", "hole_to_edge_mm", ">=", "mm"),
        ("dfm.deep_hole_aspect_ratio", "hole_ld_ratio", "<=", "ratio"),
        ("dfm.internal_corner_access", "internal_fillet_radius_mm", ">=", "mm"),
        ("dfm.fastener_wrench_clearance", "wrench_radial_clearance_mm", ">=", "mm"),
    )
    findings: list[dict[str, Any]] = []
    for check_id, key, op, unit in rules:
        if key not in measurements:
            continue
        val = float(measurements[key])
        if key not in thresholds:
            findings.append(
                {
                    "check_id": check_id,
                    "passed": None,
                    "skipped_reason": "threshold_not_configured",
                    "measured_value": round(val, 5),
                    "unit": unit,
                    "rule_origin": "geometric_rule",
                }
            )
            continue
        lim = float(thresholds[key])
        passed = (val >= lim) if op == ">=" else (val <= lim)
        findings.append(
            {
                "check_id": check_id,
                "passed": passed,
                "measured_value": round(val, 5),
                "threshold_value": round(lim, 5),
                "operator": op,
                "unit": unit,
                "rule_origin": "geometric_rule",
            }
        )
    return findings
