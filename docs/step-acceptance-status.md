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
