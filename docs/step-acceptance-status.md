# STEP acceptance research status

## Baseline

PR #20 starts from `96a66c0`. Its standalone CLI grades imported STEP using
a separate YAML contract. Baseline proof includes four exports authored with
build123d and CadQuery, legacy acceptance, and seeded defective geometry.
The structured-family source fingerprint stays separate from this verifier.
[PR #20](https://github.com/Igzela/cad-codex-workbench/pull/20) ·
[Baseline evidence](independent-step-results.md)

## Reproduced and corrected

- **Length-unit ambiguity.** Removing the length assignment from the genuine
  clevis STEP left the original contract at `PASS`. OCCT defaulted to a unit
  scale of 1. `FileUnits` summarizes roots, returns an empty name for the
  missing length assignment, and can hide multiple assignments in one
  context. The verifier now checks each shape representation's parsed unit
  context and requires one supported positive length conversion before
  transfer. A malformed assembly child also blocks acceptance. A rewritten
  inch test now uses a STEP with an actual `CONVERSION_BASED_UNIT('INCH',…)`
  entity. The original inch test exported millimetres after converting
  authoring units. The focused suite passed 34 cases. All 13 legacy STEP
  outputs and 316 solids passed import and integrity under the new rule.
  [OCCT reader](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/src/DataExchange/TKDESTEP/STEPControl/STEPControl_Reader.cxx) ·
  [OCCT unit conversion](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/src/DataExchange/TKDESTEP/STEPConstruct/STEPConstruct_UnitContext.cxx)

- **Bore length and end locations.** A short flat-bottom socket at 9 mm
  satisfied its original diameter, axis and position checks. Adding a
  12 ± 0.05 mm axial-length requirement correctly rejects it, reports
  a −3 mm deviation, and locates the opening and bottom. The 12 mm
  reference passes. Existing contracts continue to use their original
  constraints. The focused suite passed 42 tests, including reversed
  datum direction and an unresolved lip which supplies no length evidence.

- **Split through wall.** A valid block exported as three cylindrical patches
  previously reported three ambiguous candidates. The verifier now groups
  only topologically adjacent walls with the same measured cylinder and
  checks the two planar rings, their full angular coverage, total wall area,
  and the original solid's clear axis. Both build123d 0.13.0 and CadQuery
  2.7.0 passed the same Ø6 × 8 mm contract with three wall faces. Their
  symmetric difference measured 0 mm³. The Ø5 variant fails and a stepped
  or interrupted rim stays `UNKNOWN`. The focused suite passed 46 tests.
  OCCT same-domain healing uses merge tolerances, so the recognizer
  verifies the unmodified input directly. Split blind walls remain unresolved.
  [Example contract](../examples/step_acceptance/split_block.yaml) ·
  [OCCT merging](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/src/ModelingAlgorithms/TKShHealing/ShapeUpgrade/ShapeUpgrade_UnifySameDomain.hxx)

- **Third authoring backend.** FreeCAD 1.0.0 on Debian, using the headless
  `Part` API and OCCT 7.8.1, exported the same three parts. All FreeCAD
  outputs passed their contracts. The split wall retained three patches.
  The real `--move-mount` export failed position at +1 mm and passed volume.
  The three-way replay passed 51 nominal checks on nine STEP files.
  Whole-model material comparison against build123d measured 0 mm³ for
  each FreeCAD nominal export. The FreeCAD process stays optional and
  outside the verification environment.
  [Replay evidence](acceptance-evidence/step-backend-replay.json) ·
  [FreeCAD export source](https://github.com/FreeCAD/FreeCAD/blob/8861f26a7c0c2046716b21c5e8fce352bc4c6e8d/src/Mod/Part/App/TopoShapePyImp.cpp)

- **Plane-angle context.** Removing the plane-angle assignment or replacing
  the underlying radian by steradian previously let both clevis and sensor
  block pass. OCCT used a default. The shape context gate now requires one
  supported plane-angle scale. Missing, conflicting, wrong-dimension and
  negative-scale cases fail before transfer. An explicit degree conversion
  passed, and FreeCAD's upstream `as1-ac-214.stp` degree fixture imported 18
  valid solids. A solid-angle assignment is outside this gate.
  [Degree fixture](https://github.com/FreeCAD/FreeCAD/blob/8861f26a7c0c2046716b21c5e8fce352bc4c6e8d/data/tests/Step/as1-ac-214.stp)

- **Conversion measure dimensions.** A genuine OCCT inch export continued
  to pass with inch declared as a square length, or with its 25.4 numeric
  factor labeled as a plane angle. OCCT applies the numeric factor without
  checking those declarations. Workbench now checks the seven declared
  exponents and the measure entity and value types before transfer. Both
  the original writer output and a generic measure explicitly typed as a
  length still pass. Degree conversions receive the same check.
  [OCCT conversion](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/src/DataExchange/TKDESTEP/STEPConstruct/STEPConstruct_UnitContext.cxx)

- **Silent shell repair.** Default OCCT transfer reoriented an inside-out
  solid, turned an exterior void into another positive solid, and returned
  an apparently valid solid for reversed or nested-wrong-way cavities.
  The verifier now disables shell reorientation in its reader and grades
  BRepCheck and signed volume independently. A legitimate closed cavity
  remains a single valid positive-volume solid. Replayed 13 legacy STEP
  files (316 solids), nine nominal exports from three tools, and the
  18-solid FreeCAD AP214 fixture successfully.
  [OCCT solid orientation](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/src/ModelingAlgorithms/TKShHealing/ShapeFix/ShapeFix_Solid.cxx)

- **Unit error location.** The pinned OCP build reported context 0 even
  for a real malformed shape context. The unit gate now identifies the
  parsed shape representation by its reader index.

- **Repeated shell face reference.** A genuine cavity STEP with an extra
  copy of a declared face kept its valid-looking B-rep and original 936 mm³
  volume. The translator corrected the shell and only issued warnings.
  The verifier now checks parsed closed-shell face references before
  transfer. Both outer and cavity duplicates block grading. Disabling
  shell reorientation on its own did not expose this repair. Single-face,
  empty and incomplete shells already failed the integrity gate.

- **Shell edge directions.** Flipping one declared edge orientation or
  face-bound orientation in the valid cavity left the post-transfer
  result apparently valid at 936 mm³. Disabling OCCT's broader
  `FixShellMode` rejected 14 of 26 previously accepted fixtures,
  including cooler, FreeCAD socket and AP214 exports. The narrow
  source-declaration check keeps ordinary transfer enabled. It flags
  invalid loop connectivity or edge-use orientation with the shell's
  reader index. An exploratory corpus of 22 genuine controls had
  consistent loops and incidence. The two edited artifacts failed the
  applicable source checks.

## Current priorities

1. Make first and final trial evidence easier to grade with the locked
   contract. Run paired Agent trials when an authorized endpoint is usable.
2. Use assemblies with repeated and touching members to study stronger
   placement and identity semantics. Keep overlap, signed gap and
   manufactured fit as separately evidenced requirements.
3. Expand the replay corpus with fixtures that exercise limited internal
   changes, interrupted bores and wire/face import behavior.

Related branch review covers [protected-region comparisons](https://github.com/Igzela/cad-codex-workbench/pull/21),
[assembly clearance](https://github.com/Igzela/cad-codex-workbench/pull/22),
[counterbores and offline replay](https://github.com/Igzela/cad-codex-workbench/pull/23),
[legacy drawing integrity](https://github.com/Igzela/cad-codex-workbench/pull/24),
[single-solid centroid](https://github.com/Igzela/cad-codex-workbench/pull/25),
and [drilled and split blind sockets](https://github.com/Igzela/cad-codex-workbench/pull/26).

Use `python -m pytest -q tests/test_step_acceptance.py` for focused replay and
`python scripts/accept_linux.py --output <fresh-directory>` for the existing
Linux pipeline and full tests. The paired Agent trial needs authorized model
access. The recorded HTTP 401 still blocks it. Real Windows/SolidWorks execution
needs its own evidence.
[Agent trial protocol](step-acceptance-experiment.md)

## Straight edge orientation

On `197190e` the Linux runner completed 14 requirements and 256 tests
with one skip. Flipping only EDGE_CURVE.same_sense on a two-member STEP
still gave two valid 500 mm³ bodies. The preflight now rejects a straight
edge whose endpoint progression contradicts that flag, including a LINE
inside SURFACE_CURVE. A reversed parameterization with both direction and
flag changed preserves 1000 mm³ and passes. The focused suite passed 68
tests. All 13 historical STEP plus nine CadQuery and four FreeCAD assembly
exports passed import and integrity (342 solids across 26 files).
Investigate off-line endpoints against the representation uncertainty
before adding a residual threshold. This sign test covers no curved edges.
The [assembly seat work](https://github.com/Igzela/cad-codex-workbench/pull/28)
has separate replay evidence for microscopic gaps and lifted feet.

### Point-to-line residuals

The straight-edge sense check alone accepted a LINE translated sideways
by 20 mm under a 1e-7 mm length uncertainty. Native transfer produced a
valid 1000 mm³ cube. The reader now uses OCCT gp_Lin.Distance on both
endpoints before transfer, matched to the representation of each manifold
solid and cavity. A 5e-8 mm offset passed. A corrupt child under a looser
parent and a corrupt cavity both blocked all contract measurements.
72 focused tests passed. Import replay passed all 26 files and 342 solids.
The distance guard currently needs the same length-unit reference and
an explicit uncertainty. Next assess mixed-unit uncertainty and circular
edge residuals using genuine exports. Do not apply arbitrary absolute
thresholds across different named units.

### Mixed length units

On a real OCCT inch export with the uncertainty rewritten equivalently
as 1e-7 mm, the same-unit-only guard missed even a one-inch LINE shift.
Using STEPConstruct_UnitContext gives 25.4 and 1 mm per unit and a native
limit of 3.93700787402e-9 inch. A 1e-9 inch offset passed. Offsets of
1e-8 and 1 inch were rejected, as were negative distance accuracy,
radian units and angle-typed length values. Focused replay passed 78 tests
and all 342 solids across 26 files. Missing uncertainty, non-manifold
representations and curved-edge distances still need separate evidence.

### Directory evidence integrity

The historical directory comparison returned PASS and 0 mm³ for a pair
of sheet-only STEP files and also for a valid cube with an added loose
sheet. Sampling solids alone discarded those defects. The script now
uses the independent STEP integrity gate before pairing. The real-file
regression reports FAIL and UNSUPPORTED respectively. Missing and
corrupt candidates remain EXECUTION_ERROR rows, and unavailable volume
differences are null. A translated 10 mm cube still fails at 200 mm³.
Next investigate equal-center matching for reversed assembly order.

### Concentric directory comparison

Reversing the member order of a concentric Ø8 pin and Ø10/20 sleeve
produced a false 2858.849315 mm³ difference with nearest-center matching.
The legacy directory helper now breaks equal-center ties by envelope
size then volume, and still measures each matched pair by intersection.
The reversed pair passes. Reducing the pin to Ø7 produces a measured
117.809725 mm³ difference and fails. Both regression tests passed.
This is a baseline-file comparison. Extra candidate files are ignored.
Matching remains greedy. Identical centers, extents and volumes can still
leave multiple possible pairings, so inspect those cases individually.

### Identical envelopes and volumes

Two disjoint corner protectors 8 mm apart have the same envelope and
28 mm³ of material each. Reversing their export order at X = 14 mm
reproduced a 56 mm³ false difference even after the volume tie-break.
The helper now compares occupied volume for equally ranked candidates.
Volume difference is only a lower bound to avoid redundant intersections.
Every candidate can be consumed once. Three directory tests passed,
including a duplicate corner in place of its mate which still fails by
56 mm³. Matching remains greedy for nonidentical envelopes and cannot
certify persistent product identity or BOM membership.

### Delivery file inventory

A baseline with one unchanged STEP and a candidate also containing
spare.step and unplanned.STP previously exited zero. Default mode remains
a subset replay, with both STEP extensions now recognized on both sides.
Use --exact-inventory to require a complete top-level delivery. The same
trial returned 1 with two localized failures and an unchanged PASS.
Four directory tests passed, including an empty strict baseline
(NOT_TESTED) and missing directory (EXECUTION_ERROR). The name check
does not inspect subdirectories or infer BOM identity. Next evaluate
ambiguous spatial matches before changing the greedy assignment.
