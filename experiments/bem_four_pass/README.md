# Four-pass triangular tube bundle experiment

Scope: an isolated bundle generator and STEP round-trip test. No changes to
the existing two-pass cooler, source fingerprints, CI, or requirement compiler.
This is a geometric candidate, not a pressure-vessel design or shop drawing.

## Run from repository root

Use the same Python 3.12 environment and requirements.txt as the CAD workflow.
Run on an isolated checkout. The output directory must not already exist.

    python -m pytest -q tests/test_bem_four_pass.py
    python -m experiments.bem_four_pass.model --out outputs/bem_four_pass
    python -m pytest -q

The first command includes a 12-tube, two-baffle real STEP round trip and
two deliberate post-import defects. The second uses candidate.yaml and
writes candidate.step, candidate.csv and check.json only after re-import.
Expect 418 named products (392 tubes, 2 sheets, 24 alternating baffles).
Treat any failed test or missing full-size evidence as unresolved.

## Design decisions

Coordinates are global in mm, tube axis +Z. One triangular lattice is mirrored
across both axes. Equal squared radii are sorted by integer row and column.
P1 through P4 run upper left, lower left, lower right, upper right in XY.
Addresses encode pass and lattice column/row, not an unstable CAD face index.
The same addresses locate both sheets and the tubes. A baffle only receives
holes on its retained side. The layout reserves both cut lines and rejects
insufficient capacity instead of quietly changing the pitch or clearances.

The sample uses OD 25, wall 2.5, length 4500, pitch 32, a 940 x 40 disc at
each end and 794 x 6 baffles on 180 centres. Assumptions: sheet and baffle
bores 25.5, cross lane width 24, lane and cut clearance 2, rim web 10,
centred baffle stack, flush tube ends. Treat 772 as an upper envelope.
Predicted tube envelope is 763.084 mm. These are not the archived coordinates.
No claim that the result is interchangeable with an existing tubesheet.

The two axes reserve space only. No channel divisions, return paths, tie rods,
grooves, fastener holes, seals, shell, heads, supports or welds are modeled.
Pass IDs do not establish flow connectivity. Geometry checks cover labels,
solid validity, volumes, full-length cylindrical axes, cut orientation and
site spacing. No exhaustive solid clash scan, process or strength validation.
The STEP reader expects the pinned exporter to retain named children and hole
cylinders. Unexpected face splitting fails closed. Tolerance is 0.02 mm for
readback, not a manufacturing tolerance.

## Method references

Independent implementation. No upstream code or additional dependencies.
Named mating references inspired by the connector resolver in
https://github.com/n3r/AgentCAD/blob/main/agentcad/kernel/_mates_resolver.py
Mutation checks for observable geometric defects inspired by
https://github.com/dimitrismallis/CADTestBench/blob/a165711e35fc9f4f72e6bf50180b34c2cd2c016d/src/cadtests/generator.py
