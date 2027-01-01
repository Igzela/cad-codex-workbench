# CX-INTEGRATION-V1 API Contracts

All modules are importable from `cx_integration.*` with strict dataclass inputs/outputs and deterministic canonical serialization.

| Module | Primary Entry Points | Key Guarantees |
|---|---|---|
| `core` | `get_live_backend()`, `detect_kernels()`, `sha256_canonical(obj)` | Normalizes `-0.0`, rejects non-finite floats, wraps FreeCAD/OCCT safely |
| `cad_ir` | `bind_plan(graph, overrides=...)`, `execute_plan(graph, plan, backend, cache=...)`, `verify_incremental_equivalence(inc, full)` | Cycle detection (`CadIrCycleError`), deterministic Kahn topo sort, content-addressed cache |
| `feature_library` | `build_bolted_flange`, `build_counterbore_plate`, `build_stepped_shaft`, `build_pillow_block`, `build_segmental_baffle`, `build_tubesheet`, `build_cylindrical_tube` | Wall-thickness guard (`MIN_WALL_MM`), analytical volume self-verification |
| `geometry_selector` | `extract_brep_snapshot(shape)`, `resolve_selector(snap, selector)` | Unique/Ambiguous/Not-Found status; `ShoulderBetweenSelector` adjacency resolution |
| `assembly_solver` | `solve_translation_mates(parts, ports, mates)`, `check_tube_bore_pair(pair)`, `check_tube_bore_batch_vectorized(...)`, `check_disjoint_axial_layers(...)` | SVD rank & residual classification; dual-end-plane clearance; 8,512-pair vectorized batch |
| `agent_coordination` | `CoordinationCoordinator`, `run_parallel_workers(...)`, `bem_four_pass_coupling_gate(params)` | 7-gate OCC merge, write-skew rejection, atomic rollback, JSONL audit log |
| `design_intent` / `agent_repair` | `build_bem_four_pass_intent(mode)`, `build_bc07_flange_intent(...)`, `run_bounded_repair(...)` | Mode A/B freeze enforcement, bounded candidate budget, monotonic non-regression |
| `visual_review` | `extract_dxf_evidence(dxf_path)`, `check_projection_standard(...)`, `compare_step_multiview(be, ref, cand)` | OCS/dim audit + 2D silhouette diff + exact 3D OCCT Boolean symmetric diff |
| `reverse_engineering` | `recognize_step_part(be, step_path)`, `recognize_stl_spacer(stl_path, be)`, `audit_stl_mesh(tris)` | Rejects open/degenerate meshes; returns bidirectional Hausdorff & volume residuals |
| `parametric_stress_test` | `run_case01_cut_fraction_sweep()`, `run_mutation_suite()`, `oat_sweep`, `pairwise_ipo_sweep`, `full_factorial_sweep`, `seeded_random_sweep` | Exact integer-tick `0.2000..0.3000` sweep; 16/16 mutation classes |
| `assembly_sequence` | `plan_assembly_sequence(occurrences, ...)`, `tarjan_scc(nodes, adj)`, `evaluate_geometric_dfm(measurements)` | Exact disassembly-to-assembly reversal, Tarjan SCC deadlock cycle reporting |
| `benchmarks` | `run_case01_to_05`, `run_benchmark_a_parts`, `run_benchmark_b_assemblies`, `run_benchmark_c_bem800`, `run_five_e2e_workflows`, `run_full_verification` | Unified verification contract invoked by `scripts/verify_cx_integration.py` |
