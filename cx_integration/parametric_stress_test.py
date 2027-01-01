"""Module 09: parametric_stress_test — Perturbation Engines, Metamorphic Checks, 16 Mutations & CASE 01.

Inherits CX09 (step_response) with clean-room extensions:
- Perturbation engines: OAT, Full-Factorial, Pairwise IPO (clean-room Lei & Tai 1998), Seeded-Random
- Metamorphic & 2nd-order checks: monotonic volume/radius, 2nd-difference nonlinearity (catches
  symmetric endpoint bias like +0.3 mm³ on both ends), cross-part invariance, duplicate-nominal
- 16-class CAD fault-injection mutation suite
- CASE 01: Independent 1,001-point Decimal sweep of experiments/bem_four_pass/candidate.yaml
  cut_fraction 0.2000..0.3000 (step 0.0001) + Mode A (explicit diff) vs Mode B (frozen tubesheet)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from itertools import product
import math
import random
from typing import Any, Callable, Literal, Mapping, Sequence

from .core import sha256_canonical
from .design_intent import DesignIntentTree, OperatingMode, build_bem_four_pass_intent


@dataclass(frozen=True)
class SweepPlan:
    engine: str
    seed: int | None
    cases: tuple[dict[str, Any], ...]
    plan_digest: str


def _make_plan(engine: str, cases: list[dict[str, Any]], seed: int | None = None) -> SweepPlan:
    digest = sha256_canonical({"engine": engine, "seed": seed, "cases": cases})
    return SweepPlan(engine=engine, seed=seed, cases=tuple(cases), plan_digest=digest)


def oat_sweep(nominal: Mapping[str, Any], domains: Mapping[str, Sequence[Any]]) -> SweepPlan:
    """One-at-a-time perturbation sweep with duplicate-nominal elimination."""
    cases: list[dict[str, Any]] = [dict(nominal)]
    seen = {sha256_canonical(dict(nominal))}
    for k in sorted(domains.keys()):
        for val in domains[k]:
            c = dict(nominal)
            c[k] = val
            h = sha256_canonical(c)
            if h not in seen:
                seen.add(h)
                cases.append(c)
    return _make_plan("OAT", cases)


def full_factorial_sweep(domains: Mapping[str, Sequence[Any]], max_cases: int = 5000) -> SweepPlan:
    """Deterministic lexicographic full-factorial Cartesian sweep."""
    keys = sorted(domains.keys())
    total = 1
    for k in keys:
        total *= len(domains[k])
    if total > max_cases:
        raise ValueError(f"Full factorial size {total} exceeds max_cases={max_cases}")
    cases = [dict(zip(keys, combo)) for combo in product(*(domains[k] for k in keys))]
    return _make_plan("FULL_FACTORIAL", cases)


def pairwise_ipo_sweep(domains: Mapping[str, Sequence[Any]]) -> SweepPlan:
    """Clean-room In-Parameter-Order (IPO) 2-way covering array generator."""
    keys = sorted(domains.keys(), key=lambda k: (-len(domains[k]), k))
    if len(keys) < 2:
        return full_factorial_sweep(domains)

    # Start with Cartesian product of first two parameters
    k0, k1 = keys[0], keys[1]
    matrix: list[dict[str, Any]] = [{k0: v0, k1: v1} for v0 in domains[k0] for v1 in domains[k1]]

    for idx in range(2, len(keys)):
        kj = keys[idx]
        vals_j = list(domains[kj])
        prev_keys = keys[:idx]
        uncovered: set[tuple[str, Any, Any]] = {
            (pk, pv, vj) for pk in prev_keys for pv in domains[pk] for vj in vals_j
        }
        # Horizontal growth
        for row in matrix:
            best_v = vals_j[0]
            best_gain = -1
            for vj in vals_j:
                gain = sum(1 for pk in prev_keys if (pk, row[pk], vj) in uncovered)
                if gain > best_gain:
                    best_gain = gain
                    best_v = vj
            row[kj] = best_v
            for pk in prev_keys:
                uncovered.discard((pk, row[pk], best_v))

        # Vertical growth
        while uncovered:
            pk, pv, vj = sorted(uncovered, key=lambda t: (t[0], str(t[1]), str(t[2])))[0]
            new_row = {p: domains[p][0] for p in prev_keys}
            new_row[pk] = pv
            new_row[kj] = vj
            matrix.append(new_row)
            for p_prev in prev_keys:
                uncovered.discard((p_prev, new_row[p_prev], vj))

    # Normalize key order
    cases = [{k: row[k] for k in sorted(keys)} for row in matrix]
    return _make_plan("PAIRWISE_IPO", cases)


def seeded_random_sweep(
    domains: Mapping[str, Sequence[Any]],
    n_samples: int,
    seed: int = 20270101,
) -> SweepPlan:
    """Deterministic seeded random sweep over discrete domains."""
    rng = random.Random(seed)
    keys = sorted(domains.keys())
    cases: list[dict[str, Any]] = []
    for _ in range(n_samples):
        cases.append({k: rng.choice(list(domains[k])) for k in keys})
    return _make_plan("SEEDED_RANDOM", cases, seed=seed)


# --- Metamorphic & 2nd-Order Response Checks (CX09) ---

def check_monotonic_response(
    values: Sequence[float],
    expected_direction: Literal["increasing", "decreasing"],
    tol: float = 1e-6,
) -> dict[str, Any]:
    diffs = [values[i + 1] - values[i] for i in range(len(values) - 1)]
    if expected_direction == "increasing":
        ok = all(d > tol for d in diffs)
    else:
        ok = all(d < -tol for d in diffs)
    return {"passed": ok, "direction": expected_direction, "diffs": [round(d, 6) for d in diffs]}


def check_second_difference_nonlinearity(
    y_minus: float,
    y_zero: float,
    y_plus: float,
    expected_d2: float = 0.0,
    tol: float = 1e-3,
) -> dict[str, Any]:
    """CX09 second-difference check: catches symmetric endpoint bias missed by centered 1st diff."""
    d1 = 0.5 * (y_plus - y_minus)
    d2 = y_plus - 2.0 * y_zero + y_minus
    err = abs(d2 - expected_d2)
    return {
        "passed": err <= tol,
        "first_diff": round(d1, 6),
        "second_diff": round(d2, 6),
        "expected_d2": round(expected_d2, 6),
        "abs_error": round(err, 6),
    }


def check_cross_part_invariance(
    baseline_parts: Mapping[str, float],
    perturbed_parts: Mapping[str, float],
    unaffected_keys: Sequence[str],
    tol: float = 1e-4,
) -> dict[str, Any]:
    drifts = {}
    for k in unaffected_keys:
        delta = abs(float(perturbed_parts[k]) - float(baseline_parts[k]))
        if delta > tol:
            drifts[k] = round(delta, 6)
    return {"passed": len(drifts) == 0, "drifted_parts": drifts}


def check_duplicate_nominal(
    eval_fn: Callable[[Mapping[str, Any]], float],
    nominal: Mapping[str, Any],
    tol: float = 1e-9,
) -> dict[str, Any]:
    v1 = eval_fn(nominal)
    v2 = eval_fn(dict(nominal))
    delta = abs(v1 - v2)
    return {"passed": delta <= tol, "v1": v1, "v2": v2, "delta": delta}


# --- 16-Class Fault-Injection Mutation Suite ---

MUTATION_DEFECT_CLASSES: tuple[tuple[str, str], ...] = (
    ("hole_diameter_swap", "Swap nominal diameters of two hole families"),
    ("radial_interference", "Shift tube/hole oppositely causing negative radial clearance"),
    ("reversed_axis", "Invert extrusion or bore axis vector (+Z -> -Z)"),
    ("counterbore_side_flip", "Flip counterbore entry side from front (+Z) to back (-Z)"),
    ("missing_solid", "Drop one solid from multi-body assembly"),
    ("shifted_baffle", "Translate baffle axially out of nominal spacing"),
    ("unit_mismatch", "Scale geometry by 25.4 (in->mm) or wrong unit tag"),
    ("non_finite_value", "Inject NaN or Inf into parameter"),
    ("off_lattice_tube", "Perturb tube center off triangular lattice"),
    ("duplicate_handle", "Assign identical entity handle to two distinct features"),
    ("out_of_sheet_dim", "Push hole center beyond tubesheet outer edge margin"),
    ("hatch_shift", "Offset 2D section hatch origin from section boundary"),
    ("over_constrained_mate", "Add conflicting assembly mate constraint"),
    ("stale_snapshot", "Submit worker patch against outdated base_snapshot_hash"),
    ("cache_key_collision", "Omit distinguishing parameter from cache key"),
    ("symmetric_endpoint_bias", "Inject +0.3 mm³ on both endpoints (D1=0, D2=+0.6 mm³)"),
)


def check_dxf_hatch_alignment(dxf_path: Any, tol_mm: float = 0.05) -> dict[str, Any]:
    """Check that every DXF HATCH boundary path aligns with the section outer boundary bbox."""
    import ezdxf

    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()

    def _bbox_of_pts(pts: Sequence[tuple[float, float]]) -> tuple[float, float, float, float]:
        xs = [float(p[0]) for p in pts]
        ys = [float(p[1]) for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    boundary_pts: list[tuple[float, float]] = []
    for ent in msp.query("LWPOLYLINE"):
        for x, y, *_ in ent.get_points():
            boundary_pts.append((float(x), float(y)))
    if not boundary_pts:
        for c in msp.query("CIRCLE"):
            cx, cy = float(c.dxf.center.x), float(c.dxf.center.y)
            r = float(c.dxf.radius)
            boundary_pts.extend([(cx - r, cy - r), (cx + r, cy + r)])

    if not boundary_pts:
        return {"passed": False, "reason": "NO_SECTION_BOUNDARY", "hatch_count": 0, "max_offset_mm": None}

    b_bbox = _bbox_of_pts(boundary_pts)
    hatches = list(msp.query("HATCH"))
    if not hatches:
        return {"passed": False, "reason": "NO_HATCH_ENTITY", "hatch_count": 0, "max_offset_mm": None}

    hatch_bboxes: list[tuple[float, float, float, float]] = []
    max_offset = 0.0
    for h in hatches:
        h_pts: list[tuple[float, float]] = []
        for path in h.paths:
            if hasattr(path, "vertices"):
                for v in path.vertices:
                    h_pts.append((float(v[0]), float(v[1])))
            elif hasattr(path, "edges"):
                for edge in path.edges:
                    if hasattr(edge, "start"):
                        h_pts.append((float(edge.start[0]), float(edge.start[1])))
                    if hasattr(edge, "end"):
                        h_pts.append((float(edge.end[0]), float(edge.end[1])))
        if not h_pts:
            return {"passed": False, "reason": "EMPTY_HATCH_PATH", "hatch_count": len(hatches), "max_offset_mm": None}
        hb = _bbox_of_pts(h_pts)
        hatch_bboxes.append(hb)
        offset = max(abs(hb[i] - b_bbox[i]) for i in range(4))
        max_offset = max(max_offset, offset)

    return {
        "passed": max_offset <= tol_mm,
        "hatch_count": len(hatches),
        "max_offset_mm": round(max_offset, 6),
        "boundary_bbox": tuple(round(v, 6) for v in b_bbox),
        "hatch_bboxes": [tuple(round(v, 6) for v in hb) for hb in hatch_bboxes],
    }


def run_mutation_suite(
    validators: Mapping[str, Callable[..., Any]] | None = None,
) -> dict[str, Any]:
    """Execute deterministic fault-injection verification across all 16 defect classes.

    Args:
        validators: Optional dependency-injection mapping for adversarial testing
            (e.g., passing no-op PASS stubs to verify kill rate drops). Supported keys:
            ``monotonic_response``, ``tube_bore_pair``, ``compare_step_multiview``,
            ``cross_part_invariance``, ``dxf_hatch_alignment``,
            ``solve_translation_mates``, ``second_difference_nonlinearity``.
    """
    from pathlib import Path
    import tempfile

    import ezdxf

    from experiments.bem_four_pass.layout import audit, read_spec, sites
    from .agent_coordination import CoordinationCoordinator, OwnershipMap, WorkerPatchProposal
    from .assembly_solver import Mate, Port, SolverStatus, TubeBorePair, check_tube_bore_pair, solve_translation_mates
    from .cad_ir import CadIrError, FeatureOpNode, OperationGraph, ParamNode, bind_plan, build_circular_plate_graph
    from .core import get_live_backend
    from .feature_library import build_counterbore_plate
    from .visual_review import compare_step_multiview

    vmap = dict(validators) if validators else {}
    monotonic_fn = vmap.get("monotonic_response", check_monotonic_response)
    tube_bore_fn = vmap.get("tube_bore_pair", check_tube_bore_pair)
    step_diff_fn = vmap.get("compare_step_multiview", compare_step_multiview)
    invariance_fn = vmap.get("cross_part_invariance", check_cross_part_invariance)
    hatch_fn = vmap.get("dxf_hatch_alignment", check_dxf_hatch_alignment)
    mate_solver_fn = vmap.get("solve_translation_mates", solve_translation_mates)
    d2_fn = vmap.get("second_difference_nonlinearity", check_second_difference_nonlinearity)

    killed: dict[str, bool] = {}
    be = get_live_backend()

    with tempfile.TemporaryDirectory(prefix="cx_mut_") as td:
        td_p = Path(td)

        # 1. hole_diameter_swap -> REAL OCCT plates with nominal vs swapped hole diameters
        #    measured via backend.extract_cylindrical_faces()
        measured_radii: list[float] = []
        measured_vols: list[float] = []
        for hole_d in (10.0, 12.0, 10.0):
            plate = be.cut(
                be.make_cylinder(25.0, 10.0),
                [be.make_cylinder(hole_d / 2.0, 14.0, (0.0, 0.0, -2.0))],
            )
            cyls = be.extract_cylindrical_faces(plate)
            bore_faces = [c for c in cyls if c["radius"] < 20.0]
            measured_radii.append(bore_faces[0]["radius"] if bore_faces else 0.0)
            measured_vols.append(be.compute_metrics(plate).volume_mm3)
        hole_mono = monotonic_fn(measured_radii, "increasing")
        killed["hole_diameter_swap"] = bool((not hole_mono["passed"]) and measured_vols[0] > measured_vols[1])

        # 2. radial_interference -> CASE 02 negative gap detected
        c02 = tube_bore_fn(
            TubeBorePair("T1", "baffle", (-0.015, 0, 0), (0, 0, 1), 25.0, (0.015, 0, 0), (0.015, 0, 6), (0, 0, 1), 25.04)
        )
        killed["radial_interference"] = c02.status == "INTERFERENCE"

        # 3. reversed_axis
        rev = tube_bore_fn(
            TubeBorePair("T1", "baffle", (0, 0, 0), (0, 0, -1), 25.0, (0, 0, 0), (0, 0, 6), (0, 0, 1), 25.04)
        )
        killed["reversed_axis"] = rev.status == "REVERSED_AXIS"

        # 4. counterbore_side_flip -> REAL OCCT build + STEP export + compare_step_multiview
        cb_f, _, _ = build_counterbore_plate(be, 20.0, 12.0, 5.0, 8.0, 3.0, "front")
        cb_b, _, _ = build_counterbore_plate(be, 20.0, 12.0, 5.0, 8.0, 3.0, "back")
        pf, pb = td_p / "cb_f.step", td_p / "cb_b.step"
        be.export_step(cb_f, pf)
        be.export_step(cb_b, pb)
        nom_diff = step_diff_fn(be, pf, pf)
        mut_diff = step_diff_fn(be, pf, pb)
        killed["counterbore_side_flip"] = bool(
            nom_diff["passed"]
            and (not mut_diff["passed"])
            and mut_diff.get("verdict") == "CASE_03_COUNTERBORE_SIDE_MISMATCH"
        )

        # 5. missing_solid -> REAL OCCT 2-solid compound vs 1-solid mutated shape
        s1 = be.make_box(10.0, 10.0, 10.0, (0.0, 0.0, 0.0))
        s2 = be.make_box(10.0, 10.0, 10.0, (30.0, 0.0, 0.0))
        comp_nom = be.make_compound([s1, s2])
        m_nom = be.compute_metrics(comp_nom)
        m_mut = be.compute_metrics(s1)
        killed["missing_solid"] = bool(m_nom.solid_count == 2 and m_mut.solid_count == 1 and m_mut.solid_count != m_nom.solid_count)

        # 6. shifted_baffle -> REAL OCCT nominal vs +10 mm shifted baffle measured via compute_metrics()
        baf_nom = be.cut(be.make_cylinder(40.0, 8.0), [be.make_box(100.0, 30.0, 12.0, (-50.0, 20.0, -2.0))])
        baf_shifted = be.translate(baf_nom, (0.0, 0.0, 10.0))
        m_baf_nom = be.compute_metrics(baf_nom)
        m_baf_shift = be.compute_metrics(baf_shifted)
        killed["shifted_baffle"] = not invariance_fn(
            {"baffle_0": m_baf_nom.com_mm[2]},
            {"baffle_0": m_baf_shift.com_mm[2]},
            ["baffle_0"],
        )["passed"]

        # 12. hatch_shift -> REAL ezdxf outer boundary + shifted HATCH entity (+1.5 mm)
        dxf_p = td_p / "mut_hatch.dxf"
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        msp.add_lwpolyline([(0.0, 0.0), (40.0, 0.0), (40.0, 40.0), (0.0, 40.0)], close=True, dxfattribs={"layer": "BOUNDARY"})
        hatch = msp.add_hatch(color=2, dxfattribs={"layer": "HATCH"})
        hatch.paths.add_polyline_path(
            [(1.5, 0.0), (41.5, 0.0), (41.5, 40.0), (1.5, 40.0)],
            is_closed=True,
        )
        doc.saveas(dxf_p)
        hatch_res = hatch_fn(dxf_p)
        killed["hatch_shift"] = not bool(hatch_res["passed"])

        # 16. symmetric_endpoint_bias -> REAL 3-point parametric OCCT build (L-dL, L, L+dL)
        #     with deliberate +0.3 mm³ bias defect fused onto both endpoint builds
        def _build_beam(length_mm: float, bias_vol_mm3: float = 0.0) -> float:
            beam = be.make_box(length_mm, 1.0, 1.0, (0.0, 0.0, 0.0))
            if bias_vol_mm3 > 0.0:
                bias_boss = be.make_box(1.0, 1.0, bias_vol_mm3, (0.0, 0.0, 1.0))
                beam = be.fuse([beam, bias_boss])
            return be.compute_metrics(beam).volume_mm3

        y_minus = _build_beam(90.0, bias_vol_mm3=0.3)
        y_zero = _build_beam(100.0, bias_vol_mm3=0.0)
        y_plus = _build_beam(110.0, bias_vol_mm3=0.3)
        d2_chk = d2_fn(y_minus, y_zero, y_plus, expected_d2=0.0, tol=1e-3)
        killed["symmetric_endpoint_bias"] = (not d2_chk["passed"]) and (
            "second_diff" not in d2_chk or abs(d2_chk["second_diff"] - 0.6) < 1e-3
        )

    # 7. unit_mismatch
    spec = read_spec()
    try:
        sites({**spec, "unit": "in"})
        killed["unit_mismatch"] = False
    except ValueError:
        killed["unit_mismatch"] = True
    # 8. non_finite_value
    try:
        sites({**spec, "od": float("nan")})
        killed["non_finite_value"] = False
    except ValueError:
        killed["non_finite_value"] = True
    # 9. off_lattice_tube
    rows = sites(spec)
    n0, k0, x0, y0 = rows[0]
    try:
        audit(spec, [(n0, k0, x0 + 0.25, y0), *rows[1:]])
        killed["off_lattice_tube"] = False
    except ValueError:
        killed["off_lattice_tube"] = True
    # 10. duplicate_handle -> REAL CAD IR OperationGraph duplicate node_id rejection
    bad_g = OperationGraph(
        graph_id="dup_node_test",
        params=(ParamNode("r", "var", 10.0, "mm"),),
        ops=(
            FeatureOpNode(node_id="H1", op_kind="base", op_version="1.0", category="primitive"),
            FeatureOpNode(node_id="H1", op_kind="cut", op_version="1.0", category="boolean"),
        ),
        leaf_ids=("H1",),
    )
    try:
        bind_plan(bad_g)
        killed["duplicate_handle"] = False
    except (CadIrError, ValueError):
        killed["duplicate_handle"] = True
    # 11. out_of_sheet_dim
    try:
        sites({**spec, "edge_web": 20.0})
        killed["out_of_sheet_dim"] = False
    except ValueError:
        killed["out_of_sheet_dim"] = True
    # 13. over_constrained_mate (conflicting stackup)
    res_mate = mate_solver_fn(
        ["A", "B"],
        [Port("A", "p0", "plane", (0, 0, 0), (0, 0, 1)), Port("B", "p0", "plane", (0, 0, 0), (0, 0, -1))],
        [
            Mate("m0", "ground", "A", "p0"),
            Mate("m1", "face_gap", "A", "p0", "B", "p0", gap_mm=10.0),
            Mate("m2", "face_gap", "A", "p0", "B", "p0", gap_mm=12.0),
        ],
    )
    killed["over_constrained_mate"] = res_mate.status == SolverStatus.CONFLICTING
    # 14. stale_snapshot
    coord = CoordinationCoordinator({"pitch": 32.0})
    plan = coord.create_plan("p1", OwnershipMap({"a": frozenset({"pitch"})}))
    stale_dec = coord.merge_proposals(
        plan,
        [WorkerPatchProposal("w1", "p1", "a", "0" * 64, 0, {"pitch": 32.1})],
    )
    killed["stale_snapshot"] = stale_dec.state == "MERGE_REJECTED"
    # 15. cache_key_collision
    g = build_circular_plate_graph()
    p_a = bind_plan(g, overrides={"bolt_count": 4})
    p_b = bind_plan(g, overrides={"bolt_count": 6})
    killed["cache_key_collision"] = p_a.cache_key_dict()["P3_bolt_pattern"] != p_b.cache_key_dict()["P3_bolt_pattern"]

    total = len(MUTATION_DEFECT_CLASSES)
    n_killed = sum(1 for v in killed.values() if v)
    return {
        "total_classes": total,
        "killed_count": n_killed,
        "mutation_score": round(n_killed / total, 4),
        "details": killed,
    }



# --- CASE 01: Independent 1,001-Point cut_fraction Sweep + Mode A / Mode B ---

def _baffle_hole_count(p: Mapping[str, Any], rows: Sequence[tuple[str, int, float, float]]) -> int:
    line = p["baffle_od"] * (0.5 - p["cut_fraction"])
    hole_r = p["baffle_hole"] / 2.0
    return sum(1 for _, _, _, y in rows if y + hole_r <= line)


def evaluate_edit_against_intent(
    intent: DesignIntentTree,
    affected_params: Sequence[str],
    audit_ok: bool,
    has_diff: bool,
) -> dict[str, Any]:
    """Evaluate a proposed parametric edit genuinely against a DesignIntentTree.

    Checks audit feasibility and whether any affected parameter is frozen in `intent.mode`.
    """
    frozen = intent.frozen_params_for_mode()
    editable = intent.editable_params_for_mode()
    if intent.mode == OperatingMode.MODE_B_FROZEN_TUBESHEET:
        blocked_params = sorted(p for p in affected_params if p in frozen or p not in editable)
    else:
        blocked_params = sorted(p for p in affected_params if p in frozen)

    if not audit_ok:
        return {
            "allowed": False,
            "status": "REFUSED_INFEASIBLE",
            "mode": intent.mode.value,
            "blocked_params": blocked_params,
            "intent_hash": intent.intent_hash(),
        }
    if blocked_params:
        status = (
            "REFUSED_FROZEN_TUBESHEET"
            if intent.mode == OperatingMode.MODE_B_FROZEN_TUBESHEET
            else "REFUSED_FROZEN_PARAMETER"
        )
        return {
            "allowed": False,
            "status": status,
            "mode": intent.mode.value,
            "blocked_params": blocked_params,
            "intent_hash": intent.intent_hash(),
        }
    if has_diff:
        unknown_or_ok = [p for p in affected_params if p in editable]
        return {
            "allowed": True,
            "status": "ALLOWED_WITH_EXPLICIT_DIFF",
            "mode": intent.mode.value,
            "editable_affected": sorted(unknown_or_ok),
            "blocked_params": [],
            "intent_hash": intent.intent_hash(),
        }
    return {
        "allowed": True,
        "status": "ALLOWED",
        "mode": intent.mode.value,
        "blocked_params": [],
        "intent_hash": intent.intent_hash(),
    }


def run_case01_cut_fraction_sweep(
    start_tick: int = 2000,
    end_tick: int = 3000,
    baseline_cf: float = 0.25,
) -> dict[str, Any]:
    """CASE 01: Independent 1,001-point sweep of BEM four-pass cut_fraction 0.2000..0.3000.

    Returns exact preserved / shifted / infeasible counts, 0.25 -> 0.28 transition diff,
    and real Mode A (open) vs Mode B (frozen tubesheet) DesignIntentTree verdicts.
    """
    from experiments.bem_four_pass.layout import audit, read_spec, sites

    base_spec = read_spec()
    base_spec["cut_fraction"] = baseline_cf
    base_rows = sites(base_spec)
    audit(base_spec, base_rows)
    base_map = {r[0]: (r[2], r[3]) for r in base_rows}
    base_baffle_holes = _baffle_hole_count(base_spec, base_rows)

    intent_mode_a = build_bem_four_pass_intent(mode=OperatingMode.MODE_A_OPEN)
    intent_mode_b = build_bem_four_pass_intent(mode=OperatingMode.MODE_B_FROZEN_TUBESHEET)

    preserved = 0
    shifted = 0
    infeasible = 0
    transition_028: dict[str, Any] | None = None
    mode_a_feasible = 0
    mode_b_feasible = 0
    mode_b_refusals = 0

    for tick in range(start_tick, end_tick + 1):
        cf_dec = Decimal(tick) / Decimal(10000)
        cf = float(cf_dec)
        trial = {**base_spec, "cut_fraction": cf}
        try:
            rows = sites(trial)
            audit(trial, rows)
        except ValueError:
            infeasible += 1
            verdict_a = evaluate_edit_against_intent(intent_mode_a, ("pitch",), audit_ok=False, has_diff=True)
            verdict_b = evaluate_edit_against_intent(intent_mode_b, ("pitch",), audit_ok=False, has_diff=True)
            if verdict_a["allowed"]:
                mode_a_feasible += 1
            if verdict_b["allowed"]:
                mode_b_feasible += 1
            else:
                mode_b_refusals += 1
            continue

        cur_map = {r[0]: (r[2], r[3]) for r in rows}
        added = set(cur_map) - set(base_map)
        removed = set(base_map) - set(cur_map)
        moved = [
            k
            for k in (set(cur_map) & set(base_map))
            if math.hypot(cur_map[k][0] - base_map[k][0], cur_map[k][1] - base_map[k][1]) > 1e-6
        ]
        n_changed = len(added) + len(moved)
        has_shift = bool(added or removed or moved)
        affected_params = ("pitch",) if has_shift else ()
        verdict_a = evaluate_edit_against_intent(intent_mode_a, affected_params, audit_ok=True, has_diff=has_shift)
        verdict_b = evaluate_edit_against_intent(intent_mode_b, affected_params, audit_ok=True, has_diff=has_shift)

        if not has_shift:
            preserved += 1
        else:
            shifted += 1
        if verdict_a["allowed"]:
            mode_a_feasible += 1
        if verdict_b["allowed"]:
            mode_b_feasible += 1
        else:
            mode_b_refusals += 1

        if tick == 2800:
            bh_028 = _baffle_hole_count(trial, rows)
            transition_028 = {
                "from_cut_fraction": baseline_cf,
                "to_cut_fraction": cf,
                "tubes_added": len(added),
                "tubes_removed": len(removed),
                "tubes_moved": len(moved),
                "tubes_shifted_total": n_changed,
                "baffle_holes_before": base_baffle_holes,
                "baffle_holes_after": bh_028,
                "mode_a_status": verdict_a["status"],
                "mode_b_status": verdict_b["status"],
            }

    total = end_tick - start_tick + 1
    return {
        "total_runs": total,
        "preserved": preserved,
        "shifted": shifted,
        "infeasible": infeasible,
        "sum_check": preserved + shifted + infeasible == total,
        "mode_a_feasible": mode_a_feasible,
        "mode_b_feasible": mode_b_feasible,
        "mode_b_refused": mode_b_refusals,
        "baseline_baffle_holes": base_baffle_holes,
        "transition_025_to_028": transition_028,
    }
