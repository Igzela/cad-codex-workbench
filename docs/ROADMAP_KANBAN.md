# CAD Codex Workbench roadmap • 2027-01-03

## R17 intake checkpoint (verified against main d13dca18)

Source R17 roadmap dated 2027-01-02 15:21:29 UTC. R16 reconciliation was merged in [#53](https://github.com/Igzela/cad-codex-workbench/pull/53), with both exact-head/merge CI runs reporting 752 passed, 1 skipped.

- **R17 read-only MCP bridge — HOLD, source delivered, not merged.** The ZIP and companion patch match after removing the native export's BOM/CRLF and restoring one final newline. All three patch files match the source ZIP and apply to 2d04f50d. In a clean Python 3.12 virtual environment without the external MCP SDK, all 73 source tests passed. The actual stdio process successfully invoked the existing plate preflight, but accepted duplicate JSON-RPC request IDs and an object-valued request ID (reply ID became null); a nested contributor with an undeclared field also passed despite the advertised closed schema. Duplicate part IDs were silently collapsed, not rejected. With the separate installed MCP SDK present, the source tests failed to import `mcp.workbench_server` because the SDK shadows the repository's namespace. These are integration/contract failures, not a finding that all existing validators fail. Require strict transport/member validation, portable import/launch behavior, explicit backend dependencies and a clear distinction between IR schema preflight, static STEP lint and measured solid acceptance before promotion.
- Source R17 lists R11–R16 as delivered; their HOLD decisions below still apply. The M-series is paused after M2b; no M3–M7 work is assigned. R18 (previously proposed as R17) is the source roadmap's IR-to-real-STEP reconciliation candidate, subject to independent evidence and compatible shared contracts. Do not add another parallel IR compiler.
- Source radar leads: `daobataotie/CAD-MCP`, `sandraschi/qcad-mcp`, and `pzfreo/specify-core-python` (concept only). No code imported or license verification claimed from this checkpoint.

## R16 intake checkpoint (verified against main 2d04f50d)

Source roadmap R16, modified 2027-01-02 11:32:48 UTC. Source delivery status and repository integration status are separate. The independent [generic CAD roadmap](generic-cad-roadmap.md) governs M0–M7 and is not replaced here.

| Increment | Integration state and evidence |
|---|---|
| M0–M1 mixed diameter plate | Merged [#48](https://github.com/Igzela/cad-codex-workbench/pull/48); independent reference and STEP acceptance in benchmarks/m1. |
| M2a compound seat grooves | Merged [#49](https://github.com/Igzela/cad-codex-workbench/pull/49); subsequently extended by M2b. |
| M2b complete front tubesheet envelope | Merged [#55](https://github.com/Igzela/cad-codex-workbench/pull/55). Exact head and PR merge CI each 752 passed, 1 skipped. Independent STEP readback preserves 416 through holes, six Ø16 ×25 mm blind envelopes and seat grooves, symmetric difference 0.0000071451 mm³. Academic model only; real threads and manufacturing acceptance not established. |
| Parametric sheet metal / clearance | Merged [#50](https://github.com/Igzela/cad-codex-workbench/pull/50). |
| R11 symbolic GD&T | [#51](https://github.com/Igzela/cad-codex-workbench/pull/51) draft, **HOLD**: malformed feature-control frames and missing/incorrect datums accepted. |
| R12 sheet clearance | **HOLD**: transformed PDF stroke and leader/obstacle cases misclassified; isolated vs combined test results differ. |
| R13 PDF export only | Merged [#52](https://github.com/Igzela/cad-codex-workbench/pull/52). Standalone stroke-width regression; exact head, PR merge and post-merge CI each 714 passed, 1 skipped. Separate R13 audit module **HOLD**, not merged. |
| R14 topology/face accounting | **HOLD**: malformed STEP and duplicate faces accepted; part-relative displacement may leave fingerprint unchanged. |
| R15 part IR compiler | Delivered, **HOLD**: 46 source tests passed, but independent literal unit test compiled 2×3×4 cm as 24 instead of 24,000 mm³; cached global metrics and disjoint-cycle omissions, incompatible operation contracts. Do not equate analytic dry-run with real STEP acceptance. |
| R16 assembly IR | Delivered, **HOLD**: 83 source tests passed, but existing DN50 pose adapter ignores a 90° flange rotation; original/mutated IR both valid with identical digest. Independent same-environment STEP mutation adds 90° coaxial / parallelism errors, 9.5 mm gap, and 30,548.86 mm³ interference. Baseline also had shared readback pose warnings/failures in that local off-pin environment; this is differential evidence, not a claim that the baseline fully passed. Fixed joint phase, oriented mobility, fit clearance also have false passes. |
| CX02–12 legacy drafts | Existing R6 / later M routes cover most source rounds; not reapply wholesale. CX10 strict DXF→editable profile is a separate partial gap (visibility and precision contracts need work), CX11 shifted-part reconstruction candidate [#54](https://github.com/Igzela/cad-codex-workbench/pull/54) is paused and not merged. |

### Research queue

1. R18 candidate (renumbered in source R17): independent IR ↔ STEP reconciliation across the existing OperationGraph / plate_ir / pocket_ir actual execution path. Keep the immutable acceptance fixture separate; analytic checks must not masquerade as measured B-Rep. Correct shared operator, unit, frame, and cache semantics before broad compiler integration.
2. M0–M2b are complete for the stated geometry contracts. M3 onward is paused, not an active work assignment. Continue independently reviewing Gemini R-series delivery; the separate generic roadmap retains later M stages for a future restart.
3. Later, integrate general V4 part drawing and assembly BOM routing through the verified STEP stage. Establish geometry-aware assembly paths and full oriented constraint rank before claiming M4 equivalence; planar sketch DoF lint is exploratory.
4. External-source radar additions are leads, not imported dependencies: `muni-works/vcad`, `andymai/brepkit`. Confirm source/licence before incorporating any code.

The table above is the gate; prior proposal numbers below are historical, not independent current assignments.


## Integrated capabilities

- [x] CX Integration R6 ([#44](https://github.com/Igzela/cad-codex-workbench/pull/44), 20751c7) added CAD planning, geometry checks, assembly and repair benchmarks. The BEM800 candidate remains experimental.
- [x] R08 adds static STEP lint and graph comparison in `validators/common/step_static_lint.py`. Use a geometry kernel for actual solid validation.
- [x] R09 adds tolerance stack analysis and parameter sensitivity in `validators/common/tolerance_stackup.py`. Check the distributions and independence assumptions before interpreting yield.
- [x] R10 adds fit callout checks and BOM balloon reconciliation in `validators/common/iso_fits_and_balloons.py`. Coverage is limited to the implemented classes and ranges. Confirm dimensions against the applicable standard before release.

Run the three validator suites with `python -m pytest -q tests/test_step_static_lint.py tests/test_tolerance_stackup.py tests/test_iso_fits_and_balloons.py`.

## Separate design track

- [ ] Keep `feat/bem800-3d-hlr-upgrade` separate until the four-pass specification and generator can coexist with the 220-tube regression target. The V6 design uses 5200 mm tubes and 30 baffles. The CX benchmark uses 4500 mm and 24.

## Earlier rounds

- [x] **R01 (2026-12-27)**: Pure-`ezdxf` 2D DXF Sheet-Layout, Text-Overlap & GB/T Drafting-Basics QA Gate (`validators/common/dxf_sheet_qa.py`, `tests/test_dxf_sheet_qa.py`, 65/65 pytest pass).  
- [x] **R02 (2026-12-28)**: Pre-Generation Engineering Spec Sanity Validator for `kerosene_cooler` (`validators/common/engineering_sanity.py`, `tests/test_engineering_sanity.py`, 64/64 pytest pass).  
- [x] **R03 (2026-12-30)**: Cross-Family Assembly Engineering Sanity Checker (`validators/common/assembly_sanity.py`, `tests/test_assembly_sanity.py`, 77/77 non-OCCT pytest pass).  
- [x] **R04 (2026-12-30)**: Clean-Room 2D Callout, Leader & Dimension Collision-Avoidance Solver (`autocad/scripts/label_placer.py`, `tests/test_label_placer.py`, 64/64 pytest pass) \+ `docs/3D_ENGINE_INTEGRATION_PLAN.md`.  
- [x] **R05 (2026-12-30)**: Clean-Room GB/T 14689 / GB/T 10609.1-2 / HG/T 20668 Monochrome Engineering Sheet Template Engine (`autocad/scripts/gbt_sheet.py`, `tests/test_gbt_sheet.py`, 61/61 non-OCCT pytest pass).  
- [x] **R06 (2026-12-31)**: Clean-Room GB/T 14692 Multi-View Auto-Layout, `largest_empty_rect`, Post-Layout Gutter Relaxation & Non-Vacuous Dimension Provenance Audit Engine (`autocad/scripts/view_layout.py`, `tests/test_view_layout.py`, 63/63 non-OCCT pytest pass).  
- [x] **R07 (2026-12-31)**: Clean-Room Rendered-Entity DXF Structural/Ink-Crossing Linter & Multiplicity-Preserving Geometric Revision Diff \+ Revision-Cloud Engine (`validators/common/dxf_diff_lint.py`, `tests/test_dxf_diff_lint.py`, 63/63 non-OCCT pytest pass; verified on `portfolio/kerosene_cooler_v2/kerosene_cooler.dxf` and `housing_v1 -> housing_v2`).

## Backlog

- [ ] **R11 Candidate A — Zero-OCCT GD&T Symbolic Rule Engine (`validators/common/gdt_rules.py`)**: 3-layer separation (`extra="forbid"` schema / stateless self-registering rules / `audit_status` metadata) supporting `GB/T 1182` & `ISO 1101` vs `ASME Y14.5-2018` divergence (inspired by `gdt-coach`).
- [ ] **R11 Candidate B — CPU Euclidean Distance Transform (EDT) Sheet-Clearance & ISO 129-1 Dimension-Stacking Engine (`autocad/scripts/sdf_sheet_layout.py`)**: `numpy`/`scipy` EDT clearance field over exact 2D projected outlines, `FIRST_DIM_OFFSET_MM=10.0` / `DIM_STACK_STEP_MM=7.0`, skipping centerlines (inspired by `build123d-techdraw`).
- [ ] **R11 Candidate C — Multi-Method Shell-and-Tube Thermal/Hydraulic Cross-Check Gate (`validators/common/hx_cross_check.py`)**: Pure-Python scalar + TEMA E even-pass topology whitelist cross-checking Gnielinski / Zukauskas / Bell-Delaware correlations (inspired by `CalebBell/ht`).
- [ ] **R11 Candidate D — 5-Level B-Rep Face Accounting & Rotation-Invariant Fingerprint Contract (`validators/common/face_accounting.py`)**: `feature > refused > body > supporting > unexplained` face ledger + $s=\sqrt{\sum A_i}$ scale normalization (inspired by `pzfreo/quiddity`).

### Earlier proposals

- [ ] **Proposal A — Externalized Standard-Part Lookup Registry & Port Compatibility Checker (`validators/common/std_parts_registry.py`)**: Clean-room typed YAML/CSV lookup tables (`HG/T 20592` PN16/PN25 flanges, `NB/T 47065.1` 120° saddles, `GB/T 9948` tubes, `GB/T 25198` elliptical heads) with monotonicity validation (`OD > ID`, `BCD > bore`) and pre-kernel port mating checks (PN rating, RF/FF facing, bolt count), inspired by `bd_warehouse` & `quetzal`.  
- [ ] **Proposal B — Declarative `verify_spec` Contract & YAML Perturbation Sensitivity Harness (`validators/common/spec_perturbation.py`)**: Non-vacuous `conforms = fail == 0 and checked >= 1`, fail-closed `metric_errors`, and ±5%/±10% perturbation classification (`robust | brittle | coupling`).  
- [ ] **Proposal C — Pure-Python STL/Tessellated Mesh Betti-Number `(b0, b1, b2)` & Keep-In/Keep-Out Interface Gate** (inspired by `huggingface/cadgenbench`).  
- [ ] **Local OCCT Track — 3D HLR, Silhouette & Kerosene Cooler Structural Upgrade**: Rear-half-space HLR (`retained_edges`), Analysis Situs 9-point B-Rep shape validity checklist, 4-pass elliptical heads & 120° 5-rib `NB/T 47065.1` saddle with bolt holes.

## Audited External Open-Source Radar Registry (Deduplication List — 25 Projects)

1. `wyhqyhyyzyq/step-three-view-toolkit` (v3.0.2, R04; **No root LICENSE** -> clean-room only).
2. `build123d/bd_warehouse` (v0.4.0 / `27da3e2`, R05; **Apache-2.0**).
3. `pzfreo/build123d-mcp` (v0.3.95 / `acf061f`, R05; **Apache-2.0**).
4. `myvoton/industrial-cad-dust-collector` (`dcba1f8`, R05; **No root LICENSE** -> clean-room only).
5. `27painter/cad-deliver-mcp` (v1.1.1, R05; MIT stated -> clean-room only).
6. `mozman/ezdxf` (v1.4.5, R05; **MIT**).
7. `pzfreo/draftwright` (v0.6.1 / `main` 2026-12-30, R06; **GNU AGPL-3.0** -> clean-room only).
8. `sushkoivan/isodraw` (v0.1.0 2026-11-26, R06; **MIT**).
9. `Analysis Situs 2026.2` (`analysissitus.org`, 2026-12-29, R06; **BSD-3-Clause**).
10. `BiteFoundry/cad` (v0.20.0, 2026-12-27, R07; **MIT** core).
11. `wieslawsoltes/DxfParser` (`main` ~2026-10, R07; **MIT**).
12. `huggingface/cadgenbench` (v0.1.0, 2026, R07; **Apache-2.0**).
13. `EdgarJRobles/quetzal` (v1.8.11, 2026, R07; **LGPL-3.0-or-later** -> clean-room only).
14. `sunnyday-technologies/CADCLAW` (v0.11.0 / `4919dfb`, R08; **MIT**).
15. `kaizensx/form-studio` (v1.2, R08; **AGPL-3.0-or-later** + CC BY-NC 4.0 subdir -> clean-room only).
16. `mikedh/trimesh` (v5.2.6, 2026-12-21, R08; **MIT**).
17. `IfcOpenShell/step-file-parser` (`main` 2026, R08; **LGPL-2.1** -> clean-room only).
18. `mustafabaylamak/gdt-coach` (`700573f`, 2026-07, R09; **MIT**).
19. `robertdosa/EasyStackup` (`v0.2.0`, 2026-09-07, R09; **MIT**).
20. `CalebBell/ht` (`v1.2.0` + `fluids v1.3.1` 2026-06-22, R09; **MIT**).
21. `jeremylongshore/cad-ai-agent` (`v1.0.0`, 2026-12-27, R09; **Apache-2.0**).
22. `szubster/build123d-techdraw` (`v0.15.0`, 2026-12-27 / commit 2026-12-30, R10; **Apache-2.0** -> CPU EDT SDF clearance field, ISO 129-1 dim stacking `10.0/7.0 mm`, `SheetOccupancy` skipping centerlines; avoid SVG-to-DXF arc flattening).
23. `DukeOfCheese/openswx` (`v0.9.0`, 2026-12-31, R10; **Apache-2.0** -> ISO 286-1 with `K/M/N/P` Δ-corrections & `M6 250–315 = -9 µm` exception, ISO 2768-1, stable ballooning order, ISO 5457 zoning skipping `I`/`O`, defensive fit re-derivation).
24. `pzfreo/quiddity` (`v0.7.7`, 2026-12-30 / push 2026-12-31, R10; **Apache-2.0** -> pure-Rust zero-OCCT B-Rep feature recognition, boolean-free HLR sectioning, 5-level `face_accounting`, rotation-invariant scale $s=\sqrt{\sum A_i}$).
25. `KittyCAD/ezpz` (`0.2.29`, push 2026-12-25, R10; **MIT** -> sparse LM 2D constraint solver + `ColPivQr` DOF nullspace analysis; exposed overdamped false-convergence & double-squared DOF tolerance pitfalls).
