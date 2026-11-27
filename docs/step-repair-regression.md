# Protect geometry outside a STEP repair

Use a reviewed reference STEP and a separately exported candidate. Grade the
candidate against its independent design contract as well as the regression
budget. The design contract covers the intended change. The regression
compares protected occupied material in the original STEP world frame.

```bash
python scripts/compare_step.py reference.step candidate.step \
  --volume-tolerance-mm3 0.02 \
  --allowed-box 1 14 -1 9 23 9 > regression.json
```

The six box numbers are minimum XYZ followed by maximum XYZ in millimetres.
They define an axis-aligned region where changes are permitted. Omit the
box for a whole-model equivalence check. The explicit volume tolerance
applies to the **sum** of added and removed material in the graded scope.
A translated hole can exceed the budget with zero net volume change.

Both STEP files are re-imported, including their length and plane-angle unit contexts and
solid integrity checks. The comparison partitions the actual solids into
shared, reference-only and candidate-only material in the same coordinate
frame. When a box is supplied, it participates in the same partition, so a
change crossing a box face is clipped. The report includes directional
volumes and bounding boxes for whole-model and protected changes. Hashes
identify the exact inputs.

The OCCT calculation uses its intrinsic B-rep tolerances. For a comparison
to be conclusive, the partition must have no kernel alerts, the selected
solid cells must be valid, and the shared and directional volumes must
reconcile. Measurements from approximate meshes and voxel grids are outside
this workflow. The CLI returns `0` for `PASS`, `1` for a measured failure or
inconclusive result, and `2` for execution errors. A kernel alert or a
non-conserving partition yields `UNKNOWN`. Multi-solid inputs yield
`UNSUPPORTED`.

The input bounds provide a separate consistency check. If the partition
measures zero in the graded scope but a B-rep extremum moved there,
`zero_partition_with_changed_extrema` returns `UNKNOWN`. The report gives
the affected axes and measured deviations. The extrema check ignores
differences of at most 1e-9 mm or eight floating-point units in the last
place, whichever is larger. A 10 mm cube translated by 2e-7 mm exposed this
case in a real STEP replay. The unchanged envelope of an internal edit
cannot provide this evidence, and a zero volume budget still uses native
B-rep resolution.

This check covers material occupation. Boundary-only topology, metadata,
surface finish, requirements inside the permitted box, and manufacturing
properties require their own evidence. A passing scoped comparison records
how much material changed outside the box, regardless of how much changed
inside it.

## Reproduce a moved bore

```bash
python examples/step_acceptance/build123d_models.py clevis outputs/reference.step
python examples/step_acceptance/build123d_models.py clevis outputs/moved.step --variant wrong-position
python scripts/compare_step.py outputs/reference.step outputs/moved.step --volume-tolerance-mm3 0.02
python scripts/compare_step.py outputs/reference.step outputs/moved.step --volume-tolerance-mm3 0.02 \
  --allowed-box 1 14 -1 9 23 9
python -m pytest -q tests/test_step_regression.py
```

The full comparison measures 47.776843 mm³ added and 47.776843 mm³ removed
and fails. The scoped comparison passes with zero change outside the repair
box. A second generated case also cuts a Ø4 hole centered at (55, 18) mm,
outside that box. It fails the scoped comparison with 100.530965 mm³ of
removed material and a measured bounding box from (53, 16, 0) to
(57, 20, 8) mm. Another fixture verifies that an edit crossing a box
boundary counts only the outside portion.
[Regression tests](../tests/test_step_regression.py)
