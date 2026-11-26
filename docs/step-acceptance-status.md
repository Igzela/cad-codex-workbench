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

## Current priorities

1. Prove when several co-cylindrical faces form one intact wall. An exported
   fused block with a split Ø6 wall measured the same volume as the plain
   reference but produced three unresolved candidates. Keep close or
   intersecting bores and incomplete walls inconclusive without stronger evidence.
2. Protect unmodified geometry during repair using directional B-rep
   comparisons, starting with a single solid and explicit world-frame scope.
   Study the exact operation diagnostics before accepting empty results.

Use `python -m pytest -q tests/test_step_acceptance.py` for focused replay and
`python scripts/accept_linux.py --output <fresh-directory>` for the existing
Linux pipeline and full tests. The paired Agent trial needs authorized model
access. The recorded HTTP 401 still blocks it. FreeCAD authoring and real
Windows/SolidWorks execution need their own evidence.
[Agent trial protocol](step-acceptance-experiment.md)
