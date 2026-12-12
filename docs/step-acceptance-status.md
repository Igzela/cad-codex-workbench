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
