# CX-INTEGRATION-V1 System Architecture

## 1. Layered Overview
`cx_integration/` unifies `CX01 v2` through `CX12` into a 10-module, clean-room, deterministic 3D mechanical CAD architecture sitting cleanly alongside existing `cad-codex-workbench` code (zero breaking changes to `origin/main` @ `df259c6bbee26dc4d86343af00a057d565d73187`).

- **Kernel & Canonical Layer (`core.py`)**:
  - Live `FreeCADOCCTBackend` (`FreeCAD 0.20.2` / OpenCASCADE) for real B-Rep construction, Booleans, STEP/STL I/O, tessellation, and volume/COM/bbox metrics (including `Part.Compound` volume-weighted COM).
  - Canonical JSON / SHA-256 hashing (`-0.0` normalized to `0.0`, sorted keys, finite checks) and `Frame3D` orthonormal basis helpers.
  - Explicit kernel detection (`freecad_occt`: available; `build123d`: honestly reported as unavailable / `PENDING_RUNTIME` in this sandbox).
- **Layer 1 — Parametric IR & Incremental Build (`cad_ir.py`, CX02)**:
  - Explicit parameter DAG (`ParamNode`) + feature operation DAG (`FeatureOpNode`) with deterministic topological sort (Kahn + tie-breaking) and cycle rejection (`CadIrCycleError`).
  - Content-addressed `BuildCache` keyed by canonical `(op_digest, upstream_digests, backend_version)` ensuring 100% incremental/full equivalence (verified in CASE 05).
- **Layer 2 — Parametric Feature Library (`feature_library.py`, CX04)**:
  - 22 mechanical & process-equipment feature specifications (`BoltedFlangeSpec`, `CounterboreHoleSpec`, `SteppedShaftSpec`, `PillowBlockSpec`, `SegmentalBaffleSpec`, `TubesheetHoleFieldSpec`, `CylindricalTubeSpec`, etc.) with wall-thickness guards, sequential non-overlapping cuts for concentric tools, and analytical volume self-verification.
- **Layer 3 — Topological & Analytic Geometry Selector (`geometry_selector.py`, CX03)**:
  - Multi-tier selector stack: `TagSelector` -> `AnalyticFaceSelector` -> `ShoulderBetweenSelector` (adjacency-based shoulder detection distinguishing Z=9.0 vs Z=3.0 on CASE 03) -> `FallbackChain`.
- **Layer 4 — Assembly Constraint Solver & Radial Clearance (`assembly_solver.py`, CX01 v2 + CX05)**:
  - SVD-based linear translation mate solver classifying `WELL_CONSTRAINED`, `UNDER_CONSTRAINED`, `OVER_CONSTRAINED`, and `CONFLICTING`.
  - Dual-end-plane radial clearance engine (`check_tube_bore_pair`) catching opposite-direction radial interference (`-0.01 mm`), same-direction preservation (`+0.02 mm`), reversed axis polarity, and tilt violations, plus vectorized NumPy batch verification at 8,512-pair BEM800 scale.
- **Layer 5 — Multi-Agent OCC Coordination (`agent_coordination.py`, CX06)**:
  - 7-gate Optimistic Concurrency Control coordinator (`CoordinationCoordinator`) with disjoint `OwnershipMap`, stale-snapshot rejection, write-skew coupling gate (`bem_four_pass_coupling_gate` rejecting CASE 04 `94 < 98`), atomic rollback, `ThreadPoolExecutor` parallel workers, and JSONL audit trail (`handoff_audit.jsonl`).
- **Layer 6 — Design Intent Tree & Bounded Repair (`design_intent.py` + `agent_repair.py`, CX07)**:
  - Hierarchical `DesignIntentTree` with `MODE_A_OPEN` vs `MODE_B_FROZEN_TUBESHEET` (explicitly freezing `pitch` and `edge_web`).
  - Bounded arity-1/2 repair (`run_bounded_repair`) with deterministic smaller-value tie-breaking and monotonic non-regression on satisfied invariants.
- **Layer 7 — Visual, DXF & 3D Geometric Review (`visual_review.py`, CX08 + CX10)**:
  - `ezdxf` geometric/OCS/dimension auditor with explicit uncertainty reporting (`THICKNESS_UNKNOWN`, `COAXIAL_DEPTH_AND_SIDE_UNKNOWN`), ISO First-Angle / ASME Third-Angle projection standard checker, and `compare_step_multiview` combining 3-view Shapely silhouette diff + exact 3D OCCT Boolean symmetric difference (`735.13268 mm³` on CASE 03).
- **Layer 8 — Reverse Engineering (`reverse_engineering.py`, CX11)**:
  - Dual-path recognizer: Path A exact STEP analytic B-Rep extraction (`recognize_step_part`) and Path B pure NumPy/SciPy STL manifold audit + Kasa/least-squares cylinder fitting (`recognize_stl_spacer`), with symmetric bidirectional Hausdorff & volume residuals.
- **Layer 9 — Parametric Stress Test & Mutation Suite (`parametric_stress_test.py`, CX09)**:
  - OAT, Full-Factorial, IPO Pairwise, and Seeded Random sweep planners; 2nd-difference nonlinearity detector; 16-class mutation suite (`16/16` killed); and CASE 01 1,001-point `cut_fraction` sweep (`327 preserved / 608 shifted / 66 infeasible`).
- **Layer 10 — Assembly Sequence & Geometric DFM (`assembly_sequence.py`, CX12)**:
  - 4-tier disassembly search (AABB swept clearance + OCCT exact check), Tarjan SCC deadlock analyzer, and geometric-only DFM checks.
