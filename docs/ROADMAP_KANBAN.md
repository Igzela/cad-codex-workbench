# CAD Codex Workbench — R\&D Roadmap & Kanban (Updated: 2026-12-31 R07)

Base repository: `https://github.com/igzela/cad-codex-workbench` (last audited `origin/main`: `e1e29d4`)

## Completed (Independent Zero-Conflict PR Bundles off `e1e29d4`)

- [x] **R01 (2026-12-27)**: Pure-`ezdxf` 2D DXF Sheet-Layout, Text-Overlap & GB/T Drafting-Basics QA Gate (`validators/common/dxf_sheet_qa.py`, `tests/test_dxf_sheet_qa.py`, 65/65 pytest pass).  
- [x] **R02 (2026-12-28)**: Pre-Generation Engineering Spec Sanity Validator for `kerosene_cooler` (`validators/common/engineering_sanity.py`, `tests/test_engineering_sanity.py`, 64/64 pytest pass).  
- [x] **R03 (2026-12-30)**: Cross-Family Assembly Engineering Sanity Checker (`validators/common/assembly_sanity.py`, `tests/test_assembly_sanity.py`, 77/77 non-OCCT pytest pass).  
- [x] **R04 (2026-12-30)**: Clean-Room 2D Callout, Leader & Dimension Collision-Avoidance Solver (`autocad/scripts/label_placer.py`, `tests/test_label_placer.py`, 64/64 pytest pass) \+ `docs/3D_ENGINE_INTEGRATION_PLAN.md`.  
- [x] **R05 (2026-12-30)**: Clean-Room GB/T 14689 / GB/T 10609.1-2 / HG/T 20668 Monochrome Engineering Sheet Template Engine (`autocad/scripts/gbt_sheet.py`, `tests/test_gbt_sheet.py`, 61/61 non-OCCT pytest pass).  
- [x] **R06 (2026-12-31)**: Clean-Room GB/T 14692 Multi-View Auto-Layout, `largest_empty_rect`, Post-Layout Gutter Relaxation & Non-Vacuous Dimension Provenance Audit Engine (`autocad/scripts/view_layout.py`, `tests/test_view_layout.py`, 63/63 non-OCCT pytest pass).  
- [x] **R07 (2026-12-31)**: Clean-Room Rendered-Entity DXF Structural/Ink-Crossing Linter & Multiplicity-Preserving Geometric Revision Diff \+ Revision-Cloud Engine (`validators/common/dxf_diff_lint.py`, `tests/test_dxf_diff_lint.py`, 63/63 non-OCCT pytest pass; verified on `portfolio/kerosene_cooler_v2/kerosene_cooler.dxf` and `housing_v1 -> housing_v2`).

## Next Up / Backlog (Prioritized by @llm-council)

- [ ] **R08 Candidate A — Externalized Standard-Part Lookup Registry & Port Compatibility Checker (`validators/common/std_parts_registry.py`)**: Clean-room typed YAML/CSV lookup tables (`HG/T 20592` PN16/PN25 flanges, `NB/T 47065.1` 120° saddles, `GB/T 9948` tubes, `GB/T 25198` elliptical heads) with monotonicity validation (`OD > ID`, `BCD > bore`) and pre-kernel port mating checks (PN rating, RF/FF facing, bolt count), inspired by `bd_warehouse` & `quetzal`.  
- [ ] **R08 Candidate B — Declarative `verify_spec` Contract & YAML Perturbation Sensitivity Harness (`validators/common/spec_perturbation.py`)**: Non-vacuous `conforms = fail == 0 and checked >= 1`, fail-closed `metric_errors`, and ±5%/±10% perturbation classification (`robust | brittle | coupling`).  
- [ ] **R08 Candidate C — Pure-Python STL/Tessellated Mesh Betti-Number `(b0, b1, b2)` & Keep-In/Keep-Out Interface Gate** (inspired by `huggingface/cadgenbench`).  
- [ ] **Local OCCT Track — 3D HLR, Silhouette & Kerosene Cooler Structural Upgrade**: Rear-half-space HLR (`retained_edges`), Analysis Situs 9-point B-Rep shape validity checklist, 4-pass elliptical heads & 120° 5-rib `NB/T 47065.1` saddle with bolt holes.

## Audited External Open-Source Radar Registry (Deduplication List — 13 Projects)

1. `wyhqyhyyzyq/step-three-view-toolkit` (v3.0.2, R04; **No root LICENSE** \-\> clean-room only; upstream SLDPRT converters Apache-2.0).  
2. `build123d/bd_warehouse` (v0.4.0 / `27da3e2`, R05; **Apache-2.0**).  
3. `pzfreo/build123d-mcp` (v0.3.95 / `acf061f`, R05; **Apache-2.0**).  
4. `myvoton/industrial-cad-dust-collector` (`dcba1f8`, R05; **No root LICENSE** \-\> clean-room pattern only).  
5. `27painter/cad-deliver-mcp` (v1.1.1, R05; MIT stated \-\> clean-room pattern only).  
6. `mozman/ezdxf` (v1.4.5, R05; **MIT**).  
7. `pzfreo/draftwright` (v0.6.1 / `main` 2026-12-30, R06; **GNU AGPL-3.0** \-\> strictly clean-room design study only).  
8. `sushkoivan/isodraw` (v0.1.0 2026-11-26, R06; **MIT**).  
9. `Analysis Situs 2026.2` (`analysissitus.org`, 2026-12-29, R06; **BSD-3-Clause**).  
10. `BiteFoundry/cad` (v0.20.0, 2026-12-27, R07; **MIT** core, third-party MPL-2.0/LGPL-2.1 notices \-\> 6-rule deterministic CI linter, model-space float64 defect anchors, SHA-256 ETag integrity).  
11. `wieslawsoltes/DxfParser` (`main` \~2026-10, R07; **MIT** \-\> multiplicity-preserving geometric diff, 7-bit appearance bitmask, handle-as-hint, CCW/CW revision-cloud union, fail-closed unsupported-entity diagnostics).  
12. `huggingface/cadgenbench` (v0.1.0, 2026, R07; **Apache-2.0** \-\> validity-gated fail-closed verifier, `metric_errors` \+ advisory split, keep-in/keep-out interface sub-volumes, Betti `(b0, b1, b2)` topology score).  
13. `EdgarJRobles/quetzal` (v1.8.11, 2026, R07; **LGPL-3.0-or-later** \-\> clean-room pattern only: externalized CSV piping/flange `tablez/` tables & typed port/connector mating metadata).