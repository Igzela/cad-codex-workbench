# 3D Geometry, HLR Sectioning & Dual-Converter QA Integration Blueprint

> Clean-room engineering synthesis for `cad-codex-workbench` (stack: `build123d` / `OCP` + `ezdxf` + `shapely` + `pytest`).

## 1. Clean-Room & Licensing Boundary
- Reference inspiration (`wyhqyhyyzyq/step-three-view-toolkit`) has **no root `LICENSE` file**; all code integrated into `cad-codex-workbench` must be written clean-room from first principles (no verbatim code or prose copying).
- Two upstream SLDPRT converters are permissively licensed (**Apache-2.0**, with `LICENSE` + `NOTICE` preserved):
  - `blussyya/solidworks-converters` (`0.5.0`, Node.js 18+ pure-JS Parasolid/B-Rep/STEP converter)
  - `BlinkingSun/sldprt2step` (Python 3.12 independent converter)
- Three upstream drafting/CAD skill references are **MIT** (`autocad-automation`, `mechanical-drafting-gbt`, `mechanical-engineering-skills`).

## 2. High-Leverage 3D & HLR Upgrades for `cad-codex-workbench` (Requires Local `OCP` / `build123d`)

### 2.1 Rear Half-Space HLR for Section Views (Closing Holes & Intersecting Bores)
- **Problem**: Intersecting a 3D solid with a planar cut face (`BRepAlgoAPI_Common(shape, plane_face)`) only recovers cut material loops and misses visible edges behind the cutting plane (e.g., through-hole back edges, tube-to-tubesheet intersections, nozzle-to-shell bores in `kerosene_cooler.py`).
- **Clean-Room Design**:
  1. Construct a rear half-space box behind the cutting plane (`size = 4 * max_view_diag`) and intersect via `BRepAlgoAPI_Common(shape, rear_box)`.
  2. Run exact `HLRBRep_Algo` (`VCompound()` + `OutLineVCompound()`) on the retained solid.
  3. Subtract only collinear spans already covered by the cut-plane boundary lines (`TOL = 1e-6 mm`) and skip duplicate circles/arcs. Emit remaining visible lines/curves on the `SECTION` layer so hole openings stay closed and intersecting bores preserve exact 3D intersection curves.

### 2.2 Adaptive Deflection + OCCT-Area-Guarded Hatching
- **Problem**: Fixed tessellation deflection can produce self-intersecting DXF `HATCH` boundaries on small fillets, curved shells, or baffles.
- **Clean-Room Design**:
  1. Walk `OuterWire_s` and inner wires via `BRepTools_WireExplorer`, rejecting degenerate/off-plane edges (`> 1e-5 mm`).
  2. Sample curved edges with `GCPnts_QuasiUniformDeflection` starting at `0.0015 mm` and adaptively refine (`/5`, `/25`, `/125`) until `shapely.Polygon(outer, holes).is_valid` AND polygon area matches `BRepGProp.SurfaceProperties_s` within `rel_tol = 1e-4`.
  3. Re-read saved DXF `HATCH` entities via `ezdxf.readfile` to verify outer/inner loop flags (`1` / `0`) and area fidelity.

### 2.3 Exact HLR Curve Cleanup & Headless Worker Isolation
- **Degree-1 BSpline promotion**: Promote non-periodic degree-1 BSplines to real `LINE`s only when all poles are collinear and monotonic (`1e-7 mm`).
- **Curve extrema accuracy**: Insert analytic stationary knots for rotated ellipses and run bracketed extrema refinement so bounding boxes are never understated on angled cylinders/tubes.
- **Seam-safe arc joining**: Merge split visible arcs sharing center & radius (`1e-7`) only by shifting the seam to a real start angle and walking sequentially to confirm exact `360°` coverage with zero gaps/overlaps (never sum sweep angles naively).
- **Multi-core HLR trap**: Do not pickle/serialize intermediate OCCT shapes across workers (can perturb HLR coordinates); reload STEP from disk in spawned workers and verify SHA-256 integrity.
- **Helical-face HLR guard**: Replace modelled external threads with smooth crest cylinders on an isolated *display* solid (keeping mass/volume measurements on the original solid) to prevent HLR runtime blowups.

### 2.4 STEP Ingestion Stray-Geometry & Multi-Solid Gate
- **Stray-geometry isolation**: On single-solid STEP imports (`len(solids) == 1`), count unowned topology with `TopExp_Explorer(shape, kind, avoid)` (`FACE` avoiding `SOLID`, `EDGE` avoiding `FACE`, `VERTEX` avoiding `EDGE`). If `extra_faces == 0`, isolate `solids[0]` so stray construction wires/points do not corrupt overall dimensions or datums.
- **Closed-shell & two-aspect volume gate**: Assert `BRepCheck_Analyzer(shape).IsValid()`, `all(BRep_Tool.IsClosed_s(shell))`, finite positive volume at `1e-10` vs. `1e-7` convergence, and pairwise `BRepExtrema_DistShapeShape > 1e-6 mm` on multi-solid assemblies (reporting interference volume via `BRepAlgoAPI_Common` when violated).

### 2.5 Dual-Converter SLDPRT Verification Architecture (Optional Future Intake)
- If `cad-codex-workbench` ever ingests vendor `.SLDPRT` files offline without SolidWorks:
  1. Run both Apache-2.0 upstream converters (`solidworks-converters` via Node.js 18+ and `sldprt2step` via Python) in memory/time-bounded subprocesses (`2 GiB` / `120 s`).
  2. Reject multi-configuration files, hidden/scaled bodies, or non-zero curve/surface fitting errors.
  3. Cross-check both STEP outputs in OCCT: identical solid count, volume/area within `rel_tol = 1e-10`, centroid/bbox/bore/slot features within `1e-6 mm`, and empty two-sided `BRepAlgoAPI_Cut` after direct rigid alignment (no reflection/scaling). Fail closed with diagnostic JSON on any discrepancy.

## 3. Distilled GB/T Drafting Rules Mapped to `cad-codex-workbench`
- **Line Groups (GB/T 14665-2012)**: Group 4 (`0.7 / 0.35 mm`) or Group 5 (`0.5 / 0.25 mm`), strict `2:1` ratio; centerlines extend `3–5 mm` past contours and fall back to thin solid when `< 8 mm`.
- **Standard Scales (GB/T 14690-1993)**: Enforce standard ratios only (`1:1`, `1:2`, `1:5`, `2:1`, `5:1`, allowed `1:1.5`, `1:2.5`, `1:3`, `1:4`, `1:6`); ban arbitrary ratios.
- **Zero-Line-Crossing (GB/T 4458.4-2003 §4.3.4)**: Dimension text must never be crossed by any line; angular text is always horizontal; `C` chamfer symbol is strictly for `45°` only; avoid linear text in the `0°–30°` vertical-left zone.
- **No Closed Depth Chains**: Never over-constrain stepped/counterbored hole depths with redundant total + all sub-depths.
- **True B-Rep Intersections**: Never fake orthogonal intersecting cylinder curves (`R ≠ r` projects to a hyperbola) with arbitrary `ELLIPSE` primitives.
