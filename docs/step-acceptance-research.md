# Upstream research for independent STEP acceptance

Repository and upstream state checked on 2026-11-26. The commit links identify
the source snapshots reviewed. Test references indicate upstream test code
read during selection. Local execution is reported separately.

## Repository baseline

Remote `main` was `ec4c19b28f7a70b417fb42542a7b4f6681df0638`. PRs #12–#15
introduced and exercised the requirement compiler and family pipeline.
PRs #16–#18 added repair guidance and an edit-before-retry gate. PR #19 added
the cooler's imported B-rep checks, actual DXF/PDF inspection, receipt and
packaging workflow, and the SolidWorks 2024 native-build entry point. Main's
Linux CI completed successfully and published the geometry-validated output.
The Windows/SolidWorks integration was recorded as untested.
[PR #18](https://github.com/Igzela/cad-codex-workbench/pull/18) ·
[PR #19](https://github.com/Igzela/cad-codex-workbench/pull/19) ·
[Main CI](https://github.com/Igzela/cad-codex-workbench/actions/runs/44025902421) ·
[Cooler evidence](cooler-v2-acceptance.md)

The existing family validators already import real STEP, extract cylindrical
surfaces, compare dimensions and volumes, and check assembly clearance and
overlap in spec-defined frames. `validators/common/geometry.py` provides
reusable vector math. `compare_geometry.py` already compares B-rep occupied
volume per matched solid by boolean intersection. The gap was a contract
and CLI that could take an unfamiliar STEP. The existing cylindrical-face
helper supplies radius, axis and a global Z span. Hole acceptance also needs
face orientation, topology at both ends and a datum plane for arbitrary
axes. The new check supplies only that limited recognition.

## Projects and decisions

| Project | Source, evidence and decision |
| --- | --- |
| **build123d** | Apache-2.0, default HEAD 2026-11-24. OCP-backed Python geometry and STEP authoring. Its installed 0.13.0 `import_step` uses STEPCAF, retrieves names/placement/color and ignores the read and transfer return values. Upstream tests exercise STEP import and path types. Reuse its geometry wrappers, normals, B-rep validity and volume on the checked OCP transfer. Retain the pinned release. [Importer](https://github.com/gumyr/build123d/blob/0a3c9748ad6f58bbf2bcb859015bf59072f56b1c/src/build123d/importers.py) · [Tests](https://github.com/gumyr/build123d/blob/0a3c9748ad6f58bbf2bcb859015bf59072f56b1c/tests/test_importers.py) |
| **OCCT / OCP** | OCCT LGPL-2.1 with additional exception, default HEAD 2026-11-11. OCP Apache-2.0, default HEAD 2026-11-14. The installed bindings expose read status, root transfer checks, optimal exact-geometry bounds and face-line intersection. OCCT has regression suites for STEP and modeling. Reuse these operations directly where the higher-level wrapper omits needed results. Declare the already-installed no-VTK OCP wheel at 8.0.1.1.0. The 8.0 binding has API differences from 7.8, so upgrades require real STEP replay. [STEP reader](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/src/DataExchange/TKDESTEP/STEPControl/STEPControl_Reader.cxx) · [STEP regressions](https://github.com/Open-Cascade-SAS/OCCT/tree/4dbfdcc448c0b3e565488afcd626c84483172db9/tests/bugs/step) · [OCCT license](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/dox/license.md) · [OCP](https://github.com/CadQuery/OCP/tree/5a9d672a59ed4914d38da04c3f50d06efb082cae) |
| **CadQuery** | Apache-2.0 per its license text, default HEAD 2026-11-25. Parametric Python workplanes, booleans, and STEP exporters. Exporter tests include STEP unit conversion and re-import. Ran 2.7.0 as a standalone authoring backend. Its OCP 7.8.1.1.post1 wheel and VTK dependencies belong in a separate environment. [Export tests](https://github.com/CadQuery/cadquery/blob/37f9043e2e2ce6d82f4d3db9104d981a61699ab5/tests/test_exporters.py) · [License](https://github.com/CadQuery/cadquery/blob/37f9043e2e2ce6d82f4d3db9104d981a61699ab5/LICENSE) |
| **FreeCAD** | LGPL-2.1, default HEAD 2026-11-25. Full parametric app with Part and STEPCAF reader/writer. The GUI import tests check solids and appearance. Useful as a future exporter and for native assembly or drawing evidence. CadQuery had a reproducible Python wheel setup for this Linux run. FreeCAD authoring remains untested here. [Reader](https://github.com/FreeCAD/FreeCAD/blob/8861f26a7c0c2046716b21c5e8fce352bc4c6e8d/src/Mod/Import/App/ReaderStep.cpp) · [STEP tests](https://github.com/FreeCAD/FreeCAD/blob/8861f26a7c0c2046716b21c5e8fce352bc4c6e8d/src/Mod/Import/importtests/TestImportStepGui.py) |
| **build123d-mcp** | Apache-2.0, default HEAD 2026-11-19. Session-based code execution, geometry checks, renders and bounded STEP diff reports via Specify Core. Source tests cover curved-face accounting and repeated geometry. These complement the existing optional MCP integration. Its server, transport, worker and visualization dependencies are unnecessary for a one-shot contract CLI. Its bounded evidence is a useful pattern for agent feedback. [STEP diff](https://github.com/pzfreo/build123d-mcp/blob/a86c963e6191477af06fdc4dd910e306a45cecf1/src/build123d_mcp/tools/diff_step.py) · [Diff regressions](https://github.com/pzfreo/build123d-mcp/blob/a86c963e6191477af06fdc4dd910e306a45cecf1/tests/test_diff_step_regressions.py) |
| **Specify Core** | Apache-2.0, default HEAD 2026-11-25. Rust STEP feature recognition, analytic diff and AP242 PMI read/write. Tests compare recognized faces and features with fixtures and check refusals on degraded input. The standalone 0.2.1 wheel recognized holes in all four nominal exports and a countersink on the chamfered export. It is a candidate for extending feature coverage without growing local recognition. Keep its recognition independent of acceptance thresholds and calibrate its datum, failure and feature identity behavior before adding an optional backend. [Python API](https://github.com/pzfreo/specify-core/blob/c023f85cd3b2e55f4cf33249ce487297550420fd/crates/specify-core-py/README.md) · [Feature tests](https://github.com/pzfreo/specify-core/blob/c023f85cd3b2e55f4cf33249ce487297550420fd/tests/features.rs) |
| **agentcad** | Apache-2.0, default HEAD 2026-11-25. CLI/MCP authoring workspace with inspection and source-frame STEP diff. Tests cover translated parts, overlapping compounds, kernel errors and explicit approximation fallback. Its exact/directional volume evidence and bounded fallback are useful when adding general comparison. The existing Workbench comparator suffices for this single-solid replay. AgentCAD's own OCP 7.8/build123d 0.10 pins conflict with the current Workbench runtime. [Diff CLI](https://github.com/jdilla1277/agentcad/blob/4d528ed42e7a7a846c05c40175927a73e2087127/src/agentcad/commands/diff.py) · [Solid comparison tests](https://github.com/jdilla1277/agentcad/blob/4d528ed42e7a7a846c05c40175927a73e2087127/tests/test_solid_compare.py) |
| **SOMA** | GPL-3.0, default HEAD 2026-11-22. Electron and CadQuery desktop environment for agent modeling. The Python measurement worker uses build-scoped subshape references and computes distances and axes. UI smoke tests cover stale picks and measure-after-rebuild behavior. Useful for future local visual evidence and stale-reference handling. The desktop runtime and GPL integration are out of scope for a headless independent contract. [Worker](https://github.com/Kai-Jungsthoefel/SOMA/blob/cf8e629ef0dc1c2c54ee3fb62d50a208aa938c27/python/soma/measure.py) · [Measurement tests](https://github.com/Kai-Jungsthoefel/SOMA/blob/cf8e629ef0dc1c2c54ee3fb62d50a208aa938c27/app/test/measure.mjs) |
| **CADGenBench** | Apache-2.0, default HEAD 2026-07-17. Generation/edit benchmark with a validity gate, ground-truth comparisons, shape/interface metrics, invalid-mesh tests and submit/replay tooling. Reuse its experiment structure and fixture discipline. Its alignment, scoring, Open3D and mesh stack solve benchmark evaluation. Per-contract world-coordinate tolerances use the existing B-rep checks and need no ground-truth STEP. [Evaluator](https://github.com/huggingface/cadgenbench/blob/33304cf771fc5639144b1df9611e347251052cf8/src/cadgenbench/eval/evaluate.py) · [Validity tests](https://github.com/huggingface/cadgenbench/blob/33304cf771fc5639144b1df9611e347251052cf8/tests/common/test_validity.py) |
| **CADGenBench build123d submission** | Apache-2.0, default HEAD 2026-10-21. Includes saved STEP artifacts, a baseline/treatment replay and a paired report with repeat coverage checks. Use its separation of saved artifacts from model calls to design a reproducible experiment. Keep submitted benchmark scores separate from Workbench's measured results. [Experiment and evidence](https://github.com/pzfreo/cadgenbench-build123d/tree/db724aa4c98a5d5985a1fc488b0bc67796434606/experiments/smevals-selfbench) |

## Scope chosen

Accept one self-contained STEP and a reviewed world-frame contract. Reuse
the current CAD runtime to inspect its geometry and keep failures tractable
for an agent. Run the two standalone authoring tools in separate
interpreters. Existing family checks and old evidence tooling
remain usable. For the next feature expansion, test Specify Core against
real vendor exports and adverse synthetic shapes. For assembly comparison,
study exact directional boolean evidence and preserve uncertainty when only
approximate comparisons complete.
