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

- **Protected repair region.** Two independent STEP imports feed one
  OCCT CellsBuilder partition. The prototype and tests showed a same-volume
  hole move at 95.553685 mm³ total directional change and 0 mm³ outside the
  approved repair box. A collateral Ø4 cut gave 100.530965 mm³ outside the
  box. The comparator uses valid solid cells, kernel alerts and volume
  balance checks. AgentCAD's tests demonstrated the value of directional
  cells and explicit kernel diagnostics. Workbench uses the existing OCP
  wheel and reports uncertainty on any alert.
  [Regression workflow](step-repair-regression.md) ·
  [AgentCAD partition tests](https://github.com/jdilla1277/agentcad/blob/4d528ed42e7a7a846c05c40175927a73e2087127/tests/test_solid_compare.py)

- **Assembly clearance.** A material witness selects each solid without
  instance names or ordering. The verifier uses OCCT minimum distance and
  checks occupied-volume overlap using the same partition as repair regression.
  build123d and FreeCAD both passed the 1 mm nominal gap against a 0.8 mm
  minimum. The 0.25 mm variant and touching shaft failed. Interference
  measured 19.733329 mm³, localized in world coordinates. Ambiguous witnesses
  and results within kernel resolution of the threshold stay `UNKNOWN`.
  FreeCAD's raw compound `Part` export exited without an artifact for this
  assembly. Document objects exported successfully through headless `Import`.
  [Example contract](../examples/step_acceptance/shaft_clearance.yaml) ·
  [OCCT distance](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/src/ModelingAlgorithms/TKTopAlgo/BRepExtrema/BRepExtrema_DistShapeShape.hxx)

- **Completely embedded assembly member.** Without the intended pocket, a
  2 mm cube insert is entirely inside the housing. Every interior insert
  witness also hits the housing and the original selector returns `UNKNOWN`.
  Explicit measured bounds plus the same witness establish the intended
  member and report 8 mm³ of interference, bounded by [4, 4, 4] to [6, 6, 6].
  With the pocket present, the measured clearance is 1 mm. Real build123d
  and FreeCAD STEP exports gave these results. Multiple matching boxes and
  measurements near the tolerance limit remain inconclusive. The
  build123d cases are replayed by `tests/test_step_assembly.py`.

- **Plane-angle context.** Removing the plane-angle assignment or replacing
  the underlying radian by steradian previously let both clevis and sensor
  block pass. OCCT used a default. The shape context gate now requires one
  supported plane-angle scale. Missing, conflicting, wrong-dimension and
  negative-scale cases fail before transfer. An explicit degree conversion
  passed, and FreeCAD's upstream `as1-ac-214.stp` degree fixture imported 18
  valid solids. A solid-angle assignment is outside this gate.
  [Degree fixture](https://github.com/FreeCAD/FreeCAD/blob/8861f26a7c0c2046716b21c5e8fce352bc4c6e8d/data/tests/Step/as1-ac-214.stp)

- **Hole center distance.** With overlapping search and position windows,
  two individual checks passed against a single physical bore. The new
  spacing check consumes their actual centers on one datum plane. It fails
  the shared bore at 0 mm and a shifted pair at 3.25 mm against a
  3 ± 0.05 mm requirement. Two separate 3 mm-spaced bores pass. The
  focused tests also check invalid references and unresolved prerequisites.

- **Offline backend regression.** Three original STEP exports are frozen
  for CI replay without installing authoring tools. The CadQuery split wall
  and FreeCAD counterbore pass. The FreeCAD moved bore fails position with
  preserved volume. The manifest binds the export bytes, source versions
  and expected check outcomes. Every replay independently re-imports the
  B-rep and remeasures it.
  [Replay instructions](../tests/fixtures/step_backend/README.md)

- **Conversion measure dimensions.** A genuine OCCT inch export continued
  to pass with inch declared as a square length, or with its 25.4 numeric
  factor labeled as a plane angle. OCCT applies the numeric factor without
  checking those declarations. Workbench now checks the seven declared
  exponents and the measure entity and value types before transfer. Both
  the original writer output and a generic measure explicitly typed as a
  length still pass. Degree conversions receive the same check.
  [OCCT conversion](https://github.com/Open-Cascade-SAS/OCCT/blob/4dbfdcc448c0b3e565488afcd626c84483172db9/src/DataExchange/TKDESTEP/STEPConstruct/STEPConstruct_UnitContext.cxx)

- **Conical drill tips.** build123d and headless FreeCAD exported a Ø6 mm
  cylindrical socket with a 6 mm straight depth and a 118° drill tip.
  The original cylindrical proof could only return `UNKNOWN`. An explicit
  tip requirement now checks the full circular joint, conical surface and
  apex. Both backends measured a 1.802582 mm conical depth and apex
  [10, 9, 4.197418] mm. A genuine 90° cutter fails by −28°. Truncated
  tips remain inconclusive, and a proven flat bottom fails the added tip
  requirement. The original contract behavior applies without the opt-in.
  [Example](../examples/step_acceptance/drilled_socket.yaml)

- **Split flat-bottom socket.** build123d and FreeCAD independently
  exported an equivalent flat-bottom blind bore with three cylindrical
  wall patches and two planar bottom patches. Area alone cannot prove a
  bottom. The verifier now requires a complete circular perimeter and a
  coplanar disk whose non-perimeter edges are all shared by cap faces. The
  first axial hit independently agrees with the cap. Both valid exports
  measure Ø6 × 5 mm. A smaller diameter and shallower socket fail their
  respective dimensions. A punctured bottom remains `UNKNOWN`.
  [Example](../examples/step_acceptance/split_blind_block.yaml)

- **Volume centroid.** An off-center pocket can move 10 mm with no
  change to the solid's envelope or 7,632 mm³ volume. The optional
  `center_of_volume` check makes this visible without a reference model:
  the X centroid shifts by −0.062893 mm against a 0.02 mm tolerance.
  build123d and headless FreeCAD both produced the passing nominal and
  failing shifted STEP. The focused suite passed 60 cases. A multi-solid
  centroid currently requires separate physical semantics.
  [Independent pocket contract](../examples/step_acceptance/key_pocket.yaml)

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

- **Paired trial grading.** Saved trial attempts can be evaluated with the
  same reviewed contract digest in both arms. A real moved-bore STEP
  changes an initially passing required check to `FAIL` while a missing
  export remains visible without a pass. The calibration also covers
  corrupt STEP and altered contract evidence. Live Agent model access
  remains blocked by the previously recorded HTTP 401.
  [Replay and reporting](step-acceptance-experiment.md#grade-saved-pairs)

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

- **Upper clearance bound.** A bushing widened from Ø10 to Ø12 mm around
  an unchanged Ø8 mm shaft passed its 0.8 mm minimum. An explicitly
  declared 1.2 mm maximum detects the excess +0.8 mm closest gap. The
  genuine nominal 1.0 mm and loose 2.0 mm gaps were reproduced in
  build123d and headless FreeCAD. A result at either limit stays
  inconclusive within kernel resolution.

## Current priorities

1. Generalize the assembly corpus to repeated and positioned components.
   Assembly identity and multi-solid repair regression need explicit
   semantics before they can be graded.
2. Evaluate permitted contact and clearance variation around actual
   assemblies. Keep positive-clearance requirements and zero-distance
   evidence compatible with existing contracts.
3. Replay reviewed bore features and spacing from the separate counterbore
   branch as the bore corpus grows.
   [Counterbore PR](https://github.com/Igzela/cad-codex-workbench/pull/23)

1. Run the paired Agent trial with locked first/final evidence when an
   authorized endpoint is usable.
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

### Blind bore opening side

A centered datum at [10, 9, 5] selected opposite Ø6 × 6 straight bores
with 118° tips in otherwise identical 24 × 20 × 10 mm blocks. The same
undirected contract passed all six build123d, CadQuery 2.7 and FreeCAD
1.0 exports. With the additional reviewed requirement
`opening_side: positive` on +Z, all three top openings passed and all
three bottom openings failed only the side check. No existing contract
was edited. The 85 focused tests include axis reversal, split flat
bottoms and unresolved punctured caps. Opening side cannot establish
access for a tool or fastener. Next test blocked approaches separately.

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

### Circular edge endpoint consistency

On parent 3b2fba3 the full suite passed 268 tests with one skip. Moving
a Ø4 bore rim circle's center sideways 20 mm still produced a valid
874.336294 mm³ block on native import, with and without pcurves. Checking
both declared endpoints using OCCT gp_Circ.Distance exposed 18.099751 mm
of residual at the seam. Center, radius and plane mutations all blocked
acceptance. The focused suite passed 84 tests and replay passed 26 STEP
files with 342 solids. No extra runtime dependency.

One seam vertex cannot constrain the whole circle. A tangential 1e-6 mm
translation of this radius-2 circle changes the radial distance there by
only about 2.5e-13 mm. Next test a complete ring against its declared
cylindrical support, including split arcs and oblique intersections.
Avoid treating every circle as a bore or every trim as a full ring.

### Closed ring support

A shifted center and smaller radius preserved the original seam vertex.
With pcurves present the transferred body was valid and measured
890.044257 mm³. The source circle missed its cylindrical support by
2 mm. A first four-point probe caught that case but missed a simultaneous
9e-8 mm shift along X and Y. The maximum radial deviation of 1.272792e-7
mm exceeds the declared 1e-7 mm. Both direct and surface-curve versions
now fail using analytic extrema for planes and parallel cylinders.
Oblique cylinders use only sampled evidence. Open arcs are never treated
as full circles. Focused suite 92 passed. All 26 replay files and 342
solids passed. Next prioritize regression fixtures for localized or
partial trims and report what source checks were applicable. A passing
import cannot certify arbitrary STEP declarations.

### Coverage before spline work

The optional shell_edge_endpoints requirement passed 23 of 26 replays.
bc-05 and both coolers returned UNSUPPORTED. The inventory found 4,447
straight edges, 7,542 circular and 47 unmeasured B-splines with knots.
Without that additional requirement all historical models still passed
integrity. The ellipse control reported two unmeasured edges. Removing
accuracy on the drilled block yielded UNKNOWN with all 15 unmeasured.
95 focused tests passed. Next investigate full-domain spline endpoint
witnesses using StepToGeom, without assuming every edge uses the whole
spline domain.

### Spline endpoint witnesses

OCCT StepToGeom.MakeCurve_s supplied the natural domain of all 47
previously unmeasured B-splines. The unchanged strict check passed 26/26
replays with 4,447 straight, 7,542 circular and 47 spline edges. A
quadratic extrusion passed in either consistent direction. Extending
the underlying parabola or reversing poles alone left 213.333333 mm³
unchanged but one edge unsupported. 96 focused tests passed.
Next investigate trimmed spline projection ambiguity and off-curve cases.
Keep positive endpoint evidence separate from proof of the full path.

### Locating incomplete endpoint evidence

On ea45850 the full suite passed 286 tests with one skip. A temporary
integration with the planar seat branch 0a43e5b passed 177 STEP tests.
Diagnostics now show the first unmeasured edge in source coordinates.
The focused suite passed 96 tests including missing accuracy, ellipse,
reversed poles and extended domain. On an open self-crossing spline,
OCCT projection of the crossing returned parameters 2.828427 and
12.957417 with distances below 3e-16. Taking a nearest parameter alone
would lose ambiguity. Keep projections diagnostic until ordered, unique
trim evidence can be established.

### Finite approach to a blind socket

With a 20 mm outward path and 2.5 mm minimum radius, build123d,
CadQuery and FreeCAD each exported a Ø6 socket below a cover joined
by a rib. All three cover variants passed socket dimensions alone.
The Ø2, Ø5 and Ø10 passages gave 1 mm FAIL, 2.5 mm UNKNOWN and 3 mm
PASS respectively in all three tools. Nearest points can be on opposite
sides of the same rim depending on STEP parameterization. Use the
distance for grading. The STEP suite passed 123 tests before adding a
rounded-end control. All 13 approach cases including that control passed.
Next consider automated replay of independent authoring tools for these
fixtures. This check does not model fixtures or machine motion.

Both optional authoring programs now share an example entry point and
write only to new directories. All six re-exported cases were checked
against the same reviewed contract and stored for offline CI replay.
19 approach tests passed with the ordinary Workbench interpreter.
Next test non-axial approach paths only if an engineering requirement
calls for them. The present distance test makes no claim about such paths.

## Planar seat branch based on assembly clearance

A replay of two 10 × 10 mm faces with a 1e-8 mm axial gap produced both
zero OCCT minimum distance and 100 mm² of common face. The new check reads
analytic plane locations independently and returns UNKNOWN for this gap.
For a 25 mm² minimum, real build123d and CadQuery 2.7 exports gave 30 mm²
PASS, 20 mm² FAIL, 1e-8 mm separation UNKNOWN and 3 mm³ interference FAIL.
A Ø2 through bore reduced 30 to 26.858407 mm². Raising the requirement in a
separate negative fixture to 28 mm² rejects the drilled support.
Run `python -m pytest -q tests/test_step_contact.py` for the build123d replay.
Next check split coplanar seats and near-coincident trim boundaries before
extending support. FreeCAD replay is recorded below.

### Split supports

Opt-in `coplanar_total` measured two 20 mm² feet as 40 mm². Lifting one
0.5 or 0.000001 mm left 20 mm². A 1e-8 mm lift remained UNKNOWN in
build123d and CadQuery exports. Subtracting a microscopic slice to generate
the defect erased it before export. Extruding the actual stepped outline
preserved the difference and exposed a false common area of 40 mm² from a
naive face union. Crossed split supports measured four patches totaling
16 mm². A lateral shift of 3e-7 mm yielded 100 instead of 99.999997 mm²
from OCCT, so a threshold of 99.999999 stays UNKNOWN under the area guard.
Next prioritize patch-level evidence for a missing foot in total-area
checks. A total alone cannot establish support at every intended location.

FreeCAD 1.0.0 headless replay also produced 40 PASS, 20 FAIL, 20 FAIL,
and UNKNOWN for lifts 0, 0.5, 1e-6 and 1e-8 mm. Direct compound export
exited without writing a file here. FreeCAD document features plus
`Import.export` preserved both members. The existing shaft example passed
after sharing that export path. [Reproduction](independent-step-acceptance.md#split-seat-replay)

### Missing foot localization

A single widened foot and two normal feet each supplied 40 mm². The
original total-area rule accepts both. With the optional two-point
requirement, the widened foot leaves [9, 2, 5] outside the second support.
The correct left location still passes. CadQuery and FreeCAD exports of
the lifted-foot series returned the same localized evidence and preserved
UNKNOWN at the 1e-8 mm lift. A point in a bore fails and a point at the
rim stays UNKNOWN. Next test nominal CAD seams in third-party exports
before attempting to resolve edge points. Do not infer pressure or minimum
pad area from a point.

### Trial regression history

The grader now retains observed regressions even when the final export
recovers. On a seeded eight-attempt sequence the first/final comparison
was empty. The history detected the mount passing at attempt 2 and failing
at 4, then passing at 6 and failing at 7. Attempt 3 lacked an export,
attempt 5 repeated the failure and attempt 8 recovered. All four grader
calibrations passed after syncing the latest import checks (81 baseline
focused tests passed before the new case). These are fixture results.
Authorized model access is still needed for live paired trials.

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

### Rotated counterbores

Rotating a known coaxial pair about Y by 15°, 30° and 90° yielded
UNKNOWN in build123d exports. The measured world-coordinate cross
products had residuals from 2.2e-16 to 8.9e-16 mm. OCCT BRep_Tool.Surface
with an output TopLoc_Location exposes the untransformed analytic axes.
When the placements are identical, testing their exact local coincidence
preserves the same requirement. In all other cases the original exact
world comparison remains. The pilot position, direction and shoulder
are still measured in world coordinates.

All six rotated build123d and CadQuery cases passed. The 0.001 and 0.4 mm
offset controls remained UNKNOWN. Direct FreeCAD 1.0 export flattened
the placements into rounded coordinates and all three remained UNKNOWN.
A single-feature document export retained an unrotated solid, so it
could not serve as a valid rotated control. No threshold was increased.
Investigate independent evidence for the relative axis offset before
grading rounded flattened axes.

## Integrated replay

This trial combines review heads #20 through #32. The acceptance tree through #31 with the original
counterbore branch was extended with the #32 directory changes and then
the exact shared-placement proof in #23. The latter change is restricted
to the counterbore evaluator, tests and documentation. Manual integration
preserved both selector sets, drill-tip and counterbore inventories,
common datum relations, centroid checks, assembly checks and example CLIs.

[Alignment stop trial](../examples/step_acceptance/stop_trial/README.md)
ran on build123d 0.13.0, CadQuery 2.7.0 and FreeCAD 1.0.0. All three
nominal exports passed, with zero observed symmetric difference between
tools. The shifted and reversed variants all failed as specified.
Differences measured 14.398500 and 226.194671 mm³ respectively.
These are controlled geometry exports. There are no live Agent metrics.

The frozen exports run in tests/test_stop_trial.py. Next isolate
flattened FreeCAD placement rounding and ambiguous trimmed spline
projections. Keep these cases unresolved until stronger evidence exists.
Native SolidWorks still requires a separate Windows session.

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

### Near-concentric members

A 0.0005 mm exchange of center positions between a 4 mm radius pin
and a 5 to 10 mm radius sleeve (both 10 mm long) confused nearest-center
matching. Both export orders failed with 2858.849315 mm³. The absolute
volume difference is a lower bound on symmetric difference. Prefer
candidates within the existing 0.5 mm³ limit before sorting by center.
The maximum measured result is now 0.3 mm³ in either order. A 0.005 mm
pin displacement still fails. All five directory tests passed. Matching
remains greedy among feasible candidates.

### Directory Boolean resolution

The 3000 × 3000 × 5 mm plate translated by 0.0000001 mm along Z
has an analytic difference of 1.8 mm³. OCCT returned the original
volume as common and the directory check incorrectly passed. Reuse
the single-part regression's optimal-bounds contradiction check.
At 0, 5e-8, 1e-7 and 5e-7 mm the observed verdicts were PASS, UNKNOWN,
UNKNOWN and FAIL (9 mm³). Both UNKNOWN reports locate the Z extrema
and leave the difference null. Directory and regression tests passed
(17 tests). Next examine internal changes with unchanged outer bounds.

### Interior motion at Boolean resolution

A radius 1000 mm through bore in 3000 mm stock shifted 1e-7 mm
laterally leaves the stock bounds unchanged. The symmetric difference
is approximately 1.2 mm³ (4 × radius × depth × shift). Both comparisons
reported zero and passed a 0.5 mm³ limit. The shared check now compares
optimal bounds of the combined analytic cylindrical faces after a zero
result. Both report UNKNOWN and locate both X extrema. Splitting a
cylinder across faces still passes. An allowed region spanning the
whole bore passes. A region with identical X projection but disjoint Y
also passed previously and now reports UNKNOWN. Thirteen single-part
regression tests passed including the directory reproduction.

This check cannot see motion hidden by other cylinders or resolve
flattened spline-only walls. Next investigate independent distance
witnesses for protected subregions. Keep Boolean results separate
from the independent evidence and preserve the original volume limits.

### Missing thin partition cell

At a 5e-7 mm bore offset the same model had a different failure mode.
The difference should be approximately 6 mm³. CellsBuilder reported
only 3.0000003 mm³ removed and nothing added, passing a 4 mm³ limit.
A relative check on each 17.6 billion mm³ stock volume could miss this.
The additional signed balance compares added minus removed against
the measured change of stock volume. Keep the previous balance tests
and scale the added check by cell volume with a 64 ULP cancellation
allowance on input volumes. An inconsistency now yields UNKNOWN with
the conflicting measurements. Assembly, contact, regression and
alignment stop tests passed (75). This cannot detect equal losses on
both sides. Next investigate independent local distance witnesses.
