"""Benchmarks A / B / C and 5 End-to-End Workflows for CX-INTEGRATION-V1.

Runs live 3D B-Rep / STEP / STL / DXF verification on the installed
FreeCAD 0.20.2 / OpenCASCADE kernel while preserving legacy 220-tube 2-pass
kerosene_cooler specs untouched.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from cx_integration.agent_coordination import (
    CoordinationCoordinator,
    OwnershipMap,
    bem_four_pass_coupling_gate,
    run_parallel_workers,
)
from cx_integration.agent_repair import ValidationOutcome, run_bounded_repair
from cx_integration.assembly_sequence import (
    AssemblyOccurrence,
    evaluate_geometric_dfm,
    plan_assembly_sequence,
)
from cx_integration.assembly_solver import (
    Mate,
    Port,
    TubeBorePair,
    check_disjoint_axial_layers,
    check_tube_bore_batch_vectorized,
    check_tube_bore_pair,
    solve_translation_mates,
)
from cx_integration.cad_ir import (
    BuildCache,
    bind_plan,
    build_circular_plate_graph,
    execute_plan,
    verify_incremental_equivalence,
)
from cx_integration.core import (
    FreeCADOCCTBackend,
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
    CounterboreHoleSpec,
    CylindricalTubeSpec,
    PillowBlockSpec,
    SegmentalBaffleSpec,
    SteppedShaftSpec,
    TubesheetHoleFieldSpec,
    build_bolted_flange,
    build_counterbore_plate,
    build_cylindrical_tube,
    build_pillow_block,
    build_segmental_baffle,
    build_stepped_shaft,
    build_tubesheet,
)
from cx_integration.geometry_selector import (
    AnalyticFaceSelector,
    ShoulderBetweenSelector,
    extract_brep_snapshot,
    resolve_selector,
)
from cx_integration.parametric_stress_test import (
    oat_sweep,
    pairwise_ipo_sweep,
    run_case01_cut_fraction_sweep,
    run_mutation_suite,
)
from cx_integration.reverse_engineering import (
    recognize_step_part,
    recognize_stl_spacer,
)
from cx_integration.visual_review import (
    check_projection_standard,
    compare_step_multiview,
    extract_dxf_evidence,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_bem_candidate() -> dict[str, Any]:
    cand_path = REPO_ROOT / "experiments" / "bem_four_pass" / "candidate.yaml"
    return yaml.safe_load(cand_path.read_text(encoding="utf-8"))


def run_benchmark_a_parts(
    backend: FreeCADOCCTBackend | None = None,
    artifact_dir: Path | None = None,
) -> dict[str, Any]:
    """Benchmark A: 6 mechanical parts including a new process-equipment family."""
    be = backend or get_live_backend()
    out_dir = Path(artifact_dir) if artifact_dir else Path(tempfile.mkdtemp(prefix="cx_bench_a_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    results: dict[str, Any] = {}

    # 1. EN 1092-1 Type 01 DN50 PN16 Bolted Flange (bc-07)
    flange_spec = BoltedFlangeSpec(
        od=165.0,
        bore_d=61.5,
        thickness=19.0,
        bcd=125.0,
        bolt_count=4,
        bolt_d=18.0,
    )
    flange_shape, flange_metrics = build_bolted_flange(be, flange_spec)
    flange_step = out_dir / "bench_a_bc07_flange.step"
    be.export_step(flange_shape, flange_step)
    results["bc07_dn50_pn16_flange"] = {
        "family": "flange",
        "volume_mm3": round(flange_metrics.volume_mm3, 4),
        "faces": flange_metrics.face_count,
        "valid": flange_metrics.is_valid,
        "step_file": str(flange_step),
    }

    # 2. Stepped Shaft
    shaft_spec = SteppedShaftSpec(segments=((20.0, 60.0), (25.0, 80.0), (17.5, 50.0)))
    shaft_shape, shaft_metrics = build_stepped_shaft(be, shaft_spec)
    shaft_step = out_dir / "bench_a_stepped_shaft.step"
    be.export_step(shaft_shape, shaft_step)
    results["stepped_shaft"] = {
        "family": "shaft",
        "volume_mm3": round(shaft_metrics.volume_mm3, 4),
        "faces": shaft_metrics.face_count,
        "valid": shaft_metrics.is_valid,
        "step_file": str(shaft_step),
    }

    # 3. Pillow Block Housing
    pb_spec = PillowBlockSpec(
        base_l=140.0,
        base_w=44.0,
        base_h=18.0,
        bore_r=17.5,
        housing_r=34.0,
        center_h=48.0,
        mount_hole_r=7.0,
        mount_pitch=106.0,
    )
    pb_shape, pb_metrics = build_pillow_block(be, pb_spec)
    pb_step = out_dir / "bench_a_pillow_block.step"
    be.export_step(pb_shape, pb_step)
    results["pillow_block_housing"] = {
        "family": "bearing_housing",
        "volume_mm3": round(pb_metrics.volume_mm3, 4),
        "faces": pb_metrics.face_count,
        "valid": pb_metrics.is_valid,
        "step_file": str(pb_step),
    }

    # 4. Counterbore Plate (CASE 03 canonical part)
    cb_shape, cb_metrics, _cb_spec = build_counterbore_plate(
        be, plate_r=20.0, plate_t=12.0, through_r=5.0, cb_r=8.0, cb_depth=3.0, entry_side="front"
    )
    cb_step = out_dir / "bench_a_counterbore_plate.step"
    be.export_step(cb_shape, cb_step)
    results["counterbore_plate"] = {
        "family": "plate_feature",
        "volume_mm3": round(cb_metrics.volume_mm3, 4),
        "faces": cb_metrics.face_count,
        "valid": cb_metrics.is_valid,
        "step_file": str(cb_step),
    }

    # 5. New Process-Equipment Family: Segmental Baffle
    baffle_spec = SegmentalBaffleSpec(
        baffle_r=150.0,
        thickness=8.0,
        cut_fraction=0.25,
        hole_r=12.7,
        hole_centers=((-40.0, -20.0), (0.0, -20.0), (40.0, -20.0), (-20.0, -55.0), (20.0, -55.0)),
    )
    baffle_shape, baffle_metrics = build_segmental_baffle(be, baffle_spec)
    baffle_step = out_dir / "bench_a_segmental_baffle.step"
    be.export_step(baffle_shape, baffle_step)
    results["process_equipment_segmental_baffle"] = {
        "family": "process_equipment_heat_exchanger",
        "volume_mm3": round(baffle_metrics.volume_mm3, 4),
        "faces": baffle_metrics.face_count,
        "valid": baffle_metrics.is_valid,
        "step_file": str(baffle_step),
    }

    # 6. New Process-Equipment Family: Heat-Exchanger Tubesheet
    ts_spec = TubesheetHoleFieldSpec(
        sheet_r=160.0,
        thickness=28.0,
        hole_r=12.52,
        centers=((-40.0, -20.0), (0.0, -20.0), (40.0, -20.0), (-20.0, -55.0), (20.0, -55.0)),
        min_edge_web=10.0,
    )
    ts_shape, ts_metrics = build_tubesheet(be, ts_spec)
    ts_step = out_dir / "bench_a_tubesheet.step"
    be.export_step(ts_shape, ts_step)
    results["process_equipment_tubesheet"] = {
        "family": "process_equipment_heat_exchanger",
        "volume_mm3": round(ts_metrics.volume_mm3, 4),
        "faces": ts_metrics.face_count,
        "valid": ts_metrics.is_valid,
        "step_file": str(ts_step),
    }

    all_valid = all(v["valid"] and v["volume_mm3"] > 0 for v in results.values())
    return {
        "status": "PASS" if all_valid and len(results) >= 5 else "FAIL",
        "part_count": len(results),
        "new_process_equipment_family": True,
        "parts": results,
    }


def run_benchmark_b_assemblies(
    backend: FreeCADOCCTBackend | None = None,
) -> dict[str, Any]:
    """Benchmark B: 4 assemblies with SVD mate solver, clearance & disassembly sequence."""
    be = backend or get_live_backend()
    assemblies: dict[str, Any] = {}

    # 1. DN50 PN16 Flange Closure
    res1 = solve_translation_mates(
        parts=["flange_a", "gasket", "flange_b"],
        ports=[
            Port("flange_a", "face_pos", "plane", (0.0, 0.0, 19.0), (0.0, 0.0, 1.0)),
            Port("gasket", "face_neg", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
            Port("gasket", "face_pos", "plane", (0.0, 0.0, 3.0), (0.0, 0.0, 1.0)),
            Port("flange_b", "face_neg", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
        ],
        mates=[
            Mate("m0", "ground", "flange_a", "face_pos"),
            Mate("m1", "bolt_pattern_align", "flange_a", "face_pos", "gasket", "face_neg"),
            Mate("m2", "bolt_pattern_align", "gasket", "face_pos", "flange_b", "face_neg"),
        ],
    )
    layers1 = check_disjoint_axial_layers([("flange_a", 0.0, 19.0), ("gasket", 19.0, 22.0), ("flange_b", 22.0, 41.0)])
    seq1 = plan_assembly_sequence(
        [
            AssemblyOccurrence("flange_a", "flange", (-82.5, -82.5, 0.0), (82.5, 82.5, 19.0)),
            AssemblyOccurrence("gasket", "gasket", (-53.5, -53.5, 19.0), (53.5, 53.5, 22.0)),
            AssemblyOccurrence("flange_b", "flange", (-82.5, -82.5, 22.0), (82.5, 82.5, 41.0)),
        ],
        base_occurrence_id="flange_a",
    )
    assemblies["dn50_pn16_flange_closure"] = {
        "solver_status": res1.status.value,
        "max_residual_mm": res1.max_residual_mm,
        "layers_disjoint": layers1["passed"],
        "disassembly_feasible": seq1.assemblable,
        "assembly_order": [s.occurrence_id for s in seq1.assembly_order],
    }

    # 2. Shaft in Pillow Blocks
    res2 = solve_translation_mates(
        parts=["block_left", "shaft", "block_right"],
        ports=[
            Port("block_left", "bore", "cylinder", (0.0, 0.0, 48.0), (0.0, 1.0, 0.0)),
            Port("shaft", "journal_l", "cylinder", (0.0, 20.0, 0.0), (0.0, 1.0, 0.0)),
            Port("shaft", "journal_r", "cylinder", (0.0, 160.0, 0.0), (0.0, 1.0, 0.0)),
            Port("block_right", "bore", "cylinder", (0.0, 0.0, 48.0), (0.0, 1.0, 0.0)),
        ],
        mates=[
            Mate("m_g", "ground", "block_left", "bore"),
            Mate("m_left_c", "concentric", "block_left", "bore", "shaft", "journal_l", align="same"),
            Mate("m_left_f", "face_mate", "block_left", "bore", "shaft", "journal_l", align="same"),
            Mate("m_right_c", "concentric", "shaft", "journal_r", "block_right", "bore", align="same"),
            Mate("m_right_f", "face_mate", "shaft", "journal_r", "block_right", "bore", align="same"),
        ],
    )
    shaft_clr = check_tube_bore_pair(
        TubeBorePair(
            site_id="shaft_left_journal",
            part_name="pillow_block_left",
            tube_origin=(0.0, 0.0, 48.0),
            tube_axis=(0.0, 1.0, 0.0),
            tube_od=34.96,
            bore_origin_z0=(0.0, 0.0, 48.0),
            bore_origin_z1=(0.0, 44.0, 48.0),
            bore_axis=(0.0, 1.0, 0.0),
            bore_diameter=35.00,
        )
    )
    assemblies["shaft_in_pillow_blocks"] = {
        "solver_status": res2.status.value,
        "max_residual_mm": res2.max_residual_mm,
        "radial_clearance_mm": round(shaft_clr.min_clearance_mm, 5),
        "clearance_status": shaft_clr.status,
    }

    # 3. Compact Kerosene Cooler Sub-Assembly
    res3 = solve_translation_mates(
        parts=["fixed_tubesheet", "baffle_01", "baffle_02", "rear_tubesheet"],
        ports=[
            Port("fixed_tubesheet", "back", "plane", (0.0, 0.0, 32.0), (0.0, 0.0, 1.0)),
            Port("baffle_01", "front", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
            Port("baffle_01", "back", "plane", (0.0, 0.0, 8.0), (0.0, 0.0, 1.0)),
            Port("baffle_02", "front", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
            Port("baffle_02", "back", "plane", (0.0, 0.0, 8.0), (0.0, 0.0, 1.0)),
            Port("rear_tubesheet", "front", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
        ],
        mates=[
            Mate("m_g", "ground", "fixed_tubesheet", "back"),
            Mate("m_b1", "bolt_pattern_align", "fixed_tubesheet", "back", "baffle_01", "front", gap_mm=200.0),
            Mate("m_b2", "bolt_pattern_align", "baffle_01", "back", "baffle_02", "front", gap_mm=200.0),
            Mate("m_rt", "bolt_pattern_align", "baffle_02", "back", "rear_tubesheet", "front", gap_mm=200.0),
        ],
    )
    seq3 = plan_assembly_sequence(
        [
            AssemblyOccurrence("fixed_tubesheet", "tubesheet", (-200.0, -200.0, 0.0), (200.0, 200.0, 32.0)),
            AssemblyOccurrence("baffle_01", "baffle", (-198.0, -198.0, 232.0), (198.0, 198.0, 240.0)),
            AssemblyOccurrence("baffle_02", "baffle", (-198.0, -198.0, 440.0), (198.0, 198.0, 448.0)),
            AssemblyOccurrence("rear_tubesheet", "tubesheet", (-200.0, -200.0, 648.0), (200.0, 200.0, 680.0)),
        ],
        base_occurrence_id="fixed_tubesheet",
    )
    assemblies["kerosene_cooler_subassembly"] = {
        "solver_status": res3.status.value,
        "max_residual_mm": res3.max_residual_mm,
        "disassembly_feasible": seq3.assemblable,
        "assembly_order": [s.occurrence_id for s in seq3.assembly_order],
    }

    # 4. BEM800 4-Pass Baffle-Tube Assembly with Live FreeCAD Tube + Vectorized Check
    tube_shape, tube_m = build_cylindrical_tube(be, CylindricalTubeSpec(outer_r=12.5, wall_t=2.5, length=500.0))
    ts_pos = np.array([[0.0, 0.0], [32.0, 0.0], [64.0, 0.0], [0.0, 32.0]], dtype=float)
    batch = check_tube_bore_batch_vectorized(ts_pos, ts_pos, tube_od=25.0, bore_diameter=25.04)
    dfm = evaluate_geometric_dfm(
        {
            "min_wall_mm": 2.5,
            "tube_ligament_mm": 6.96,
            "edge_web_mm": 10.0,
            "baffle_radial_clearance_mm": 0.02,
        }
    )
    assemblies["bem800_four_pass_bundle"] = {
        "live_tube_valid": tube_m.is_valid,
        "live_tube_volume_mm3": round(tube_m.volume_mm3, 4),
        "batch_min_clearance_mm": round(batch["min_clearance_mm"], 5),
        "batch_interfering": batch["interfering"],
        "dfm_all_pass": all(d["status"] == "PASS" for d in dfm),
    }

    ok = (
        assemblies["dn50_pn16_flange_closure"]["solver_status"] == "WELL_CONSTRAINED"
        and assemblies["dn50_pn16_flange_closure"]["layers_disjoint"]
        and assemblies["shaft_in_pillow_blocks"]["solver_status"] == "WELL_CONSTRAINED"
        and assemblies["shaft_in_pillow_blocks"]["clearance_status"] == "PASS"
        and assemblies["kerosene_cooler_subassembly"]["solver_status"] == "WELL_CONSTRAINED"
        and assemblies["kerosene_cooler_subassembly"]["disassembly_feasible"]
        and assemblies["bem800_four_pass_bundle"]["live_tube_valid"]
        and assemblies["bem800_four_pass_bundle"]["batch_interfering"] == 0
    )
    return {
        "status": "PASS" if ok else "FAIL",
        "assembly_count": len(assemblies),
        "assemblies": assemblies,
    }


def _extract_step_cylindrical_bores_with_diameters(
    backend: Any,
    shape: Any,
    target_radius_mm: float,
    tol_mm: float = 0.05,
) -> tuple[np.ndarray, np.ndarray]:
    """Extract measured (x, y) centers and exact diameters (2*r) of ±Z-aligned cylinders from a STEP B-Rep."""
    centers: list[tuple[float, float]] = []
    diameters: list[float] = []
    for cf in backend.extract_cylindrical_faces(shape):
        ax, ay, az = cf["axis"]
        norm = math.sqrt(ax * ax + ay * ay + az * az)
        if norm < 1e-12:
            continue
        if abs(az / norm) < 0.999:
            continue
        r = float(cf["radius"])
        if abs(r - target_radius_mm) <= tol_mm:
            cx, cy, _ = cf["center"]
            centers.append((float(cx), float(cy)))
            diameters.append(2.0 * r)
    xy = np.asarray(centers, dtype=np.float64).reshape((-1, 2))
    dias = np.asarray(diameters, dtype=np.float64)
    return xy, dias


def _extract_step_cylindrical_bores(
    backend: Any,
    shape: Any,
    target_radius_mm: float,
    tol_mm: float = 0.05,
) -> np.ndarray:
    """Extract measured (x, y) ±Z-aligned cylindrical bore centers directly from a re-imported STEP B-Rep."""
    xy, _ = _extract_step_cylindrical_bores_with_diameters(backend, shape, target_radius_mm, tol_mm=tol_mm)
    return xy


def _extract_step_bores_by_solid_z_with_diameters(
    backend: Any,
    shape: Any,
    target_radius_mm: float,
    tol_mm: float = 0.05,
) -> list[tuple[float, np.ndarray, np.ndarray]]:
    """Extract ±Z-aligned cylindrical bore (x, y) centers and exact diameters (2*r) per solid ordered by Z."""
    solids = list(shape.Solids) if hasattr(shape, "Solids") else list(shape.solids())
    groups: list[tuple[float, np.ndarray, np.ndarray]] = []
    for solid in solids:
        _, _, zmin, _, _, zmax = backend.shape_bbox(solid)
        z_mid = round(0.5 * (float(zmin) + float(zmax)), 4)
        centers, dias = _extract_step_cylindrical_bores_with_diameters(backend, solid, target_radius_mm, tol_mm=tol_mm)
        groups.append((z_mid, centers, dias))
    groups.sort(key=lambda item: item[0])
    return groups


def _extract_step_bores_by_solid_z(
    backend: Any,
    shape: Any,
    target_radius_mm: float,
    tol_mm: float = 0.05,
) -> list[tuple[float, np.ndarray]]:
    """Extract ±Z-aligned cylindrical bore (x, y) centers grouped per solid instance ordered by Z."""
    return [
        (z_mid, centers)
        for z_mid, centers, _dias in _extract_step_bores_by_solid_z_with_diameters(
            backend, shape, target_radius_mm, tol_mm=tol_mm
        )
    ]


def _match_nearest_bore_indices(query_xy: np.ndarray, target_xy: np.ndarray) -> np.ndarray:
    """Return index of nearest target_xy point for each query_xy coordinate."""
    from scipy.spatial import cKDTree

    _, idx = cKDTree(target_xy).query(query_xy)
    return np.asarray(idx, dtype=np.intp)


def _match_nearest_bores(tube_xy: np.ndarray, measured_bores_xy: np.ndarray) -> np.ndarray:
    """Match each real tube coordinate to its nearest measured STEP bore center."""
    return measured_bores_xy[_match_nearest_bore_indices(tube_xy, measured_bores_xy)]


def _verify_legacy_kerosene_cooler(legacy_path: Path) -> tuple[bool, dict[str, Any]]:
    """Programmatically verify legacy 220-tube 2-pass kerosene cooler spec, portfolio artifacts, and live 3D rebuild."""
    import importlib.util
    import json

    import ezdxf
    from scipy.spatial import cKDTree

    from cadquery.scripts.kerosene_cooler import (
        bolt_positions,
        build_components,
        model_version,
        parameters,
        thermal,
        tube_positions,
    )
    from validators.common.dxf_rules import normalize_xy_profiles
    from validators.common.spec_loader import load_spec
    from validators.kerosene_cooler import validate_pdf

    errors: list[str] = []
    checks_passed = 0
    checks_total = 0

    def _check(cond: bool, msg: str) -> None:
        nonlocal checks_passed, checks_total
        checks_total += 1
        if cond:
            checks_passed += 1
        else:
            errors.append(msg)

    if not legacy_path.exists():
        return False, {
            "passed": False,
            "checks_passed": 0,
            "checks_total": 1,
            "errors": [f"Missing legacy spec: {legacy_path}"],
        }

    try:
        spec = load_spec(legacy_path)
        p = parameters(spec)
        t = thermal(spec)
        pos = tube_positions(p)
        bolts = bolt_positions(p)
        mver = model_version(p)
    except Exception as exc:
        return False, {
            "passed": False,
            "checks_passed": checks_passed,
            "checks_total": checks_total + 1,
            "errors": [f"Legacy spec validation failed: {exc}"],
        }

    _check(p["tube_count"] == 220, f"Expected tube_count=220, got {p['tube_count']}")
    _check(p["tube_passes"] == 2, f"Expected tube_passes=2, got {p['tube_passes']}")
    _check(len(pos) == 220, f"Expected 220 tube positions, got {len(pos)}")
    _check(len(bolts) == p["flange_bolt_count"] and len(bolts) == 32, f"Bolt count mismatch: {len(bolts)} != {p['flange_bolt_count']} (expected 32)")
    _check(
        all(
            t.get(k) is not None and math.isfinite(float(t[k]))
            for k in ("water_duty_kw_assumed_cp", "counterflow_lmtd_k", "one_shell_two_pass_F", "exposed_tube_area_m2")
        ),
        "Legacy thermal calculation missing finite diagnostic metrics",
    )

    portfolio_dir = REPO_ROOT / "portfolio" / "kerosene_cooler"
    pdf_path = portfolio_dir / "kerosene_cooler.pdf"
    dxf_path = portfolio_dir / "kerosene_cooler.dxf"
    meas_path = portfolio_dir / "kerosene_cooler.measurements.json"

    pdf_errors = validate_pdf(pdf_path) if pdf_path.exists() else [f"Missing PDF: {pdf_path}"]
    _check(len(pdf_errors) == 0, f"Legacy PDF errors: {pdf_errors}")

    dxf_hole_count = 0
    dxf_errors: list[str] = []
    if dxf_path.exists():
        doc = ezdxf.readfile(dxf_path)
        if doc.units != ezdxf.units.MM:
            dxf_errors.append("DXF units must be mm")
        audit = doc.audit()
        if audit.has_errors:
            dxf_errors.append(f"DXF audit: {len(audit.errors)} errors")
        normalize_xy_profiles(doc.modelspace(), dxf_errors)
        holes = list(doc.modelspace().query('CIRCLE[layer=="TUBE_HOLES"]'))
        dxf_hole_count = len(holes)
        if dxf_hole_count != p["tube_count"]:
            dxf_errors.append(f"DXF hole count {dxf_hole_count} != {p['tube_count']}")
        expected_hole_d = p["tube_od"] + p["hole_clearance"]
        remaining = list(holes)
        for x, y in pos:
            match = next(
                (h for h in remaining if math.hypot(h.dxf.center.x - x, h.dxf.center.y - y) < 0.02),
                None,
            )
            if match is None:
                dxf_errors.append(f"DXF missing hole at {(x, y)}")
            else:
                if abs(2.0 * match.dxf.radius - expected_hole_d) > 0.02:
                    dxf_errors.append(f"DXF hole diameter mismatch at {(x, y)}")
                remaining.remove(match)
        profiles = list(doc.modelspace().query('CIRCLE[layer=="PROFILE"]'))
        if len(profiles) != 1 or abs(2.0 * profiles[0].dxf.radius - p["flange_od"]) > 0.02:
            dxf_errors.append("DXF tube sheet outline mismatch")
        layouts = [lay for lay in doc.layouts if lay.name != "Model"]
        if len(layouts) != 3:
            dxf_errors.append(f"DXF requires 3 A0 layouts, found {len(layouts)}")
        for lay in layouts:
            if abs(lay.dxf.paper_width - 1189.0) > 0.1 or abs(lay.dxf.paper_height - 841.0) > 0.1:
                dxf_errors.append(f"{lay.name}: paper size not A0")
            if len(lay.query("DIMENSION")) == 0:
                dxf_errors.append(f"{lay.name}: no dimension entities")
    else:
        dxf_errors.append(f"Missing DXF: {dxf_path}")
    _check(len(dxf_errors) == 0, f"Legacy DXF errors: {dxf_errors[:5]}")

    meas_instance_count = 0
    if meas_path.exists():
        mj = json.loads(meas_path.read_text(encoding="utf-8"))
        meas_instance_count = int(mj.get("instance_count", 0))
        if meas_instance_count <= 0:
            errors.append(f"Legacy measurements.json instance_count invalid: {meas_instance_count}")
        _check(mj.get("errors") == [], f"Legacy measurements errors: {mj.get('errors')}")
        _check(mj.get("tube_count") == 220, f"Legacy measurements tube_count={mj.get('tube_count')}")
        _check(mj.get("clashes") == [], f"Legacy measurements clashes: {mj.get('clashes')}")
        _check(
            mj.get("tube_sheet_holes") == {"tube_sheet_front": 220, "tube_sheet_rear": 220},
            f"Legacy measurements tube_sheet_holes={mj.get('tube_sheet_holes')}",
        )
    else:
        _check(False, f"Missing measurements JSON: {meas_path}")

    # P1-02: Live fresh 3D rebuild check (optional native build123d + mandatory OCCT STEP round-trip)
    legacy_native_build123d_rebuild = False
    if importlib.util.find_spec("build123d") is not None:
        try:
            _parts = build_components(spec)
            legacy_native_build123d_rebuild = _parts is not None and len(_parts) > 0
        except Exception as exc:
            errors.append(f"Legacy native build123d rebuild failed: {exc}")

    legacy_live_occt_rebuild_ok = False
    legacy_rebuilt_tube_bores = 0
    legacy_rebuilt_bolt_bores = 0
    try:
        be = get_live_backend()
        ts_r = float(p["flange_od"]) / 2.0
        ts_t = float(p["tube_sheet_thickness"])
        tube_hole_r = (float(p["tube_od"]) + float(p["hole_clearance"])) / 2.0
        bolt_hole_r = float(p["flange_bolt_hole"]) / 2.0
        base = be.make_cylinder(ts_r, ts_t)
        hole_tools = [be.make_cylinder(tube_hole_r, ts_t + 4.0, (float(x), float(y), -2.0)) for x, y in pos]
        bolt_tools = [be.make_cylinder(bolt_hole_r, ts_t + 4.0, (float(x), float(y), -2.0)) for x, y in bolts]
        rebuilt_ts = be.cut(base, hole_tools + bolt_tools)
        with tempfile.TemporaryDirectory(prefix="cx_legacy_kc_") as td:
            ts_step = Path(td) / "legacy_kerosene_cooler_tubesheet.step"
            be.export_step(rebuilt_ts, ts_step)
            ts_re = be.import_step(ts_step)
        valid_re = bool(be.shape_is_valid(ts_re))
        re_tube_xy = _extract_step_cylindrical_bores(be, ts_re, tube_hole_r, tol_mm=0.05)
        re_bolt_xy = _extract_step_cylindrical_bores(be, ts_re, bolt_hole_r, tol_mm=0.05)
        legacy_rebuilt_tube_bores = int(len(re_tube_xy))
        legacy_rebuilt_bolt_bores = int(len(re_bolt_xy))
        tube_pos_ok = False
        if legacy_rebuilt_tube_bores == len(pos):
            d_tube, _ = cKDTree(re_tube_xy).query(np.asarray(pos, dtype=np.float64))
            tube_pos_ok = bool(float(np.max(d_tube)) <= 0.05)
        bolt_pos_ok = False
        if legacy_rebuilt_bolt_bores == len(bolts):
            d_bolt, _ = cKDTree(re_bolt_xy).query(np.asarray(bolts, dtype=np.float64))
            bolt_pos_ok = bool(float(np.max(d_bolt)) <= 0.05)
        legacy_live_occt_rebuild_ok = valid_re and tube_pos_ok and bolt_pos_ok
        _check(valid_re, "Legacy live OCCT rebuilt tubesheet invalid after STEP round-trip")
        _check(
            legacy_rebuilt_tube_bores == len(pos) and tube_pos_ok,
            f"Legacy rebuilt tube bores mismatch: count={legacy_rebuilt_tube_bores} expected={len(pos)} pos_ok={tube_pos_ok}",
        )
        _check(
            legacy_rebuilt_bolt_bores == len(bolts) and bolt_pos_ok,
            f"Legacy rebuilt bolt bores mismatch: count={legacy_rebuilt_bolt_bores} expected={len(bolts)} pos_ok={bolt_pos_ok}",
        )
    except Exception as exc:
        _check(False, f"Legacy live OCCT rebuild failed: {exc}")

    passed = len(errors) == 0
    return passed, {
        "passed": passed,
        "checks_passed": checks_passed,
        "checks_total": checks_total,
        "model_version": mver,
        "tube_count": p["tube_count"],
        "tube_passes": p["tube_passes"],
        "bolt_count": len(bolts),
        "pdf_error_count": len(pdf_errors),
        "dxf_hole_count": dxf_hole_count,
        "dxf_error_count": len(dxf_errors),
        "measurements_instance_count": meas_instance_count,
        "legacy_native_build123d_rebuild": legacy_native_build123d_rebuild,
        "legacy_live_occt_rebuild_ok": legacy_live_occt_rebuild_ok,
        "legacy_rebuilt_tube_bores": legacy_rebuilt_tube_bores,
        "legacy_rebuilt_bolt_bores": legacy_rebuilt_bolt_bores,
        "errors": errors,
    }


def _solid_list(shape: Any) -> list[Any]:
    return list(shape.Solids) if hasattr(shape, "Solids") else list(shape.solids())


def _extract_z_cylinder_diameters(
    backend: Any,
    shape: Any,
    target_diameter_mm: float,
    search_window_mm: float = 1.0,
) -> list[float]:
    """Return measured diameters (2*r) of ±Z-aligned cylindrical faces near target_diameter_mm."""
    diameters: list[float] = []
    for cf in backend.extract_cylindrical_faces(shape):
        ax, ay, az = cf["axis"]
        norm = math.sqrt(ax * ax + ay * ay + az * az)
        if norm < 1e-12 or abs(az / norm) < 0.999:
            continue
        dia = 2.0 * float(cf["radius"])
        if abs(dia - target_diameter_mm) <= search_window_mm:
            diameters.append(dia)
    return diameters


def verify_bem800_step_assembly(
    be: Any,
    cand_data: dict[str, Any],
    ts_2x_re: Any,
    baf_24x_re: Any,
    bundle_re: Any,
    pos_tol_mm: float = 0.05,
    dia_tol_mm: float = 0.04,
) -> dict[str, Any]:
    """Independently audit every solid's measured 3D position, orientation, spacing, and bores from re-imported STEPs."""
    from experiments.bem_four_pass.layout import cut_height

    if isinstance(ts_2x_re, (str, Path)):
        ts_2x_re = be.import_step(ts_2x_re)
    if isinstance(baf_24x_re, (str, Path)):
        baf_24x_re = be.import_step(baf_24x_re)
    if isinstance(bundle_re, (str, Path)):
        bundle_re = be.import_step(bundle_re)

    sheet_bore_d = float(cand_data["sheet_hole"])
    baffle_bore_d = float(cand_data["baffle_hole"])
    tube_od = float(cand_data["od"])
    tube_wall = float(cand_data["wall"])
    tube_id = tube_od - 2.0 * tube_wall
    tube_len = float(cand_data.get("length", cand_data.get("tube_length", 4500.0)))
    ts_thick = float(cand_data["sheet_thickness"])
    baf_r = float(cand_data["baffle_od"]) / 2.0
    baf_t = float(cand_data["baffle_thickness"])
    n_baffles = int(cand_data.get("baffles", 24))
    spacing = float(cand_data.get("spacing", 180.0))
    ch = float(cut_height(cand_data))

    errors: list[str] = []
    max_dia_err = 0.0

    # --- 1. Audit 2 Tubesheets ---
    ts_solids = _solid_list(ts_2x_re)
    ts_records: list[tuple[float, tuple[float, float, float, float, float, float], Any]] = []
    for s in ts_solids:
        bb = be.shape_bbox(s)
        z_mid = 0.5 * (float(bb[2]) + float(bb[5]))
        ts_records.append((z_mid, tuple(float(v) for v in bb), s))
    ts_records.sort(key=lambda item: item[0])

    ts_z_ranges: list[list[float]] = []
    if len(ts_records) != 2:
        errors.append(f"tubesheet solid count={len(ts_records)} != 2")
    expected_ts_ranges = [(0.0, ts_thick), (tube_len - ts_thick, tube_len)]
    for i, (_z_mid, bb, s) in enumerate(ts_records):
        zmin, zmax = bb[2], bb[5]
        ts_z_ranges.append([round(zmin, 3), round(zmax, 3)])
        if i < len(expected_ts_ranges):
            exp_zmin, exp_zmax = expected_ts_ranges[i]
            if abs(zmin - exp_zmin) > pos_tol_mm or abs(zmax - exp_zmax) > pos_tol_mm:
                errors.append(
                    f"tubesheet[{i}] z_range=[{zmin:.3f}, {zmax:.3f}] mm != expected [{exp_zmin:.3f}, {exp_zmax:.3f}] mm"
                )
        dias = _extract_z_cylinder_diameters(be, s, sheet_bore_d)
        if len(dias) != 392:
            errors.append(f"tubesheet[{i}] bore count={len(dias)} != 392")
        for d in dias:
            d_err = abs(d - sheet_bore_d)
            if d_err > max_dia_err:
                max_dia_err = d_err
            if d_err > dia_tol_mm:
                errors.append(f"tubesheet[{i}] bore diameter={d:.4f} mm outside {sheet_bore_d}±{dia_tol_mm} mm")

    # --- 2. Audit 24 Baffles ---
    baf_solids = _solid_list(baf_24x_re)
    baf_records: list[tuple[float, tuple[float, float, float, float, float, float], Any]] = []
    for s in baf_solids:
        bb = be.shape_bbox(s)
        z_mid = 0.5 * (float(bb[2]) + float(bb[5]))
        baf_records.append((z_mid, tuple(float(v) for v in bb), s))
    baf_records.sort(key=lambda item: item[0])

    if len(baf_records) != n_baffles:
        errors.append(f"baffle solid count={len(baf_records)} != {n_baffles}")

    clear_span = tube_len - 2.0 * ts_thick
    baf_start_z = ts_thick + 0.5 * (clear_span - ((n_baffles - 1) * spacing + baf_t))
    z_expected = [baf_start_z + i * spacing + 0.5 * baf_t for i in range(n_baffles)]

    baf_z_mids: list[float] = []
    max_baffle_z_err = 0.0
    baf_orient_ok = True
    for i, (z_mid, bb, s) in enumerate(baf_records):
        baf_z_mids.append(z_mid)
        _xmin, ymin, zmin, _xmax, ymax, zmax = bb
        if i < len(z_expected):
            z_err = abs(z_mid - z_expected[i])
            if z_err > max_baffle_z_err:
                max_baffle_z_err = z_err
            if z_err > pos_tol_mm:
                errors.append(
                    f"baffle[{i}] z_mid={z_mid:.3f} mm != expected {z_expected[i]:.3f} mm (err={z_err:.3f} mm)"
                )
        thick = zmax - zmin
        if abs(thick - baf_t) > pos_tol_mm:
            errors.append(f"baffle[{i}] thickness={thick:.3f} mm != expected {baf_t:.3f} mm")
        if i % 2 == 0:
            orient_ok = (abs(ymax - ch) <= 0.1) and (abs(ymin - (-baf_r)) <= 0.1)
            if not orient_ok:
                baf_orient_ok = False
                errors.append(
                    f"baffle[{i}] (even, top-cut) y_bbox=[{ymin:.3f}, {ymax:.3f}] mm != expected [{-baf_r:.3f}, {ch:.3f}] mm"
                )
        else:
            orient_ok = (abs(ymin - (-ch)) <= 0.1) and (abs(ymax - baf_r) <= 0.1)
            if not orient_ok:
                baf_orient_ok = False
                errors.append(
                    f"baffle[{i}] (odd, bottom-cut) y_bbox=[{ymin:.3f}, {ymax:.3f}] mm != expected [{-ch:.3f}, {baf_r:.3f}] mm"
                )
        dias = _extract_z_cylinder_diameters(be, s, baffle_bore_d)
        if len(dias) != 322:
            errors.append(f"baffle[{i}] bore count={len(dias)} != 322")
        for d in dias:
            d_err = abs(d - baffle_bore_d)
            if d_err > max_dia_err:
                max_dia_err = d_err
            if d_err > dia_tol_mm:
                errors.append(f"baffle[{i}] bore diameter={d:.4f} mm outside {baffle_bore_d}±{dia_tol_mm} mm")

    spacings = [baf_z_mids[i + 1] - baf_z_mids[i] for i in range(len(baf_z_mids) - 1)]
    for i, sp in enumerate(spacings):
        if abs(sp - spacing) > pos_tol_mm:
            errors.append(
                f"baffle spacing[{i}->{i + 1}]={sp:.3f} mm != expected {spacing:.3f} mm"
            )

    # --- 3. Audit 392 Hollow Tubes ---
    tube_solids = _solid_list(bundle_re)
    if len(tube_solids) != 392:
        errors.append(f"tube bundle solid count={len(tube_solids)} != 392")
    tube_zmins: list[float] = []
    tube_zmaxs: list[float] = []
    max_coax_err = 0.0
    min_wall_thickness: float | None = None
    min_allowed_wall = tube_wall - pos_tol_mm

    for i, s in enumerate(tube_solids):
        bb = be.shape_bbox(s)
        zmin, zmax = float(bb[2]), float(bb[5])
        tube_zmins.append(zmin)
        tube_zmaxs.append(zmax)
        if abs(zmin - 0.0) > pos_tol_mm or abs(zmax - tube_len) > pos_tol_mm:
            errors.append(f"tube[{i}] z_range=[{zmin:.3f}, {zmax:.3f}] mm != expected [0.000, {tube_len:.3f}] mm")

        # P1-03: Per-tube ±Z outer/inner cylinder extraction, coaxiality & minimum wall thickness
        outer_faces: list[dict[str, Any]] = []
        inner_faces: list[dict[str, Any]] = []
        for cf in be.extract_cylindrical_faces(s):
            ax, ay, az = cf["axis"]
            norm = math.sqrt(ax * ax + ay * ay + az * az)
            if norm < 1e-12 or abs(az / norm) < 0.999:
                continue
            dia = 2.0 * float(cf["radius"])
            if abs(dia - tube_od) <= 1.0:
                outer_faces.append(cf)
            if abs(dia - tube_id) <= 1.0:
                inner_faces.append(cf)

        if len(outer_faces) != 1 or len(inner_faces) != 1:
            errors.append(
                f"tube[{i}] coaxiality check requires 1 outer & 1 inner ±Z cylinder "
                f"(found outer={len(outer_faces)}, inner={len(inner_faces)})"
            )
            continue

        # Cylinder origins are arbitrary points along their axes. Compare at
        # common end planes. The norm of the affine offset is convex in z.
        def axis_xy(face, z):
            x, y, z0 = face["center"]
            dx, dy, dz = face["axis"]
            return (x + (z - z0) * dx / dz, y + (z - z0) * dy / dz)

        outer, inner = outer_faces[0], inner_faces[0]
        coax_err = max(math.dist(axis_xy(outer, z), axis_xy(inner, z)) for z in (zmin, zmax))
        if math.dist(axis_xy(outer, zmin), axis_xy(outer, zmax)) > pos_tol_mm:
            errors.append(f"tube[{i}] outer axis drift exceeds {pos_tol_mm:.4f} mm")
        # The inner cylinder cuts an ellipse in a horizontal plane. Bound
        # its reach by the major radius even when the tool was tilted.
        dx, dy, dz = inner["axis"]
        inner_reach = float(inner["radius"]) * math.hypot(dx, dy, dz) / abs(dz)
        min_wall = float(outer["radius"]) - inner_reach - coax_err

        if coax_err > max_coax_err:
            max_coax_err = coax_err
        if min_wall_thickness is None or min_wall < min_wall_thickness:
            min_wall_thickness = min_wall

        if coax_err > pos_tol_mm:
            errors.append(
                f"tube[{i}] coaxiality error={coax_err:.4f} mm exceeds tolerance {pos_tol_mm:.4f} mm"
            )
        if min_wall < min_allowed_wall:
            errors.append(
                f"tube[{i}] min wall thickness={min_wall:.4f} mm below minimum {min_allowed_wall:.4f} mm "
                f"(nominal={tube_wall:.3f} mm, tol={pos_tol_mm:.3f} mm)"
            )

    outer_dias = _extract_z_cylinder_diameters(be, bundle_re, tube_od)
    inner_dias = _extract_z_cylinder_diameters(be, bundle_re, tube_id)
    if len(outer_dias) != 392:
        errors.append(f"tube outer cylinder count={len(outer_dias)} != 392")
    for d in outer_dias:
        d_err = abs(d - tube_od)
        if d_err > max_dia_err:
            max_dia_err = d_err
        if d_err > dia_tol_mm:
            errors.append(f"tube outer diameter={d:.4f} mm outside {tube_od}±{dia_tol_mm} mm")
    if len(inner_dias) != 392:
        errors.append(f"tube inner cylinder count={len(inner_dias)} != 392")
    for d in inner_dias:
        d_err = abs(d - tube_id)
        if d_err > max_dia_err:
            max_dia_err = d_err
        if d_err > dia_tol_mm:
            errors.append(f"tube inner diameter={d:.4f} mm outside {tube_id}±{dia_tol_mm} mm")

    tube_z_range = [round(min(tube_zmins), 3), round(max(tube_zmaxs), 3)] if tube_zmins else None

    return {
        "all_passed": len(errors) == 0,
        "errors": errors,
        "tubesheet_z_ranges_mm": ts_z_ranges,
        "baffle_z_mids_mm": [round(z, 3) for z in baf_z_mids],
        "baffle_spacing_min_mm": round(min(spacings), 3) if spacings else None,
        "baffle_spacing_max_mm": round(max(spacings), 3) if spacings else None,
        "baffle_max_z_pos_err_mm": round(max_baffle_z_err, 4) if baf_records else None,
        "baffle_alternating_orientation_ok": baf_orient_ok,
        "max_bore_diameter_err_mm": round(max_dia_err, 5),
        "tube_max_coaxiality_err_mm": round(max_coax_err, 6),
        "tube_min_wall_thickness_mm": round(min_wall_thickness, 6) if min_wall_thickness is not None else None,
        "tube_z_range_mm": tube_z_range,
    }


def run_benchmark_c_bem800(
    backend: FreeCADOCCTBackend | None = None,
    artifact_dir: Path | None = None,
) -> dict[str, Any]:
    """Benchmark C: REAL full-size BEM800 392 hollow-tube 4-pass STEP assembly round-trip + 8,512 re-imported pairs."""
    from experiments.bem_four_pass.layout import cut_height, sites

    be = backend or get_live_backend()
    out_dir = Path(artifact_dir) if artifact_dir else Path(tempfile.mkdtemp(prefix="cx_bench_c_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    cand_path = REPO_ROOT / "experiments" / "bem_four_pass" / "candidate.yaml"
    legacy_path = REPO_ROOT / "specs" / "assemblies" / "kerosene_cooler.yaml"

    cand_exists = cand_path.exists()
    cand_data = yaml.safe_load(cand_path.read_text(encoding="utf-8")) if cand_exists else {}

    ok_nom, gate_info = bem_four_pass_coupling_gate(cand_data)

    # Read exact candidate.yaml parameters (fixing length/tube_length & wall/baffles/spacing)
    sheet_bore_d = float(cand_data["sheet_hole"])
    baffle_bore_d = float(cand_data["baffle_hole"])
    tube_od = float(cand_data["od"])
    tube_wall = float(cand_data["wall"])
    tube_id = tube_od - 2.0 * tube_wall
    tube_outer_r = tube_od / 2.0
    tube_inner_r = tube_id / 2.0
    tube_len = float(cand_data.get("length", cand_data.get("tube_length", 4500.0)))
    ts_hole_r = sheet_bore_d / 2.0
    ts_thick = float(cand_data["sheet_thickness"])
    ts_r = float(cand_data["sheet_od"]) / 2.0
    baf_r = float(cand_data["baffle_od"]) / 2.0
    baf_t = float(cand_data["baffle_thickness"])
    baf_hole_r = baffle_bore_d / 2.0
    n_baffles = int(cand_data.get("baffles", 24))
    spacing = float(cand_data.get("spacing", 180.0))

    # 1. Exact 392 real tube coordinates and alternating 322-hole baffle sets from layout.py
    t_sites = sites(cand_data)
    tube_pts = np.asarray([(x, y) for _, _, x, y in t_sites], dtype=np.float64)
    ch = float(cut_height(cand_data))
    b_even_pts = np.asarray([(x, y) for x, y in tube_pts if y < ch], dtype=np.float64)
    b_odd_pts = np.asarray([(x, y) for x, y in tube_pts if y > -ch], dtype=np.float64)

    # 2. Build ALL 392 real hollow tubes (OD=25, ID=20, L=4500) -> export STEP -> re-import -> extract 392 axes
    unit_outer = be.make_cylinder(tube_outer_r, tube_len)
    unit_inner = be.make_cylinder(tube_inner_r, tube_len + 2.0, (0.0, 0.0, -1.0))
    unit_hollow_tube = be.cut(unit_outer, [unit_inner])
    bundle_solids = [be.translate(unit_hollow_tube, (float(x), float(y), 0.0)) for x, y in tube_pts]
    bundle_comp = be.make_compound(bundle_solids)
    bundle_step = out_dir / "bem800_tube_bundle_392.step"
    be.export_step(bundle_comp, bundle_step)
    bundle_re = be.import_step(bundle_step)
    bundle_m = be.compute_metrics(bundle_re)
    bundle_z_span = float(bundle_m.bbox_max_mm[2] - bundle_m.bbox_min_mm[2])
    bundle_outer_axes, bundle_outer_dias = _extract_step_cylindrical_bores_with_diameters(be, bundle_re, tube_outer_r)
    bundle_inner_axes = _extract_step_cylindrical_bores(be, bundle_re, tube_inner_r)

    # 3. Build 2 positioned tubesheet instances (z=0 and z=length-sheet_thickness) -> export & re-import
    ts_base = be.make_cylinder(ts_r, ts_thick)
    ts_holes = [be.make_cylinder(ts_hole_r, ts_thick + 4.0, (float(x), float(y), -2.0)) for x, y in tube_pts]
    ts_shape = be.cut(ts_base, ts_holes)
    ts_single_step = out_dir / "bem800_tubesheet_392.step"
    be.export_step(ts_shape, ts_single_step)

    ts_z_positions = [0.0, tube_len - ts_thick]
    ts_2x_comp = be.make_compound([be.translate(ts_shape, (0.0, 0.0, z)) for z in ts_z_positions])
    ts_2x_step = out_dir / "bem800_tubesheets_2x.step"
    be.export_step(ts_2x_comp, ts_2x_step)
    ts_2x_re = be.import_step(ts_2x_step)
    ts_2x_m = be.compute_metrics(ts_2x_re)
    ts_groups = _extract_step_bores_by_solid_z_with_diameters(be, ts_2x_re, ts_hole_r)
    ts_total_bores = sum(len(pts) for _, pts, _ in ts_groups)

    # 4. Build 24 positioned alternating baffle instances (12 even + 12 odd) -> export & re-import
    def _build_baffle(pts_xy: np.ndarray, cut_top: bool, single_fname: str) -> Any:
        base = be.make_cylinder(baf_r, baf_t)
        if cut_top:
            cut_box = be.make_box(2.0 * baf_r + 20.0, baf_r + 20.0, baf_t + 4.0, (-baf_r - 10.0, ch, -2.0))
        else:
            cut_box = be.make_box(2.0 * baf_r + 20.0, baf_r + 20.0, baf_t + 4.0, (-baf_r - 10.0, -ch - baf_r - 20.0, -2.0))
        seg = be.cut(base, [cut_box])
        h_tools = [be.make_cylinder(baf_hole_r, baf_t + 4.0, (float(x), float(y), -2.0)) for x, y in pts_xy]
        sh = be.cut(seg, h_tools)
        be.export_step(sh, out_dir / single_fname)
        return sh

    baf_even = _build_baffle(b_even_pts, True, "bem800_baffle_even_322.step")
    baf_odd = _build_baffle(b_odd_pts, False, "bem800_baffle_odd_322.step")

    clear_span = tube_len - 2.0 * ts_thick
    baf_start_z = ts_thick + 0.5 * (clear_span - ((n_baffles - 1) * spacing + baf_t))
    baf_solids = [
        be.translate(baf_even if (i % 2 == 0) else baf_odd, (0.0, 0.0, baf_start_z + i * spacing))
        for i in range(n_baffles)
    ]
    baf_24x_comp = be.make_compound(baf_solids)
    baf_24x_step = out_dir / "bem800_baffles_24x.step"
    be.export_step(baf_24x_comp, baf_24x_step)
    baf_24x_re = be.import_step(baf_24x_step)
    baf_24x_m = be.compute_metrics(baf_24x_re)
    baf_groups = _extract_step_bores_by_solid_z_with_diameters(be, baf_24x_re, baf_hole_r)
    baf_total_bores = sum(len(pts) for _, pts, _ in baf_groups)
    baf_even_bores = len(baf_groups[0][1]) if len(baf_groups) >= 1 else 0
    baf_odd_bores = len(baf_groups[1][1]) if len(baf_groups) >= 2 else 0

    # 4b. P0-05: Per-solid independent 3D position / orientation / spacing / bore audit
    measured_3d_audit = verify_bem800_step_assembly(be, cand_data, ts_2x_re, baf_24x_re, bundle_re)
    measured_baffle_z_range = [round(float(baf_24x_m.bbox_min_mm[2]), 3), round(float(baf_24x_m.bbox_max_mm[2]), 3)]

    # 5. Run ALL 8,512 tube-bore clearance checks using ONLY re-imported STEP coordinates AND measured diameters
    #    (NO array-copied coordinates and NO scalar nominal diameter substitution)
    ts_tubes_list: list[np.ndarray] = []
    ts_tube_ods_list: list[np.ndarray] = []
    ts_bores_list: list[np.ndarray] = []
    ts_bore_dias_list: list[np.ndarray] = []
    for _z_mid, bore_pts, bore_dias in ts_groups:
        match_idx = _match_nearest_bore_indices(bore_pts, bundle_outer_axes)
        ts_bores_list.append(bore_pts)
        ts_bore_dias_list.append(bore_dias)
        ts_tubes_list.append(bundle_outer_axes[match_idx])
        ts_tube_ods_list.append(bundle_outer_dias[match_idx])

    baf_tubes_list: list[np.ndarray] = []
    baf_tube_ods_list: list[np.ndarray] = []
    baf_bores_list: list[np.ndarray] = []
    baf_bore_dias_list: list[np.ndarray] = []
    for _z_mid, bore_pts, bore_dias in baf_groups:
        match_idx = _match_nearest_bore_indices(bore_pts, bundle_outer_axes)
        baf_bores_list.append(bore_pts)
        baf_bore_dias_list.append(bore_dias)
        baf_tubes_list.append(bundle_outer_axes[match_idx])
        baf_tube_ods_list.append(bundle_outer_dias[match_idx])

    ts_tubes_xy = np.vstack(ts_tubes_list)
    ts_tube_ods = np.concatenate(ts_tube_ods_list)
    ts_bores_xy = np.vstack(ts_bores_list)
    ts_bore_dias = np.concatenate(ts_bore_dias_list)

    baf_tubes_xy = np.vstack(baf_tubes_list)
    baf_tube_ods = np.concatenate(baf_tube_ods_list)
    baf_bores_xy = np.vstack(baf_bores_list)
    baf_bore_dias = np.concatenate(baf_bore_dias_list)

    batch_ts_nom = check_tube_bore_batch_vectorized(
        ts_tubes_xy, ts_bores_xy, tube_od=ts_tube_ods, bore_diameter=ts_bore_dias
    )
    batch_baf_nom = check_tube_bore_batch_vectorized(
        baf_tubes_xy, baf_bores_xy, tube_od=baf_tube_ods, bore_diameter=baf_bore_dias
    )

    total_pairs = batch_ts_nom["total_pairs"] + batch_baf_nom["total_pairs"]
    total_interfering = batch_ts_nom["interfering"] + batch_baf_nom["interfering"]
    min_c_candidates = [c for c in (batch_ts_nom["min_clearance_mm"], batch_baf_nom["min_clearance_mm"]) if c is not None]
    min_clearance_nom = min(min_c_candidates) if min_c_candidates else None

    # Inject 12 real interference perturbations into the tubesheet bores (> nominal radial clearance)
    shifted_ts_bores = ts_bores_xy.copy()
    shifted_ts_bores[:12, 0] += max(0.30, (sheet_bore_d - tube_od) / 2.0 + 0.05)
    batch_ts_inj = check_tube_bore_batch_vectorized(
        ts_tubes_xy, shifted_ts_bores, tube_od=ts_tube_ods, bore_diameter=ts_bore_dias
    )
    total_injected_interfering = batch_ts_inj["interfering"] + batch_baf_nom["interfering"]

    # 6. P1-02: Real programmatic verification of legacy 220-tube 2-pass kerosene cooler
    legacy_preserved, legacy_receipt = _verify_legacy_kerosene_cooler(legacy_path)

    ok = (
        cand_exists
        and legacy_preserved
        and ok_nom
        and gate_info["available_per_quadrant"] >= 98
        and len(tube_pts) == 392
        and bundle_m.is_valid
        and bundle_m.solid_count == 392
        and abs(bundle_z_span - tube_len) <= 0.1
        and len(bundle_outer_axes) == 392
        and len(bundle_inner_axes) == 392
        and ts_2x_m.is_valid
        and ts_2x_m.solid_count == 2
        and ts_total_bores == 784
        and baf_24x_m.is_valid
        and baf_24x_m.solid_count == n_baffles
        and baf_total_bores == 7728
        and total_pairs == 8512
        and total_interfering == 0
        and batch_ts_nom["all_clear"]
        and batch_baf_nom["all_clear"]
        and total_injected_interfering == 12
        and measured_3d_audit["all_passed"]
    )
    return {
        "status": "PASS" if ok else "FAIL",
        "data_source": "FULL_BEM800_ASSEMBLY_REIMPORTED_STEP_BREP",
        "unique_step_parts_built": "3 single-part + 3 positioned assembly STEPs",
        "assembly_instances_evaluated": f"{ts_2x_m.solid_count + baf_24x_m.solid_count} ({ts_2x_m.solid_count} tubesheets + {baf_24x_m.solid_count} baffles) + {bundle_m.solid_count} hollow tubes",
        "tube_od_mm": tube_od,
        "tube_id_mm": tube_id,
        "tube_wall_mm": tube_wall,
        "tube_length_mm": tube_len,
        "sheet_hole_mm": sheet_bore_d,
        "baffle_hole_mm": baffle_bore_d,
        "baffle_count": n_baffles,
        "baffle_spacing_mm": spacing,
        "baffle_z_range_mm": measured_baffle_z_range,
        "tubesheet_z_ranges_mm": measured_3d_audit["tubesheet_z_ranges_mm"],
        "tube_z_range_mm": measured_3d_audit["tube_z_range_mm"],
        "measured_3d_audit": measured_3d_audit,
        "tube_bundle_step_file": str(bundle_step),
        "tube_bundle_solid_count": bundle_m.solid_count,
        "tube_bundle_z_span_mm": round(bundle_z_span, 3),
        "tube_bundle_outer_cylinders": len(bundle_outer_axes),
        "tube_bundle_inner_cylinders": len(bundle_inner_axes),
        "tubesheets_2x_step_file": str(ts_2x_step),
        "tubesheets_2x_solid_count": ts_2x_m.solid_count,
        "tubesheets_2x_bore_count": ts_total_bores,
        "baffles_24x_step_file": str(baf_24x_step),
        "baffles_24x_solid_count": baf_24x_m.solid_count,
        "baffles_24x_bore_count": baf_total_bores,
        "bem800_candidate_present": cand_exists,
        "bem800_coupling_ok": ok_nom,
        "bem800_total_tubes": len(tube_pts),
        "bem800_available_per_quadrant": gate_info["available_per_quadrant"],
        "step_reimported_tubesheet_bores": len(ts_groups[0][1]) if ts_groups else 0,
        "step_reimported_baffle_even_bores": baf_even_bores,
        "step_reimported_baffle_odd_bores": baf_odd_bores,
        "real_8512_total_pairs": total_pairs,
        "real_8512_tubesheet_pairs": batch_ts_nom["total_pairs"],
        "real_8512_baffle_pairs": batch_baf_nom["total_pairs"],
        "real_8512_nominal_min_clearance_mm": round(min_clearance_nom, 5) if min_clearance_nom is not None else None,
        "real_8512_injected_interferences": total_injected_interfering,
        "live_occt_tubesheet_valid": ts_2x_m.is_valid,
        "live_occt_tubesheet_volume_mm3": round(ts_2x_m.volume_mm3 / max(ts_2x_m.solid_count, 1), 4),
        "legacy_220_two_pass_preserved": legacy_preserved,
        "legacy_validation_receipt": legacy_receipt,
    }



def run_case01_to_05(
    backend: FreeCADOCCTBackend | None = None,
    artifact_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute all 5 mandatory public regression cases (CASE 01..05)."""
    be = backend or get_live_backend()
    out_dir = Path(artifact_dir) if artifact_dir else Path(tempfile.mkdtemp(prefix="cx_cases_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    # --- CASE 01: 1,001-point cut_fraction sweep + Mode A vs Mode B frozen tubesheet ---
    c01 = run_case01_cut_fraction_sweep(start_tick=2000, end_tick=3000, baseline_cf=0.25)
    mode_b_intent = build_bem_four_pass_intent(mode=OperatingMode.MODE_B_FROZEN_TUBESHEET)
    tr = c01["transition_025_to_028"]
    c01_ok = (
        c01["total_runs"] == 1001
        and c01["preserved"] == 327
        and c01["shifted"] == 608
        and c01["infeasible"] == 66
        and c01["sum_check"] is True
        and tr["tubes_shifted_total"] == 40
        and tr["baffle_holes_before"] == 322
        and tr["baffle_holes_after"] == 302
        and tr["mode_b_status"] == "REFUSED_FROZEN_TUBESHEET"
        and mode_b_intent.mode == OperatingMode.MODE_B_FROZEN_TUBESHEET
        and "pitch" in mode_b_intent.frozen_params_for_mode()
    )

    # --- CASE 02: Combined radial interference (opposite vs same direction + tilt + reverse polarity) ---
    p_opp = check_tube_bore_pair(
        TubeBorePair(
            site_id="case02_opposite",
            part_name="baffle_01",
            tube_origin=(-0.015, 0.0, 0.0),
            tube_axis=(0.0, 0.0, 1.0),
            tube_od=25.0,
            bore_origin_z0=(0.015, 0.0, 0.0),
            bore_origin_z1=(0.015, 0.0, 36.0),
            bore_axis=(0.0, 0.0, 1.0),
            bore_diameter=25.04,
        )
    )
    p_same = check_tube_bore_pair(
        TubeBorePair(
            site_id="case02_same_dir",
            part_name="baffle_01",
            tube_origin=(0.015, 0.0, 0.0),
            tube_axis=(0.0, 0.0, 1.0),
            tube_od=25.0,
            bore_origin_z0=(0.015, 0.0, 0.0),
            bore_origin_z1=(0.015, 0.0, 36.0),
            bore_axis=(0.0, 0.0, 1.0),
            bore_diameter=25.04,
        )
    )
    p_rev = check_tube_bore_pair(
        TubeBorePair(
            site_id="case02_reverse_axis",
            part_name="baffle_01",
            tube_origin=(0.0, 0.0, 0.0),
            tube_axis=(0.0, 0.0, 1.0),
            tube_od=25.0,
            bore_origin_z0=(0.0, 0.0, 0.0),
            bore_origin_z1=(0.0, 0.0, 36.0),
            bore_axis=(0.0, 0.0, -1.0),
            bore_diameter=25.04,
        ),
        require_same_polarity=True,
    )
    p_tilt = check_tube_bore_pair(
        TubeBorePair(
            site_id="case02_tilt",
            part_name="baffle_01",
            tube_origin=(0.0, 0.0, 0.0),
            tube_axis=(0.0, 0.0, 1.0),
            tube_od=25.0,
            bore_origin_z0=(0.0, 0.0, 0.0),
            bore_origin_z1=(5.0, 0.0, 36.0),
            bore_axis=(5.0, 0.0, 36.0),
            bore_diameter=25.04,
        ),
        max_tilt_deg=5.0,
    )
    c02_ok = (
        abs(p_opp.min_clearance_mm - (-0.01)) < 1e-6
        and p_opp.status == "INTERFERENCE"
        and abs(p_same.min_clearance_mm - 0.02) < 1e-6
        and p_same.status == "PASS"
        and p_rev.status == "REVERSED_AXIS"
        and p_tilt.status == "TILT_EXCEEDED"
    )

    # --- CASE 03: Front vs Back Counterbore Plate (R=20, t=12, r_thru=5, r_cb=8, depth=3) ---
    cb_front_shape, cb_front_m, _ = build_counterbore_plate(
        be, plate_r=20.0, plate_t=12.0, through_r=5.0, cb_r=8.0, cb_depth=3.0, entry_side="front"
    )
    cb_back_shape, cb_back_m, _ = build_counterbore_plate(
        be, plate_r=20.0, plate_t=12.0, through_r=5.0, cb_r=8.0, cb_depth=3.0, entry_side="back"
    )
    step_front = out_dir / "case03_cb_front.step"
    step_back = out_dir / "case03_cb_back.step"
    be.export_step(cb_front_shape, step_front)
    be.export_step(cb_back_shape, step_back)

    diff_res = compare_step_multiview(be, step_front, step_back)
    expected_symdiff = 2.0 * math.pi * (8.0**2 - 5.0**2) * 3.0  # ≈ 735.13268 mm³

    snap_front = extract_brep_snapshot(cb_front_shape)
    snap_back = extract_brep_snapshot(cb_back_shape)
    shoulder_sel = ShoulderBetweenSelector(
        outer_bore=AnalyticFaceSelector(surface_type="CYLINDER", radius=8.0, radius_tol=0.05),
        inner_bore=AnalyticFaceSelector(surface_type="CYLINDER", radius=5.0, radius_tol=0.05),
    )
    sel_front = resolve_selector(snap_front, shoulder_sel)
    sel_back = resolve_selector(snap_back, shoulder_sel)
    z_front = {f.face_id: f for f in snap_front.faces}[sel_front.matches[0]].centroid[2] if sel_front.matches else None
    z_back = {f.face_id: f for f in snap_back.faces}[sel_back.matches[0]].centroid[2] if sel_back.matches else None

    symdiff_vol = float(diff_res["boolean_3d"]["symdiff_mm3"])
    caught_3d = symdiff_vol > 100.0 and abs(cb_front_m.volume_mm3 - cb_back_m.volume_mm3) < 1e-2

    c03_ok = (
        abs(cb_front_m.volume_mm3 - cb_back_m.volume_mm3) < 1e-3
        and abs(symdiff_vol - expected_symdiff) < 1.0
        and caught_3d
        and z_front is not None
        and z_back is not None
        and abs(z_front - 9.0) < 0.05
        and abs(z_back - 3.0) < 0.05
    )

    # --- CASE 04: Multi-Agent Write-Skew Coupling Conflict (pitch 32->32.3 vs edge_web 10->14) ---
    base_params = _load_bem_candidate()
    coord = CoordinationCoordinator(initial_params=base_params, state_dir=out_dir / "case04_coord")
    ownership = OwnershipMap(
        assignments={"agent_a": frozenset({"pitch"}), "agent_b": frozenset({"edge_web"})},
        read_only_shared=frozenset({"tubes", "od", "tube_envelope"}),
    )
    plan = coord.create_plan(plan_id="case04_plan", ownership=ownership, expected_workers=["agent_a", "agent_b"])
    snap = coord.head
    proposals = run_parallel_workers(
        plan=plan,
        snapshot=snap,
        worker_fns={
            "agent_a": lambda s: {"pitch": 32.3},
            "agent_b": lambda s: {"edge_web": 14.0},
        },
    )
    ok_a, info_a = bem_four_pass_coupling_gate({**base_params, "pitch": 32.3})
    ok_b, info_b = bem_four_pass_coupling_gate({**base_params, "edge_web": 14.0})
    ok_ab, info_ab = bem_four_pass_coupling_gate({**base_params, "pitch": 32.3, "edge_web": 14.0})
    decision = coord.merge_proposals(
        plan=plan,
        proposals=proposals,
        coupling_gate=bem_four_pass_coupling_gate,
    )
    c04_ok = (
        ok_a
        and info_a["available_per_quadrant"] >= 98
        and ok_b
        and info_b["available_per_quadrant"] >= 98
        and not ok_ab
        and info_ab["available_per_quadrant"] == 94
        and decision.state != "COMMITTED"
        and coord.head.params["pitch"] == 32
        and coord.head.params["edge_web"] == 10
    )

    # --- CASE 05: Cache & Topology Invalidation on Circular Plate Edits ---
    graph = build_circular_plate_graph()
    cache = BuildCache()
    execute_plan(graph, bind_plan(graph), backend=be, cache=cache)

    c05_edits = [
        ("center_hole_edit", {"center_hole_d": 24.0}),
        ("bolt_count_edit", {"bolt_count": 6}),
        ("phase_edit", {"bolt_phase_deg": 30.0}),
        ("chamfer_edit", {"chamfer_dist": 2.0}),
        ("thickness_edit", {"thickness": 24.0}),
    ]
    c05_results: dict[str, Any] = {}
    c05_ok = True
    for label, override in c05_edits:
        plan_ed = bind_plan(graph, overrides=override)
        inc_res = execute_plan(graph, plan_ed, backend=be, cache=cache)
        full_res = execute_plan(graph, plan_ed, backend=be, cache=None)
        eq = verify_incremental_equivalence(inc_res, full_res)
        c05_results[label] = {
            "equivalent": eq["equivalent"],
            "vol_rel_err": round(eq["leaves"]["P6_chamfer_top"]["vol_rel_err"], 8),
            "cache_hits": len(inc_res.cache_hits),
            "cache_misses": len(inc_res.rebuilt_nodes),
        }
        if not eq["equivalent"]:
            c05_ok = False

    return {
        "CASE_01": {
            "status": "PASS" if c01_ok else "FAIL",
            "total_runs": c01["total_runs"],
            "preserved": c01["preserved"],
            "shifted": c01["shifted"],
            "infeasible": c01["infeasible"],
            "transition_025_to_028": tr,
            "mode_b_frozen_params": sorted(mode_b_intent.frozen_params_for_mode()),
        },
        "CASE_02": {
            "status": "PASS" if c02_ok else "FAIL",
            "opposite_min_clearance_mm": round(p_opp.min_clearance_mm, 5),
            "opposite_status": p_opp.status,
            "same_dir_min_clearance_mm": round(p_same.min_clearance_mm, 5),
            "same_dir_status": p_same.status,
            "reverse_axis_status": p_rev.status,
            "tilt_status": p_tilt.status,
        },
        "CASE_03": {
            "status": "PASS" if c03_ok else "FAIL",
            "front_volume_mm3": round(cb_front_m.volume_mm3, 4),
            "back_volume_mm3": round(cb_back_m.volume_mm3, 4),
            "boolean_symdiff_mm3": round(symdiff_vol, 5),
            "expected_symdiff_mm3": round(expected_symdiff, 5),
            "shoulder_z_front_mm": round(z_front, 4) if z_front is not None else None,
            "shoulder_z_back_mm": round(z_back, 4) if z_back is not None else None,
            "caught_by_3d_not_volume": caught_3d,
        },
        "CASE_04": {
            "status": "PASS" if c04_ok else "FAIL",
            "agent_a_available_per_quadrant": info_a["available_per_quadrant"],
            "agent_b_available_per_quadrant": info_b["available_per_quadrant"],
            "combined_available_per_quadrant": info_ab["available_per_quadrant"],
            "merge_state": decision.state,
            "rollback_preserved_pitch": coord.head.params["pitch"],
            "rollback_preserved_edge_web": coord.head.params["edge_web"],
            "diagnostics": [d.code for d in decision.diagnostics],
        },
        "CASE_05": {
            "status": "PASS" if c05_ok else "FAIL",
            "edits": c05_results,
        },
    }


def run_five_e2e_workflows(
    backend: FreeCADOCCTBackend | None = None,
    artifact_dir: Path | None = None,
) -> dict[str, Any]:
    """Run all 5 end-to-end integrated workflows."""
    be = backend or get_live_backend()
    out_dir = Path(artifact_dir) if artifact_dir else Path(tempfile.mkdtemp(prefix="cx_e2e_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    # E2E-1: Spec -> CAD IR DAG -> Live OCCT STEP -> Incremental Edit
    g = build_circular_plate_graph()
    cache = BuildCache()
    execute_plan(g, bind_plan(g), backend=be, cache=cache)
    p_ed = bind_plan(g, overrides={"bolt_count": 8, "chamfer_dist": 1.0})
    inc = execute_plan(g, p_ed, backend=be, cache=cache)
    full = execute_plan(g, p_ed, backend=be, cache=None)
    eq1 = verify_incremental_equivalence(inc, full)
    e2e1_ok = eq1["equivalent"]

    # E2E-2: DXF Evidence + Projection Check
    dxf_path = out_dir / "e2e2_flange.dxf"
    import ezdxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_circle((0.0, 0.0), 82.5, dxfattribs={"layer": "OUTLINE"})
    msp.add_circle((0.0, 0.0), 30.75, dxfattribs={"layer": "OUTLINE"})
    d1 = msp.add_diameter_dim(center=(0.0, 0.0), radius=82.5, angle=45.0, override={"dimtxt": 3.5})
    d1.render()
    doc.saveas(dxf_path)
    dxf_ev = extract_dxf_evidence(dxf_path, has_independent_thickness=False, has_through_hole_confirmation=False)
    proj = check_projection_standard(
        front_bbox=(0.0, 0.0, 100.0, 60.0),
        top_bbox=(0.0, -90.0, 100.0, -20.0),
        right_side_bbox=(120.0, 0.0, 170.0, 60.0),
        asymmetric_feature_top_on_bottom_side=True,
    )
    e2e2_ok = (
        len(dxf_ev.circles) >= 2
        and len(dxf_ev.uncertainties) >= 1
        and proj["projection_standard"] == "FIRST_ANGLE"
    )

    # E2E-3: Bounded Repair Loop (BC-07 Flange BCD violation -> auto-repair to minimal valid BCD)
    flange_intent = build_bc07_flange_intent(bcd_candidates=(115.0, 120.0, 125.0, 130.0, 135.0))

    def _flange_validator(p: dict[str, Any]) -> ValidationOutcome:
        bcd = float(p["bcd"])
        hole_d = float(p["bolt_d"])
        bore_d = float(p["bore_d"])
        od = float(p["od"])
        inner_lig = (bcd - hole_d) / 2.0 - bore_d / 2.0
        outer_lig = od / 2.0 - (bcd + hole_d) / 2.0
        ok = inner_lig >= 15.0 and outer_lig >= 10.0
        errs = []
        if inner_lig < 15.0:
            errs.append(f"inner_ligament={inner_lig:.2f}<15")
        if outer_lig < 10.0:
            errs.append(f"outer_ligament={outer_lig:.2f}<10")
        return ValidationOutcome(
            passed_invariants=frozenset({"flange_ligament"}) if ok else frozenset(),
            failed_invariants=frozenset() if ok else frozenset({"flange_ligament"}),
            affected_params=frozenset({"bcd"}),
            status="PASS" if ok else "FAIL",
            reason="; ".join(errs) if errs else "ok",
        )

    def _flange_step_recheck(p: dict[str, Any]) -> tuple[str, str]:
        try:
            spec = BoltedFlangeSpec(
                od=float(p["od"]),
                bore_d=float(p["bore_d"]),
                thickness=float(p["thickness"]),
                bcd=float(p["bcd"]),
                bolt_count=4,
                bolt_d=float(p["bolt_d"]),
            )
            sh, m = build_bolted_flange(be, spec)
            step_p = out_dir / f"e2e3_repaired_bcd_{int(round(spec.bcd))}.step"
            be.export_step(sh, step_p)
            sh_re = be.import_step(step_p)
            m_re = be.compute_metrics(sh_re)
            if not m_re.is_valid or abs(m_re.volume_mm3 - m.volume_mm3) > 1.0:
                return "FAIL", "reimported STEP invalid or volume drift"
            return "PASS", f"STEP re-imported valid vol={m_re.volume_mm3:.2f}"
        except Exception as exc:
            return "FAIL", str(exc)

    repair_rec = run_bounded_repair(
        intent=flange_intent,
        original_params={
            "od": 165.0,
            "bore_d": 61.5,
            "bolt_d": 18.0,
            "bcd": 100.0,
            "thickness": 19.0,
        },
        validator_fn=_flange_validator,
        step_recheck_fn=_flange_step_recheck,
        require_step_recheck=True,
    )
    e2e3_ok = (
        repair_rec.final_status == "REPAIRED"
        and repair_rec.repaired_params is not None
        and repair_rec.repaired_params["bcd"] == 115.0
    )

    # E2E-4: STEP & STL Reverse Engineering -> Parametric Reconstruction -> Bidirectional Residual
    spacer_shape = be.cut(be.make_cylinder(radius=20.0, height=15.0), [be.make_cylinder(radius=10.0, height=15.0)])
    spacer_step = out_dir / "e2e4_spacer.step"
    spacer_stl = out_dir / "e2e4_spacer.stl"
    be.export_step(spacer_shape, spacer_step)
    be.export_stl(spacer_shape, spacer_stl, linear_deflection=0.05)

    re_step = recognize_step_part(be, spacer_step)
    re_stl = recognize_stl_spacer(spacer_stl, backend=be)
    e2e4_ok = (
        re_step.part_family == "coaxial_spacer"
        and abs(re_step.reconstructed_spec["outer_radius_mm"] - 20.0) < 0.05
        and abs(re_step.reconstructed_spec["inner_radius_mm"] - 10.0) < 0.05
        and re_stl.part_family == "coaxial_spacer"
        and abs(re_stl.reconstructed_spec["outer_radius_mm"] - 20.0) < 0.25
        and abs(re_stl.reconstructed_spec["inner_radius_mm"] - 10.0) < 0.25
        and re_stl.residuals is not None
        and re_stl.residuals.hausdorff_mm < 0.5
    )

    # E2E-5: Parametric Stress Test (IPO Pairwise + 16-Class Mutation Suite)
    ipo = pairwise_ipo_sweep({"a": [1, 2, 3], "b": [10, 20], "c": [100, 200, 300]})
    oat = oat_sweep({"a": 1, "b": 10}, {"a": [1, 2, 3], "b": [10, 20]})
    mut = run_mutation_suite()
    e2e5_ok = (
        len(ipo.cases) >= 9
        and len(oat.cases) == 4
        and mut["total_classes"] == 16
        and mut["killed_count"] == 16
    )

    return {
        "E2E_1_cad_ir_incremental": {"status": "PASS" if e2e1_ok else "FAIL", "vol_rel_err": round(eq1["leaves"]["P6_chamfer_top"]["vol_rel_err"], 8)},
        "E2E_2_dxf_and_projection": {
            "status": "PASS" if e2e2_ok else "FAIL",
            "circle_count": len(dxf_ev.circles),
            "uncertainties": [u.kind for u in dxf_ev.uncertainties],
            "projection_standard": proj["projection_standard"],
        },
        "E2E_3_bounded_repair": {
            "status": "PASS" if e2e3_ok else "FAIL",
            "final_status": repair_rec.final_status,
            "selected_bcd": repair_rec.repaired_params["bcd"] if repair_rec.repaired_params else None,
            "evaluated_count": len(repair_rec.candidates_evaluated),
        },
        "E2E_4_reverse_engineering": {
            "status": "PASS" if e2e4_ok else "FAIL",
            "step_family": re_step.part_family,
            "step_params": re_step.reconstructed_spec,
            "stl_family": re_stl.part_family,
            "stl_params": re_stl.reconstructed_spec,
            "stl_hausdorff_mm": round(re_stl.residuals.hausdorff_mm, 5) if re_stl.residuals else None,
        },
        "E2E_5_stress_and_mutation": {
            "status": "PASS" if e2e5_ok else "FAIL",
            "ipo_points": len(ipo.cases),
            "oat_points": len(oat.cases),
            "mutation_killed": f"{mut['killed_count']}/{mut['total_classes']}",
        },
    }


def run_full_verification(artifact_dir: Path | None = None) -> dict[str, Any]:
    """Execute complete CX-INTEGRATION-V1 verification suite and return structured report."""
    kernels = detect_kernels()
    be = get_live_backend()
    out_dir = Path(artifact_dir) if artifact_dir else Path(tempfile.mkdtemp(prefix="cx_verify_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    cases = run_case01_to_05(be, out_dir / "cases")
    bench_a = run_benchmark_a_parts(be, out_dir / "bench_a")
    bench_b = run_benchmark_b_assemblies(be)
    bench_c = run_benchmark_c_bem800(be, out_dir / "bench_c")
    e2e = run_five_e2e_workflows(be, out_dir / "e2e")

    all_pass = (
        all(v["status"] == "PASS" for v in cases.values())
        and bench_a["status"] == "PASS"
        and bench_b["status"] == "PASS"
        and bench_c["status"] == "PASS"
        and all(v["status"] == "PASS" for v in e2e.values())
    )
    report = {
        "suite": "CX-INTEGRATION-V1",
        "overall_status": "PASS" if all_pass else "FAIL",
        "kernels": kernels,
        "cases": cases,
        "benchmark_a_parts": bench_a,
        "benchmark_b_assemblies": bench_b,
        "benchmark_c_bem800": bench_c,
        "e2e_workflows": e2e,
    }
    report["report_sha256"] = sha256_canonical(report)
    return report
