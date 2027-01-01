"""Comprehensive pytest suite for CX-INTEGRATION-V1.

Covers:
- All 10 integrated clean-room modules under cx_integration/
- Mandatory public regressions CASE 01 .. CASE 05
- 5-pair cross-review adversarial edge cases
- Benchmarks A (6 parts), B (4 assemblies), C (BEM800 392-tube + legacy 220-tube)
- 5 End-to-End integrated workflows
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from cx_integration.agent_coordination import (
    CoordinationCoordinator,
    OwnershipMap,
    WorkerPatchProposal,
    bem_four_pass_coupling_gate,
    run_parallel_workers,
)
from cx_integration.agent_repair import ValidationOutcome, run_bounded_repair
from cx_integration.assembly_sequence import (
    AssemblyOccurrence,
    evaluate_geometric_dfm,
    plan_assembly_sequence,
    tarjan_scc,
)
from cx_integration.assembly_solver import (
    Mate,
    Port,
    SolverStatus,
    TubeBorePair,
    check_disjoint_axial_layers,
    check_tube_bore_batch_vectorized,
    check_tube_bore_pair,
    solve_translation_mates,
)
from cx_integration.benchmarks import (
    run_benchmark_a_parts,
    run_benchmark_b_assemblies,
    run_benchmark_c_bem800,
    run_case01_to_05,
    run_five_e2e_workflows,
)
from cx_integration.cad_ir import (
    BuildCache,
    CadIrCycleError,
    FeatureOpNode,
    InputRef,
    OperationGraph,
    ParamNode,
    bind_plan,
    build_circular_plate_graph,
    deterministic_topo_sort,
    execute_plan,
    verify_incremental_equivalence,
)
from cx_integration.core import (
    Frame3D,
    canonical_json,
    detect_kernels,
    get_live_backend,
    sha256_canonical,
)
from cx_integration.design_intent import (
    OperatingMode,
    build_bc07_flange_intent,
    build_bem_four_pass_intent,
)
from cx_integration.feature_library import (
    BoltedFlangeSpec,
    FEATURE_CATALOG_NAMES,
    FeatureError,
    build_bolted_flange,
    build_counterbore_plate,
)
from cx_integration.geometry_selector import (
    AnalyticFaceSelector,
    FallbackChain,
    ShoulderBetweenSelector,
    TagSelector,
    extract_brep_snapshot,
    resolve_selector,
)
from cx_integration.parametric_stress_test import (
    check_cross_part_invariance,
    check_duplicate_nominal,
    check_monotonic_response,
    check_second_difference_nonlinearity,
    full_factorial_sweep,
    oat_sweep,
    pairwise_ipo_sweep,
    run_case01_cut_fraction_sweep,
    run_mutation_suite,
    seeded_random_sweep,
)
from cx_integration.reverse_engineering import (
    audit_stl_mesh,
    recognize_step_part,
    recognize_stl_spacer,
)
from cx_integration.visual_review import (
    check_projection_standard,
    compare_step_multiview,
    extract_dxf_evidence,
)


@pytest.fixture(scope="module")
def backend():
    return get_live_backend()


# ---------------------------------------------------------------------------
# 1. Core & Kernel Detection
# ---------------------------------------------------------------------------
def test_core_kernel_detection_and_canonical_hash():
    kernels = detect_kernels()
    assert any(k["available"] for k in kernels.values()), f"No OCCT kernel available: {kernels}"
    # Canonical hash must be key-order independent and normalize -0.0 -> 0.0
    h1 = sha256_canonical({"b": -0.0, "a": 1.0})
    h2 = sha256_canonical({"a": 1.0, "b": 0.0})
    assert h1 == h2
    assert canonical_json({"x": -0.0}) == '{"x":0.0}'
    frame = Frame3D(origin=(1.0, 2.0, 3.0))
    assert np.allclose(frame.z_axis, (0.0, 0.0, 1.0))


# ---------------------------------------------------------------------------
# 2. Module 01: CAD IR (CX02) + CASE 05
# ---------------------------------------------------------------------------
def test_cad_ir_cycle_detection():
    g = OperationGraph(
        graph_id="cyclic_test",
        params=(ParamNode("r", "var", 10.0, "mm"),),
        ops=(
            FeatureOpNode(node_id="A", op_kind="base", op_version="1.0", category="primitive", inputs=(InputRef("B"),)),
            FeatureOpNode(node_id="B", op_kind="cut", op_version="1.0", category="boolean", inputs=(InputRef("A"),)),
        ),
        leaf_ids=("B",),
    )
    with pytest.raises(CadIrCycleError):
        bind_plan(g)


def test_cad_ir_case05_incremental_equivalence(backend):
    g = build_circular_plate_graph()
    cache = BuildCache()
    execute_plan(g, bind_plan(g), backend=backend, cache=cache)
    for override in [
        {"center_hole_d": 24.0},
        {"bolt_count": 6},
        {"bolt_phase_deg": 30.0},
        {"chamfer_dist": 2.0},
        {"thickness": 24.0},
    ]:
        plan = bind_plan(g, overrides=override)
        inc = execute_plan(g, plan, backend=backend, cache=cache)
        full = execute_plan(g, plan, backend=backend, cache=None)
        eq = verify_incremental_equivalence(inc, full)
        assert eq["equivalent"] is True
        assert eq["leaves"]["P6_chamfer_top"]["vol_rel_err"] < 1e-6


# ---------------------------------------------------------------------------
# 3. Module 02: Feature Library (CX04) + Cross-Review Pair 1
# ---------------------------------------------------------------------------
def test_feature_library_catalog_and_wall_guard(backend):
    assert len(FEATURE_CATALOG_NAMES) >= 20
    # Valid flange
    _, m = build_bolted_flange(backend, BoltedFlangeSpec(165.0, 61.5, 19.0, 125.0, 4, 18.0))
    assert m.is_valid and m.volume_mm3 > 0
    # Invalid flange (bolt hole breaches OD) must raise FeatureError
    with pytest.raises(FeatureError):
        build_bolted_flange(backend, BoltedFlangeSpec(100.0, 60.0, 19.0, 96.0, 4, 18.0))


# ---------------------------------------------------------------------------
# 4. Module 03: Geometry Selector (CX03) + Module 07: Visual Review (CASE 03)
# ---------------------------------------------------------------------------
def test_case03_counterbore_selector_and_3d_symdiff(backend, tmp_path):
    s_front, m_front, _ = build_counterbore_plate(backend, 20.0, 12.0, 5.0, 8.0, 3.0, "front")
    s_back, m_back, _ = build_counterbore_plate(backend, 20.0, 12.0, 5.0, 8.0, 3.0, "back")
    assert abs(m_front.volume_mm3 - m_back.volume_mm3) < 1e-3

    # ShoulderBetweenSelector must resolve exact Z=9.0 vs Z=3.0
    sel = ShoulderBetweenSelector(
        outer_bore=AnalyticFaceSelector(surface_type="CYLINDER", radius=8.0, radius_tol=0.05),
        inner_bore=AnalyticFaceSelector(surface_type="CYLINDER", radius=5.0, radius_tol=0.05),
    )
    snap_f = extract_brep_snapshot(s_front)
    snap_b = extract_brep_snapshot(s_back)
    res_f = resolve_selector(snap_f, sel)
    res_b = resolve_selector(snap_b, sel)
    assert res_f.status == "UNIQUE" and res_b.status == "UNIQUE"
    zf = {f.face_id: f for f in snap_f.faces}[res_f.matches[0]].centroid[2]
    zb = {f.face_id: f for f in snap_b.faces}[res_b.matches[0]].centroid[2]
    assert abs(zf - 9.0) < 0.05
    assert abs(zb - 3.0) < 0.05

    # FallbackChain: missing tag falls back to analytic selector
    chain = FallbackChain(
        primary=TagSelector("nonexistent_tag"),
        fallback=AnalyticFaceSelector(surface_type="CYLINDER", radius=8.0, radius_tol=0.05),
    )
    fc_res = resolve_selector(snap_f, chain)
    assert fc_res.status == "UNIQUE"

    # Visual + 3D Boolean symmetric difference
    p_f = tmp_path / "front.step"
    p_b = tmp_path / "back.step"
    backend.export_step(s_front, p_f)
    backend.export_step(s_back, p_b)
    diff = compare_step_multiview(backend, p_f, p_b)
    expected = 2.0 * math.pi * (8.0**2 - 5.0**2) * 3.0
    assert abs(diff["boolean_3d"]["symdiff_mm3"] - expected) < 0.5
    assert diff["verdict"] == "CASE_03_COUNTERBORE_SIDE_MISMATCH"


# ---------------------------------------------------------------------------
# 5. Module 04: Assembly Solver (CX01 v2 + CX05) + CASE 02
# ---------------------------------------------------------------------------
def test_case02_radial_interference_and_overconstrained_solver():
    p_opp = check_tube_bore_pair(
        TubeBorePair("s1", "b1", (-0.015, 0.0, 0.0), (0.0, 0.0, 1.0), 25.0, (0.015, 0.0, 0.0), (0.015, 0.0, 36.0), (0.0, 0.0, 1.0), 25.04)
    )
    assert abs(p_opp.min_clearance_mm - (-0.01)) < 1e-6
    assert p_opp.status == "INTERFERENCE"

    p_same = check_tube_bore_pair(
        TubeBorePair("s2", "b1", (0.015, 0.0, 0.0), (0.0, 0.0, 1.0), 25.0, (0.015, 0.0, 0.0), (0.015, 0.0, 36.0), (0.0, 0.0, 1.0), 25.04)
    )
    assert abs(p_same.min_clearance_mm - 0.02) < 1e-6
    assert p_same.status == "PASS"

    # Over-constrained conflicting mate detection
    res = solve_translation_mates(
        parts=["a", "b"],
        ports=[
            Port("a", "p", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            Port("b", "p", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
        ],
        mates=[
            Mate("g", "ground", "a", "p"),
            Mate("m1", "face_gap", "a", "p", "b", "p", gap_mm=10.0),
            Mate("m2", "face_gap", "a", "p", "b", "p", gap_mm=25.0),
        ],
    )
    assert res.status == SolverStatus.CONFLICTING

    # 8,512-pair vectorized batch
    xy = np.zeros((8512, 2), dtype=float)
    b = check_tube_bore_batch_vectorized(xy, xy, 25.0, 25.04)
    assert b["total_pairs"] == 8512 and b["interfering"] == 0

    # Disjoint axial layers
    lay = check_disjoint_axial_layers([("a", 0.0, 10.0), ("b", 8.0, 20.0)])
    assert lay["passed"] is False


# ---------------------------------------------------------------------------
# 6. Module 05: Agent Coordination (CX06) + CASE 04 + Stale Snapshot Guard
# ---------------------------------------------------------------------------
def test_case04_write_skew_and_stale_snapshot_rejection(tmp_path):
    import yaml

    cand = yaml.safe_load((Path(__file__).resolve().parent.parent / "experiments/bem_four_pass/candidate.yaml").read_text())
    coord = CoordinationCoordinator(cand, state_dir=tmp_path / "coord")
    own = OwnershipMap({"agent_a": frozenset({"pitch"}), "agent_b": frozenset({"edge_web"})})
    plan = coord.create_plan("p1", own, expected_workers=["agent_a", "agent_b"])
    props = run_parallel_workers(
        plan,
        coord.head,
        {"agent_a": lambda s: {"pitch": 32.3}, "agent_b": lambda s: {"edge_web": 14.0}},
    )
    dec = coord.merge_proposals(plan, props, coupling_gate=bem_four_pass_coupling_gate)
    assert dec.state == "MERGE_REJECTED"
    assert coord.head.params["pitch"] == 32
    assert coord.head.params["edge_web"] == 10
    assert (tmp_path / "coord" / "handoff_audit.jsonl").exists()

    # Ownership violation check
    bad_prop = WorkerPatchProposal(
        proposal_id="bad_1",
        plan_id=plan.plan_id,
        worker_id="agent_a",
        base_snapshot_hash=plan.base_snapshot_hash,
        base_revision=plan.base_revision,
        writes={"edge_web": 12.0},
    )
    dec_bad = coord.merge_proposals(plan, [bad_prop, props[1]], coupling_gate=bem_four_pass_coupling_gate)
    assert dec_bad.state == "MERGE_REJECTED"
    assert any(d.code == "OUT_OF_SCOPE_WRITE" for d in dec_bad.diagnostics)


# ---------------------------------------------------------------------------
# 7. Module 06: Design Intent & Bounded Repair (CX07)
# ---------------------------------------------------------------------------
def test_design_intent_mode_b_and_bounded_repair():
    intent_b = build_bem_four_pass_intent(OperatingMode.MODE_B_FROZEN_TUBESHEET)
    assert "pitch" in intent_b.frozen_params_for_mode()
    assert "edge_web" in intent_b.frozen_params_for_mode()

    flange_intent = build_bc07_flange_intent(bcd_candidates=(115.0, 120.0, 125.0))

    def _val(p):
        ok = float(p["bcd"]) >= 120.0
        return ValidationOutcome(
            passed_invariants=frozenset({"lig"}) if ok else frozenset(),
            failed_invariants=frozenset() if ok else frozenset({"lig"}),
            affected_params=frozenset({"bcd"}),
            status="PASS" if ok else "FAIL",
            reason="ok" if ok else "bcd too small",
        )

    # P0-05: Without step_recheck_fn, MUST NOT return REPAIRED!
    rec_no_step = run_bounded_repair(flange_intent, {"bcd": 100.0}, _val, step_recheck_fn=None)
    assert rec_no_step.final_status == "GEOMETRY_RECHECK_REQUIRED"
    assert rec_no_step.final_status != "REPAIRED"

    rec_unverified = run_bounded_repair(flange_intent, {"bcd": 100.0}, _val, step_recheck_fn=None, require_step_recheck=False)
    assert rec_unverified.final_status == "REPAIRED_PARAMS_ONLY_UNVERIFIED"
    assert rec_unverified.final_status != "REPAIRED"

    # With passing STEP/geometry recheck, returns REPAIRED
    rec_ok = run_bounded_repair(
        flange_intent,
        {"bcd": 100.0},
        _val,
        step_recheck_fn=lambda trial: ("PASS", f"verified bcd={trial['bcd']}"),
    )
    assert rec_ok.final_status == "REPAIRED"
    assert rec_ok.repaired_params["bcd"] == 120.0


# ---------------------------------------------------------------------------
# 8. Module 08: Reverse Engineering (CX11)
# ---------------------------------------------------------------------------
def test_reverse_engineering_step_stl_and_open_mesh_reject(backend, tmp_path):
    sp = backend.cut(backend.make_cylinder(20.0, 15.0), [backend.make_cylinder(10.0, 15.0)])
    step_p = tmp_path / "sp.step"
    stl_p = tmp_path / "sp.stl"
    backend.export_step(sp, step_p)
    backend.export_stl(sp, stl_p, linear_deflection=0.05)

    r_step = recognize_step_part(backend, step_p)
    assert r_step.part_family == "coaxial_spacer"
    assert abs(r_step.reconstructed_spec["outer_radius_mm"] - 20.0) < 0.05

    r_stl = recognize_stl_spacer(stl_p, backend=backend)
    assert r_stl.part_family == "coaxial_spacer"
    assert r_stl.residuals is not None and r_stl.residuals.hausdorff_mm < 0.5

    # Open mesh rejection
    open_tris = np.array([[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 10.0, 0.0]]], dtype=np.float64)
    audit = audit_stl_mesh(open_tris)
    assert audit["valid"] is False


# ---------------------------------------------------------------------------
# 9. Module 09: Parametric Stress Test (CX09) + CASE 01
# ---------------------------------------------------------------------------
def test_parametric_stress_test_case01_and_mutations():
    c01 = run_case01_cut_fraction_sweep()
    assert c01["total_runs"] == 1001
    assert c01["preserved"] == 327
    assert c01["shifted"] == 608
    assert c01["infeasible"] == 66
    assert c01["transition_025_to_028"]["tubes_shifted_total"] == 40

    mut = run_mutation_suite()
    assert mut["total_classes"] == 16 and mut["killed_count"] == 16

    assert len(oat_sweep({"a": 1, "b": 2}, {"a": [1, 2, 3], "b": [2, 4]}).cases) == 4
    assert len(full_factorial_sweep({"a": [1, 2], "b": [10, 20, 30]}).cases) == 6
    assert len(pairwise_ipo_sweep({"a": [1, 2, 3], "b": [1, 2], "c": [1, 2, 3]}).cases) >= 9
    assert len(seeded_random_sweep({"a": [0.0, 5.0, 10.0]}, n_samples=5, seed=42).cases) == 5
    assert check_duplicate_nominal(lambda p: float(p["a"]) * 2.0, {"a": 5.0})["passed"] is True
    assert check_monotonic_response([10.0, 20.0, 30.0], "increasing")["passed"] is True
    assert check_second_difference_nonlinearity(1.0, 4.0, 9.0, expected_d2=2.0)["passed"] is True
    assert check_cross_part_invariance({"p1": 10.0, "p2": 20.0}, {"p1": 10.0, "p2": 25.0}, unaffected_keys=["p1"])["passed"] is True


# ---------------------------------------------------------------------------
# 10. Module 10: Assembly Sequence & DFM (CX12)
# ---------------------------------------------------------------------------
def test_assembly_sequence_deadlock_scc_and_dfm():
    sccs = tarjan_scc(["A", "B", "C"], {"A": ["B"], "B": ["A"], "C": ["A"]})
    assert any(set(c) == {"A", "B"} for c in sccs)

    seq = plan_assembly_sequence(
        [
            AssemblyOccurrence("base", "base", (-50.0, -50.0, 0.0), (50.0, 50.0, 10.0)),
            AssemblyOccurrence("cover", "cover", (-50.0, -50.0, 10.0), (50.0, 50.0, 20.0)),
        ],
        base_occurrence_id="base",
    )
    assert seq.assemblable is True

    dfm_bad = evaluate_geometric_dfm({"min_wall_thickness_mm": 0.5, "hole_to_edge_mm": 1.0}, thresholds={"min_wall_thickness_mm": 2.0, "hole_to_edge_mm": 3.0})
    assert any(d["passed"] is False for d in dfm_bad)


# ---------------------------------------------------------------------------
# 11. Full Integrated Verification (CASE 01-05 + Benchmarks A/B/C + 5 E2E)
# ---------------------------------------------------------------------------
def test_full_cases_benchmarks_and_e2e(backend, tmp_path):
    cases = run_case01_to_05(backend, tmp_path / "cases")
    for k, v in cases.items():
        assert v["status"] == "PASS", f"{k} failed: {v}"

    ba = run_benchmark_a_parts(backend, tmp_path / "ba")
    assert ba["status"] == "PASS" and ba["part_count"] >= 5

    bb = run_benchmark_b_assemblies(backend)
    assert bb["status"] == "PASS" and bb["assembly_count"] == 4

    bc = run_benchmark_c_bem800(backend)
    assert bc["status"] == "PASS" and bc["legacy_220_two_pass_preserved"] is True

    e2e = run_five_e2e_workflows(backend, tmp_path / "e2e")
    for k, v in e2e.items():
        assert v["status"] == "PASS", f"{k} failed: {v}"


# ---------------------------------------------------------------------------
# 12. Reviewer Adversarial Blind Tests (P0-03 Square Hollow Tube & True 3D IoU, P0-04 Thin 19mm Obstacle)
# ---------------------------------------------------------------------------
def test_p0_03_square_hollow_tube_rejected_and_true_3d_iou(backend, tmp_path):
    # Exact reviewer blind test: 40x40 outer, 20x20 inner, h=15 watertight square hollow tube (32 triangles)
    outer_box = backend.make_box(40.0, 40.0, 15.0, (-20.0, -20.0, 0.0))
    inner_box = backend.make_box(20.0, 20.0, 19.0, (-10.0, -10.0, -2.0))
    sq_tube = backend.cut(outer_box, [inner_box])
    sq_stl = tmp_path / "square_hollow_tube.stl"
    backend.export_stl(sq_tube, sq_stl, linear_deflection=0.1)

    res_sq = recognize_stl_spacer(sq_stl, backend=backend)
    assert res_sq.status == "PARTIAL_UNSUPPORTED"
    assert res_sq.status != "VERIFIED_EXACT"
    assert res_sq.rejection_reason is not None and "NON_CIRCULAR" in res_sq.rejection_reason

    # True 3D IoU check: two identical-volume spatially disjoint cylinders MUST have iou_3d == 0.0 (never 1.0!)
    c1 = backend.make_cylinder(10.0, 15.0, (0.0, 0.0, 0.0))
    c2 = backend.make_cylinder(10.0, 15.0, (100.0, 0.0, 0.0))
    bdiff = backend.boolean_symmetric_diff_volume(c1, c2)
    assert bdiff["iou_3d"] == 0.0
    assert bdiff["intersection_mm3"] == 0.0


def test_p0_04_thin_obstacle_at_19mm_caught(backend):
    # Reviewer blind test: moving block (z=0..10) travels +Z by 200mm;
    # thin 2mm obstacle at z=28..30 is hit at d=18..20mm (peak at 19mm, between old 10mm and 30mm samples!)
    moving_shape = backend.make_box(10.0, 10.0, 10.0, (-5.0, -5.0, 0.0))
    thin_obs_shape = backend.make_box(2.0, 2.0, 2.0, (-1.0, -1.0, 28.0))  # 2x2x2 = 8 mm³ (4 mm³ at d=19mm!)
    occ_move = AssemblyOccurrence("mover", "mover", (-5.0, -5.0, 0.0), (5.0, 5.0, 10.0), shape=moving_shape)
    occ_obs = AssemblyOccurrence("thin_obs", "obs", (-1.0, -1.0, 28.0), (1.0, 1.0, 30.0), shape=thin_obs_shape)

    # Restrict candidate exit axis to +Z only -> MUST detect thin_obs blocking mover!
    seq = plan_assembly_sequence(
        [occ_obs, occ_move],
        backend=backend,
        base_occurrence_id="thin_obs",
        candidate_axes=((0.0, 0.0, 1.0),),
    )
    assert seq.assemblable is False


# ---------------------------------------------------------------------------
# 13. R3 Red-Team Regression Suite (All 8 P0 + 6 P1 Blockers)
# ---------------------------------------------------------------------------
def test_r3_backend_parity_and_nan_and_orientation():
    import inspect
    from cx_integration.core import FreeCADOCCTBackend, Build123dOCPBackend

    fc_pub = {n for n, m in inspect.getmembers(FreeCADOCCTBackend, predicate=inspect.isfunction) if not n.startswith("_")}
    b3_pub = {n for n, m in inspect.getmembers(Build123dOCPBackend, predicate=inspect.isfunction) if not n.startswith("_")}
    assert fc_pub == b3_pub, f"Backend method mismatch: fc-b3={fc_pub - b3_pub}, b3-fc={b3_pub - fc_pub}"

    # P0-B: NaN/Inf MUST fail both tube-bore checkers
    bad_pair = TubeBorePair(site_id='p_nan', part_name='ts', tube_origin=(0.0, 0.0, 0.0), tube_axis=(0.0, 0.0, 1.0), tube_od=float('nan'), bore_origin_z0=(0.0, 0.0, 0.0), bore_origin_z1=(0.0, 0.0, 10.0), bore_axis=(0.0, 0.0, 1.0), bore_diameter=25.5)
    assert check_tube_bore_pair(bad_pair).status == "FAIL_NON_FINITE"
    batch_nan = check_tube_bore_batch_vectorized(
        np.array([[float("nan"), 0.0]]), np.array([[0.0, 0.0]]), tube_od=25.0, bore_diameter=25.5
    )
    assert batch_nan["all_clear"] is False and batch_nan["non_finite"] == 1

    # P1: 90-deg misaligned port normals MUST return ORIENTATION_MISMATCH
    res_mis = solve_translation_mates(
        parts=["a", "b"],
        ports=[
            Port("a", "p", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            Port("b", "p", "plane", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
        ],
        mates=[
            Mate("g", "ground", "a", "p"),
            Mate("m1", "face_mate", "a", "p", "b", "p", align="opposite"),
        ],
    )
    assert res_mis.status == SolverStatus.ORIENTATION_MISMATCH


def test_r3_re_polygons_eccentric_and_swept_diagonal_channel(backend, tmp_path):
    from cx_integration.assembly_sequence import _tier3_swept_blockers

    # P0-E: 2.0 mm eccentric STEP bore MUST be rejected
    c_out = backend.make_cylinder(10.0, 20.0, (0.0, 0.0, 0.0))
    c_in = backend.make_cylinder(6.0, 24.0, (2.0, 0.0, -2.0))
    ecc = backend.cut(c_out, [c_in])
    ecc_p = tmp_path / "ecc.step"
    backend.export_step(ecc, ecc_p)
    r_ecc = recognize_step_part(backend, ecc_p)
    assert r_ecc.status == "REJECTED" and "NON_COAXIAL" in (r_ecc.rejection_reason or "")

    # P0-G: 0.2 mm pin vs 0.5 mm web inside 190 mm C-channel MUST be caught
    ch_body = backend.make_box(40.0, 40.0, 190.0, (-20.0, -20.0, 10.0))
    ch_cut1 = backend.make_box(30.0, 30.0, 114.5, (-15.0, -15.0, 10.0))
    ch_cut2 = backend.make_box(30.0, 30.0, 75.0, (-15.0, -15.0, 125.0))
    channel = backend.cut(ch_body, [ch_cut1, ch_cut2])
    pin = backend.make_box(4.0, 4.0, 0.2, (-2.0, -2.0, 0.0))
    occs = [
        AssemblyOccurrence("pin", "pin", (-2.0, -2.0, 0.0), (2.0, 2.0, 0.2), shape=pin),
        AssemblyOccurrence("channel", "channel", (-20.0, -20.0, 10.0), (20.0, 20.0, 200.0), shape=channel),
    ]
    assert "channel" in _tier3_swept_blockers(occs[0], [occs[1]], (0.0, 0.0, 1.0), backend=backend)

    # P0-H: Diagonal (1,1,0) extraction dead-on collision MUST be caught
    m_diag = backend.make_box(4.0, 4.0, 4.0, (-2.0, -2.0, -2.0))
    o_diag = backend.make_box(4.0, 4.0, 4.0, (8.0, 8.0, -2.0))
    u_diag = (1.0 / (2.0 ** 0.5), 1.0 / (2.0 ** 0.5), 0.0)
    occ_d = [
        AssemblyOccurrence("m", "m", (-2.0, -2.0, -2.0), (2.0, 2.0, 2.0), shape=m_diag),
        AssemblyOccurrence("obs", "obs", (8.0, 8.0, -2.0), (12.0, 12.0, 2.0), shape=o_diag),
    ]
    assert "obs" in _tier3_swept_blockers(occ_d[0], [occ_d[1]], u_diag, backend=backend)
def test_r3_stl_without_backend_never_claims_verified(tmp_path):
    """Calling recognize_stl_spacer with backend=None must not claim VERIFIED_WITH_TOLERANCE."""
    from cx_integration.core import get_live_backend
    from cx_integration.reverse_engineering import recognize_stl_spacer

    be = get_live_backend()
    outer = be.make_cylinder(20.0, 15.0)
    inner = be.make_cylinder(10.0, 15.0)
    spacer = be.cut(outer, [inner])
    stl_path = tmp_path / "spacer_nobackend.stl"
    be.export_stl(spacer, stl_path)
    res = recognize_stl_spacer(stl_path, backend=None)
    assert res.status == "PARTIAL_UNSUPPORTED"
    assert res.rejection_reason is not None and "UNVERIFIED_2D_ONLY" in res.rejection_reason
def test_r4_build123d_mock_vector_empty_bool_and_cyl_axis():
    """P0-01: Verify Build123dOCPBackend handles non-subscriptable Vectors, None booleans, and cylindrical wall vs axis center."""
    from cx_integration.core import Build123dOCPBackend, _vec_xyz

    class MockB3DVector:
        """Iterable, non-subscriptable vector matching build123d.Vector v0.13.0."""
        def __init__(self, x, y, z):
            self.X, self.Y, self.Z = float(x), float(y), float(z)
        def __iter__(self):
            return iter((self.X, self.Y, self.Z))

    class MockAxis:
        def __init__(self, pos, direction):
            self.position = pos
            self.direction = direction

    class MockShape:
        def __init__(self, vol, disjoint=False):
            self._vol = vol
            self._disjoint = disjoint
        @property
        def volume(self):
            return self._vol
        def solids(self):
            return [self] if self._vol > 0 else []
        def __and__(self, other):
            return None if (self._disjoint or other._disjoint) else MockShape(min(self._vol, other._vol))
        def __sub__(self, other):
            return self if (self._disjoint or other._disjoint) else MockShape(max(0.0, self._vol - other._vol))
        def tessellate(self, deflection):
            return ([MockB3DVector(1, 2, 3), MockB3DVector(4, 5, 6), MockB3DVector(7, 8, 9)], [(0, 1, 2)])

    class MockCylFace:
        geom_type = "GeomType.CYLINDER"
        radius = 12.75
        area = 3204.42
        axis_of_rotation = MockAxis(MockB3DVector(100.0, -50.0, 0.0), MockB3DVector(0.0, 0.0, 1.0))
        def center(self):
            # Intentionally on the cylinder wall (offset by radius 12.75 in X!)
            return MockB3DVector(112.75, -50.0, 20.0)
        def vertices(self):
            return [MockB3DVector(112.75, -50.0, 0.0), MockB3DVector(112.75, -50.0, 40.0)]

    class MockCylContainer:
        def faces(self):
            return [MockCylFace()]

    be = Build123dOCPBackend.__new__(Build123dOCPBackend)
    assert _vec_xyz(MockB3DVector(1, 2, 3)) == (1.0, 2.0, 3.0)
    verts, tris = be.tessellate(MockShape(10.0))
    assert verts[0] == (1.0, 2.0, 3.0) and tris == [(0, 1, 2)]

    # P0-01B: disjoint shapes returning None from &
    diff = be.boolean_symmetric_diff_volume(MockShape(100.0, disjoint=True), MockShape(50.0, disjoint=True))
    assert diff["intersection_mm3"] == 0.0 and diff["iou_3d"] == 0.0
    assert be.shape_volume(None) == 0.0
    assert be.shape_is_valid(None) is False

    # P0-01C: cylindrical face center must be on hole axis (100, -50, 20), NOT wall (112.75, -50, 20)
    cyls = be.extract_cylindrical_faces(MockCylContainer())
    assert len(cyls) == 1
    assert abs(cyls[0]["center"][0] - 100.0) < 1e-6
    assert abs(cyls[0]["center"][1] - (-50.0)) < 1e-6
    assert abs(cyls[0]["center"][2] - 20.0) < 1e-6


def test_r4_lug_vs_lug_132mm_collision_caught_and_mode_b_real_gate():
    """P0-03 & P1-01: Catch 100mm+lug parallel-offset collision at t=132mm, and verify real Mode B gate."""
    from cx_integration.core import get_live_backend
    from cx_integration.assembly_sequence import AssemblyOccurrence, plan_assembly_sequence
    from cx_integration.design_intent import OperatingMode, build_bem_four_pass_intent
    from cx_integration.parametric_stress_test import evaluate_edit_against_intent

    be = get_live_backend()
    # Moving: 100mm body (x=0..10, y=0..10, z=0..100) + 1x1x1 lug at (x=10..11, y=0..1, z=10..11)
    m_body = be.make_box(10.0, 10.0, 100.0, (0.0, 0.0, 0.0))
    m_lug = be.make_box(1.0, 1.0, 1.0, (10.0, 0.0, 10.0))
    moving = be.fuse([m_body, m_lug])
    m_bb = be.shape_bbox(moving)

    # Fixed: parallel-offset 100mm body (x=11..21, y=0..10, z=100..200) + 1x1x1 lug at (x=10..11, y=0..1, z=142..143)
    # Only the two lugs overlap at t = 132 mm (vol = 1.0 mm^3)!
    f_body = be.make_box(10.0, 10.0, 100.0, (11.0, 0.0, 100.0))
    f_lug = be.make_box(1.0, 1.0, 1.0, (10.0, 0.0, 142.0))
    fixed = be.fuse([f_body, f_lug])
    f_bb = be.shape_bbox(fixed)

    plan = plan_assembly_sequence(
        [
            AssemblyOccurrence("fixed", "fixed", f_bb[:3], f_bb[3:], role="base", shape=fixed),
            AssemblyOccurrence("moving", "moving", m_bb[:3], m_bb[3:], role="moving", shape=moving),
        ],
        backend=be,
        base_occurrence_id="fixed",
        candidate_axes=((0.0, 0.0, 1.0),),
    )
    assert not plan.assemblable

    # P1-01: real Mode A vs Mode B evaluation
    intent_a = build_bem_four_pass_intent(mode=OperatingMode.MODE_A_OPEN)
    intent_b = build_bem_four_pass_intent(mode=OperatingMode.MODE_B_FROZEN_TUBESHEET)
    res_b_refuse = evaluate_edit_against_intent(intent_b, ("pitch",), audit_ok=True, has_diff=True)
    res_b_allow = evaluate_edit_against_intent(intent_b, (), audit_ok=True, has_diff=False)
    res_a_allow = evaluate_edit_against_intent(intent_a, ("pitch",), audit_ok=True, has_diff=True)
    assert not res_b_refuse["allowed"] and res_b_refuse["status"] == "REFUSED_FROZEN_TUBESHEET"
    assert res_b_allow["allowed"] and res_b_allow["status"] == "ALLOWED"
    assert res_a_allow["allowed"] and res_a_allow["status"] == "ALLOWED_WITH_EXPLICIT_DIFF"
    # Mode B must fail closed on undeclared tubesheet parameters as well
    for undeclared in ("sheet_hole", "tube_od", "tubes"):
        res_u = evaluate_edit_against_intent(intent_b, (undeclared,), audit_ok=True, has_diff=True)
        assert not res_u["allowed"] and res_u["status"] == "REFUSED_FROZEN_TUBESHEET"
def test_r5_oblique_prism_ccd_and_fail_closed():
    """P0-04: Exact swept-volume CCD catches 45-deg oblique prism at t in (39, 42) and fails closed on errors."""
    import math
    from cx_integration.core import get_live_backend
    from cx_integration.assembly_sequence import AssemblyOccurrence, _tier3_swept_blockers, plan_assembly_sequence

    be = get_live_backend()
    cube = be.make_box(1.0, 1.0, 1.0, (0.0, 0.0, 0.0))
    c_bb = be.shape_bbox(cube)

    # Backend-agnostic 45-deg oblique bar along line x = y + 40.5, spanning y in [-20, 80], Z in [0, 1]
    # (exact geometric match to the reviewer's oblique prism counterexample; zero FreeCAD imports!)
    bar_len = 100.0 * math.sqrt(2.0)
    bar_w = 1.0 / math.sqrt(2.0)
    raw_bar = be.make_box(bar_len, bar_w, 1.0, (0.0, -bar_w / 2.0, 0.0))
    oblique = be.translate(be.rotate(raw_bar, (0.0, 0.0, 1.0), 45.0), (20.5, -20.0, 0.0))
    o_bb = be.shape_bbox(oblique)

    plan_hit = plan_assembly_sequence(
        [
            AssemblyOccurrence("oblique", "oblique", o_bb[:3], o_bb[3:], role="base", shape=oblique),
            AssemblyOccurrence("cube", "cube", c_bb[:3], c_bb[3:], role="moving", shape=cube),
        ],
        backend=be,
        base_occurrence_id="oblique",
        candidate_axes=((1.0, 0.0, 0.0),),
        sweep_dist_mm=150.0,
    )
    assert not plan_hit.assemblable

    # Non-colliding oblique prism shifted in Z to [2, 3]
    oblique_clear = be.translate(oblique, (0.0, 0.0, 2.0))
    oc_bb = be.shape_bbox(oblique_clear)
    plan_clear = plan_assembly_sequence(
        [
            AssemblyOccurrence("oblique", "oblique", oc_bb[:3], oc_bb[3:], role="base", shape=oblique_clear),
            AssemblyOccurrence("cube", "cube", c_bb[:3], c_bb[3:], role="moving", shape=cube),
        ],
        backend=be,
        base_occurrence_id="oblique",
        candidate_axes=((1.0, 0.0, 0.0),),
        sweep_dist_mm=150.0,
    )
    assert plan_clear.assemblable

    # Fail-closed check when swept_face_prisms raises
    class FailingPrismBackend:
        def shape_volume(self, s):
            return be.shape_volume(s)
        def common(self, a, b):
            return be.common(a, b)
        def swept_face_prisms(self, s, delta):
            raise RuntimeError("simulated kernel prism failure")

    blockers = _tier3_swept_blockers(
        AssemblyOccurrence("cube", "cube", c_bb[:3], c_bb[3:], role="moving", shape=cube),
        [AssemblyOccurrence("oblique", "oblique", o_bb[:3], o_bb[3:], role="base", shape=oblique)],
        (1.0, 0.0, 0.0),
        backend=FailingPrismBackend(),
        sweep_dist_mm=150.0,
    )
    assert "oblique" in blockers


def test_r5_bem800_shifted_baffle_12_rejected():
    """P0-05: Shifting baffle #12 by +5 mm in Z must be caught by verify_bem800_step_assembly."""
    import yaml
    from pathlib import Path as _Path
    from cx_integration.core import get_live_backend
    from cx_integration.benchmarks import verify_bem800_step_assembly

    be = get_live_backend()
    cand_data = yaml.safe_load(_Path("experiments/bem_four_pass/candidate.yaml").read_text(encoding="utf-8"))
    # Build minimal lightweight 24-baffle compound (no holes needed to test Z-position & spacing rejection)
    baf_r = float(cand_data["baffle_od"]) / 2.0
    baf_t = float(cand_data["baffle_thickness"])
    spacing = float(cand_data["spacing"])
    length = float(cand_data["length"])
    ts_t = float(cand_data["sheet_thickness"])
    baffles_count = int(cand_data["baffles"])
    clear_span = length - 2.0 * ts_t
    z_start = ts_t + (clear_span - (baffles_count - 1) * spacing) / 2.0 - baf_t / 2.0
    proto = be.make_cylinder(baf_r, baf_t)
    solids = []
    for i in range(baffles_count):
        dz = z_start + i * spacing + (5.0 if i == 12 else 0.0)
        solids.append(be.translate(proto, (0.0, 0.0, dz)))
    baf_24_shifted = be.make_compound(solids)
    ts_proto = be.make_cylinder(float(cand_data["sheet_od"]) / 2.0, ts_t)
    ts_2x = be.make_compound([ts_proto, be.translate(ts_proto, (0.0, 0.0, length - ts_t))])
    tube_proto = be.make_cylinder(float(cand_data["od"]) / 2.0, length)
    audit = verify_bem800_step_assembly(be, cand_data, ts_2x, baf_24_shifted, tube_proto)
    assert not audit["all_passed"]
    assert audit["baffle_max_z_pos_err_mm"] >= 4.9
    assert any("185.000" in e or "175.000" in e for e in audit["errors"])


def test_r6_per_pair_measured_clearance_catches_2503_2547_024():
    """P0-06: Per-pair measured tube OD and bore ID catch interference missed by nominal scalars."""
    import numpy as np
    import pytest
    from cx_integration.assembly_solver import check_tube_bore_batch_vectorized

    # Exact reviewer counterexample: nominal (25.50-25.00)/2 - 0.24 = +0.01 (false PASS),
    # measured (25.47-25.03)/2 - 0.24 = -0.02 (true INTERFERENCE).
    res = check_tube_bore_batch_vectorized(
        tube_xy=np.array([[0.0, 0.0]]),
        bore_xy=np.array([[0.24, 0.0]]),
        tube_od=np.array([25.03]),
        bore_diameter=np.array([25.47]),
    )
    assert res["total_pairs"] == 1
    assert res["interfering"] == 1
    assert res["passed"] == 0
    assert res["all_clear"] is False
    assert abs(res["min_clearance_mm"] - (-0.02)) < 1e-6

    # Length mismatch must raise ValueError
    with pytest.raises(ValueError):
        check_tube_bore_batch_vectorized(
            tube_xy=np.array([[0.0, 0.0], [10.0, 0.0]]),
            bore_xy=np.array([[0.0, 0.0], [10.0, 0.0]]),
            tube_od=[25.0],
            bore_diameter=[25.5, 25.5],
        )

    # Non-finite or non-positive per-pair diameters must fail closed
    res_bad = check_tube_bore_batch_vectorized(
        tube_xy=np.array([[0.0, 0.0], [10.0, 0.0], [20.0, 0.0]]),
        bore_xy=np.array([[0.0, 0.0], [10.0, 0.0], [20.0, 0.0]]),
        tube_od=np.array([25.0, float("nan"), -1.0]),
        bore_diameter=np.array([25.5, 25.5, 25.5]),
    )
    assert res_bad["passed"] == 1
    assert res_bad["non_finite"] == 2
    assert res_bad["all_clear"] is False


def test_r6_eccentric_tube_flipped_baffle_and_oversized_bore_rejected():
    """P1-03 & P1-04: Permanent regressions for eccentric tube, flipped baffle cut, and +0.5 mm oversized bore."""
    import yaml
    from pathlib import Path as _Path
    from cx_integration.core import get_live_backend
    from cx_integration.benchmarks import verify_bem800_step_assembly

    be = get_live_backend()
    cand_data = yaml.safe_load(_Path("experiments/bem_four_pass/candidate.yaml").read_text(encoding="utf-8"))
    baf_r = float(cand_data["baffle_od"]) / 2.0
    baf_t = float(cand_data["baffle_thickness"])
    spacing = float(cand_data["spacing"])
    length = float(cand_data["length"])
    ts_t = float(cand_data["sheet_thickness"])
    baffles_count = int(cand_data["baffles"])
    clear_span = length - 2.0 * ts_t
    z_start = ts_t + (clear_span - (baffles_count - 1) * spacing) / 2.0 - baf_t / 2.0

    # Minimal tubesheet with a +0.5 mm oversized bore (26.0 mm instead of 25.5 mm)
    ts_disc = be.make_cylinder(float(cand_data["sheet_od"]) / 2.0, ts_t)
    oversized_bore = be.make_cylinder((float(cand_data["sheet_hole"]) + 0.5) / 2.0, ts_t + 2.0)
    ts_oversized = be.cut(ts_disc, [be.translate(oversized_bore, (0.0, 0.0, -1.0))])
    ts_2x = be.make_compound([ts_oversized, be.translate(ts_disc, (0.0, 0.0, length - ts_t))])

    # Baffle #0 with flipped cut orientation (cut at +Y instead of expected -Y)
    cut_h = 2.0 * baf_r * float(cand_data["cut_fraction"])
    cut_box_pos_y = be.make_box(2.0 * baf_r + 20.0, cut_h + 10.0, baf_t + 4.0, (-(baf_r + 10.0), baf_r - cut_h, -2.0))
    cut_box_neg_y = be.make_box(2.0 * baf_r + 20.0, cut_h + 10.0, baf_t + 4.0, (-(baf_r + 10.0), -baf_r - 10.0, -2.0))
    baf_disc = be.make_cylinder(baf_r, baf_t)
    baf_pos_cut = be.cut(baf_disc, [cut_box_pos_y])
    baf_neg_cut = be.cut(baf_disc, [cut_box_neg_y])
    baf_solids = []
    for i in range(baffles_count):
        dz = z_start + i * spacing
        # Flip baffle #0 orientation deliberately
        proto = baf_pos_cut if i == 0 else (baf_neg_cut if i % 2 == 0 else baf_pos_cut)
        baf_solids.append(be.translate(proto, (0.0, 0.0, dz)))
    baf_24_flipped = be.make_compound(baf_solids)

    # Hollow tube with 0.5 mm eccentric inner bore (min_wall drops from 2.5 mm to 2.0 mm)
    outer_cyl = be.make_cylinder(float(cand_data["od"]) / 2.0, length)
    inner_r = (float(cand_data["od"]) - 2.0 * float(cand_data["wall"])) / 2.0
    eccentric_inner = be.translate(be.make_cylinder(inner_r, length + 4.0), (0.5, 0.0, -2.0))
    eccentric_tube = be.cut(outer_cyl, [eccentric_inner])

    audit = verify_bem800_step_assembly(be, cand_data, ts_2x, baf_24_flipped, eccentric_tube)
    assert not audit["all_passed"]
    # 1) Eccentric tube caught (coaxiality ~0.5 mm, min wall ~2.0 mm)
    assert audit["tube_max_coaxiality_err_mm"] >= 0.49
    assert audit["tube_min_wall_thickness_mm"] <= 2.01
    assert any("coaxiality" in e.lower() for e in audit["errors"])
    assert any("wall thickness" in e.lower() for e in audit["errors"])
    # 2) Flipped baffle cut orientation caught
    assert any("orientation" in e.lower() or "cut" in e.lower() for e in audit["errors"])
    # 3) Oversized +0.5 mm bore fails nominal bore diameter/count check
    assert any("tubesheet[0]" in e.lower() and ("bore" in e.lower() or "diameter" in e.lower()) for e in audit["errors"])

    # Axes intersect at midspan, but diverge by 0.5 mm at each end.
    slope = 1.0 / length
    tilted = be.make_cylinder(inner_r, length + 4, (-0.5 - 2*slope, 0, -2), (slope, 0, 1))
    audit = verify_bem800_step_assembly(be, cand_data, ts_2x, baf_24_flipped, be.cut(outer_cyl, [tilted]))
    assert 0.499 <= audit["tube_max_coaxiality_err_mm"] <= 0.501
    assert 1.999 <= audit["tube_min_wall_thickness_mm"] <= 2.001
    assert any("coaxiality" in e for e in audit["errors"])


def test_r6_conservative_curved_ccd_and_partial_prism_fail_closed():
    """P0-07: Conservative curved-surface slab sweep catches grazing cylinder overlap and fails closed on partial drops."""
    import pytest
    from cx_integration.core import get_live_backend
    from cx_integration.assembly_sequence import AssemblyOccurrence, _tier3_swept_blockers, plan_assembly_sequence

    be = get_live_backend()
    # Two R=5.0 mm cylinders: lateral offset 9.96 mm -> 0.04 mm true overlap (< old 0.25 mm chordal error)
    pin_a = be.make_cylinder(5.0, 20.0)
    pin_b_hit = be.translate(be.make_cylinder(5.0, 20.0), (30.0, 9.96, 0.0))
    a_bb = be.shape_bbox(pin_a)
    bh_bb = be.shape_bbox(pin_b_hit)

    plan_hit = plan_assembly_sequence(
        [
            AssemblyOccurrence("pin_b", "pin_b", bh_bb[:3], bh_bb[3:], role="base", shape=pin_b_hit),
            AssemblyOccurrence("pin_a", "pin_a", a_bb[:3], a_bb[3:], role="moving", shape=pin_a),
        ],
        backend=be,
        base_occurrence_id="pin_b",
        candidate_axes=((1.0, 0.0, 0.0),),
        sweep_dist_mm=50.0,
    )
    assert not plan_hit.assemblable

    # Clear curved cylinder: lateral offset 10.50 mm (0.50 mm gap > 2 * 0.15 mm conservative envelope)
    pin_b_clear = be.translate(be.make_cylinder(5.0, 20.0), (30.0, 10.50, 0.0))
    bc_bb = be.shape_bbox(pin_b_clear)
    plan_clear = plan_assembly_sequence(
        [
            AssemblyOccurrence("pin_b", "pin_b", bc_bb[:3], bc_bb[3:], role="base", shape=pin_b_clear),
            AssemblyOccurrence("pin_a", "pin_a", a_bb[:3], a_bb[3:], role="moving", shape=pin_a),
        ],
        backend=be,
        base_occurrence_id="pin_b",
        candidate_axes=((1.0, 0.0, 0.0),),
        sweep_dist_mm=50.0,
    )
    assert plan_clear.assemblable

    # Partial prism failure: empty tessellation on curved face MUST raise RuntimeError on BOTH FreeCAD and build123d
    class _EmptyCurvedFace:
        Area = 10.0
        area = 10.0
        Surface = object()  # non-planar for FreeCADOCCTBackend
        geom_type = "GeomType.CYLINDER"  # non-planar for Build123dOCPBackend

        def tessellate(self, deflection):
            return ([], [])

    class _FakeCurvedShape:
        Faces = [_EmptyCurvedFace()]

        def faces(self):
            return self.Faces

    with pytest.raises(RuntimeError, match="empty tessellation"):
        be.swept_face_prisms(_FakeCurvedShape(), (10.0, 0.0, 0.0))

    # And _tier3_swept_blockers must fail closed when swept_face_prisms raises on an AABB-overlapping obstacle
    class _PartialFailBackend:
        def shape_volume(self, s):
            return be.shape_volume(s)

        def common(self, a, b):
            return be.common(a, b)

        def swept_face_prisms(self, s, delta):
            raise RuntimeError("Conservative swept prism failed on curved face")

    blockers = _tier3_swept_blockers(
        AssemblyOccurrence("pin_a", "pin_a", a_bb[:3], a_bb[3:], role="moving", shape=pin_a),
        [AssemblyOccurrence("pin_b", "pin_b", bh_bb[:3], bh_bb[3:], role="base", shape=pin_b_hit)],
        (1.0, 0.0, 0.0),
        backend=_PartialFailBackend(),
        sweep_dist_mm=50.0,
    )
    assert "pin_b" in blockers


def test_sweep_slab_expands_long_edge_of_skinny_triangle():
    from cx_integration.core import _triangle_slab_swept_polygons

    caps = _triangle_slab_swept_polygons((0, 0, 0), (100, 0, 0), (50, 1, 0), (0, 0, 1))
    assert caps and len(caps) == 2
    for cap in caps:
        edge = [x for x, y, z in cap if abs(y + 0.15) < 1e-8]
        assert min(edge) <= 0 and max(edge) >= 100
