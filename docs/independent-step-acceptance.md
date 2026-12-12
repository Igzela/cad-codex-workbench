# Independent STEP acceptance

`python scripts/verify_step.py contract.yaml candidate.step` writes one JSON
document to stdout. Native STEP diagnostics go to stderr. Both inputs are
read-only. Exit codes are `0` for `PASS`, `1` for a failed or inconclusive
acceptance, and `2` for `EXECUTION_ERROR`.

## Contract version 1

```yaml
version: 1
artifact: {format: step, units: mm, frame: step_world}
checks:
  - {id: body, type: solid_count, expected: 1}
  - {id: valid, type: solid_validity}
  - id: envelope
    type: bounding_box
    min_mm: [0, 0, 0]
    max_mm: [60, 36, 30]
    tolerance_mm: 0.05
  - {id: material, type: volume, expected_mm3: 29877.168267505618, tolerance_mm3: 0.1}
  - id: front_pin_bore
    type: cylindrical_hole
    kind: through
    position_mm: [30, 4, 20]
    axis: [0, 1, 0]
    diameter_mm: 10
    diameter_tolerance_mm: 0.05
    position_tolerance_mm: 0.05
    angle_tolerance_deg: 0.1
    search_radius_mm: 6
```

The CLI supplies the artifact path so a reviewed contract can grade multiple
exports. STEP coordinates and placements define `step_world`. OCCT converts
declared STEP lengths to millimetres. Each shape context, including assembly
children, needs exactly one supported length unit and one plane-angle unit.
Missing, conflicting or dimensionally invalid assignments block transfer.
Conversion-based units must also carry matching dimensional exponents and
a matching length or plane-angle measure for the conversion value.
Unit errors give the reader's shape-representation index, which identifies
the parsed representation whose unit context failed.
Supported assignments include metres, radians and positive conversion units
such as inch and degree based on the corresponding SI units. Each check needs a unique `id` and a
`type`. Checks are required by default. Use `required: false` for an
informational check. A contract needs at least one required check. Known
check types reject unrecognized fields and non-finite numbers.

| Check | Measurement |
| --- | --- |
| `solid_count` | Count imported solid instances. Expected count is a positive integer. |
| `solid_validity` | B-rep validity, positive signed volume for every solid, and absence of loose non-solid topology. This integrity gate applies to every contract. |
| `bounding_box` | Minimum and maximum corners of the optimal world-axis-aligned B-rep box. The absolute tolerance applies to each coordinate. |
| `volume` | Sum of solid volumes in mm³. Assemblies with overlapping solids can sum overlapping material twice. |
| `solid_clearance` | Minimum geometric gap between two solids selected by world-coordinate interior points and optional B-rep bounds. |
| `cylindrical_hole` | Axis at the supplied datum plane, angular alignment, diameter, and `through` or `blind` topology in a single solid. |

The reader leaves OCCT's shell reorientation disabled during transfer. An
inside-out solid or a void outside its declared exterior must be visible
to the integrity gate. A successful transfer still uses OCCT's normal
geometric translation of faces, edges and wires.

### Bore selection and evidence

`position_mm` and the unit vector `axis` define a plane through the expected
bore center, perpendicular to that vector. Place the datum on an opening or
within the straight cylindrical region you intend to measure. For coaxial
holes in different walls, use one plane per wall. The axis is undirected.
Position error is the in-plane distance from the expected center to the
intersection of the measured axis and the datum plane. The angle is the
smaller angle between the two axes.

The verifier searches for inward analytic cylindrical walls crossing that
plane within `search_radius_mm`. It measures a unique candidate before
comparing diameter, position, angle, or kind. The search radius controls
selection. The position tolerance controls acceptance. Allow enough search
room to diagnose likely misplacements while excluding neighboring holes.
Multiple candidates produce `UNKNOWN`.

A supported wall wraps fully around its axis. A through bore has two planar
open rims and a clear axial line through the solid. Connected analytic
patches of the same cylinder can form one through wall when their area and
both rings prove full coverage. The verifier checks the arcs for gaps and
overlap and measures the original imported geometry. `wall_face_count`
reports the number of contributing faces. A blind bore has a planar open rim and flat circular bottom. The
first axial boundary in the drilling direction must be that bottom. A
convex external cylinder is excluded. A nearby incomplete cylinder, including
a cylinder with an oblique mouth, can yield `UNKNOWN`. Counterbores and
chamfers at the measured opening are unresolved. Split blind sockets, spline cylinders,
drill-tip bottoms, intersecting bores, and complex exit geometry have limited
coverage. The topology recognizer uses its own 1e-6 mm numerical epsilon. Acceptance
compares measured checks against the contract tolerances. A resolved bore
reports its axial length and the world coordinates of both ends, ordered
along the contract axis. The end roles identify openings and flat bottoms.

Supply both `length_mm` and `length_tolerance_mm` on a cylindrical-hole
check to grade that length. For the supported flat-bottom blind geometry it
is the depth from the opening plane to the bottom. For a through bore it is
the axial span between the two openings. A candidate with unresolved
topology provides neither an authoritative length nor end locations.

### Assembly clearance

`solid_clearance` compares two distinct solids selected by explicit world-frame
material witnesses. Each point must be strictly inside exactly one matching
solid. The optional `first_bounds` and `second_bounds` mappings limit
matching to solids whose six measured world-frame box coordinates meet the
specified envelope and tolerance. This can identify a completely embedded
member and measure the actual interference. Multiple matching solids, a
boundary witness or a box measurement at the tolerance within kernel
resolution return `UNKNOWN`. A missing match or a pair selecting the same
solid returns `FAIL`. Selection is independent of STEP instance order and names.

```yaml
- id: shaft_to_bushing
  type: solid_clearance
  first_inside_mm: [2, 2, 4]
  second_inside_mm: [10, 10, 4]
  minimum_mm: 0.8
```

For example, a 2 mm insert occupying `[4, 4, 4]` through `[6, 6, 6]`
can use `second_inside_mm: [5, 5, 5]` and
`second_bounds: {min_mm: [4, 4, 4], max_mm: [6, 6, 6], tolerance_mm: 0.05}`.
The selector reports the nearest measured box and its maximum coordinate
deviation when a solid is near the witness.

The check measures the B-rep minimum distance, computes an independent
occupied-volume partition of the selected pair, and reports their clearance,
closest points when separated, and overlap volume and bounds when available.
Contact and interference both fail a positive clearance. A positive result
within the kernel resolution of the declared minimum is inconclusive.
Add `maximum_mm` greater than `minimum_mm` to also exclude excessive
separation. It bounds the same closest distance. For example, a
0.8–1.2 mm band accepts a coaxial shaft with 1 mm clearance and rejects
2 mm with a +0.8 mm deviation from the maximum. A measurement within
kernel resolution of either bound is inconclusive. Gap variation around
the pair and maximum local gap require their own checks.
This check validates the selected pair in the exported positions. Other pairs,
assembly mates and manufactured clearance need their own evidence.

```bash
python examples/step_acceptance/build123d_models.py shaft_clearance outputs/shaft.step
python scripts/verify_step.py examples/step_acceptance/shaft_clearance.yaml outputs/shaft.step
python -m pytest -q tests/test_step_assembly.py
```

The fixture also supports `--shaft-offset-mm` with the headless FreeCAD
example. Offsets 0, 0.75, 1 and 1.5 mm respectively produce a 1 mm gap,
0.25 mm gap, contact and measurable interference.

### Results

| Status | Meaning |
| --- | --- |
| `PASS` | The check met its declared condition. |
| `FAIL` | A measured value violated the condition or a supported bore was absent from the search region. |
| `UNKNOWN` | Candidate geometry or topology was ambiguous or measurement evidence was insufficient. |
| `UNSUPPORTED` | The check type or imported topology lies outside the implemented scope. |
| `EXECUTION_ERROR` | Contract loading, STEP import or measurement raised an error. |
| `NOT_TESTED` | A failed prerequisite prevented the check from running. |

The report contains a row per check after a contract loads. Rows record the
measurement method, expected and actual values, tolerances, deviations, or a
reason where available. `feedback.passed` and `feedback.attention` index
those rows by ID. An artifact `PASS` records successful import. Its
`integrity` result separately records the solid gate. Overall acceptance
requires the artifact, integrity gate and every required check to pass.
If more than one required status applies, the overall priority is
`EXECUTION_ERROR`, `FAIL`, `UNKNOWN`, `UNSUPPORTED`, `NOT_TESTED`, `PASS`.
The report includes hashes of the exact checked bytes and installed
measurement engine versions. Keep the original contract revision and report
with each delivery.

This entry point covers self-contained STEP solid geometry. Its results
leave strength, thermal performance, manufacturing quality, drawing
compliance and engineering release to their own acceptance processes.

## Reproduce the authoring backends

Install the main requirements in a Python 3.12 environment first. CadQuery
uses another OCP wheel, so install it in a separate virtual environment.
The commands below assume the active main environment can run `python` and
that `uv` is installed.

```bash
uv venv --python 3.12 /tmp/workbench-cadquery
uv pip install --python /tmp/workbench-cadquery/bin/python 'cadquery==2.7.0'
mkdir -p outputs/external-build123d outputs/external-cadquery
for model in clevis sensor_block split_block; do
  python examples/step_acceptance/build123d_models.py "$model" "outputs/external-build123d/$model.step"
  /tmp/workbench-cadquery/bin/python examples/step_acceptance/cadquery_models.py "$model" "outputs/external-cadquery/$model.step"
  for backend in build123d cadquery; do
    python scripts/verify_step.py "examples/step_acceptance/$model.yaml" "outputs/external-$backend/$model.step" \
      > "outputs/external-$backend/$model.report.json"
  done
done
python docs/acceptance-evidence/compare_geometry.py outputs/external-build123d outputs/external-cadquery
```

These generators are examples of external authoring. The checked-in contracts
come from the nominal dimensions, including hand-calculated volume targets.
The clevis volume is `31360 − 472π` mm³. The relieved sensor mounting block
volume is `25760 − 272π` mm³.

```bash
python examples/step_acceptance/build123d_models.py clevis outputs/clevis-misplaced.step --variant wrong-position
python scripts/verify_step.py examples/step_acceptance/clevis.yaml outputs/clevis-misplaced.step > outputs/clevis-misplaced.report.json
python -m pytest -q tests/test_step_acceptance.py
```

The misplaced bore preserves overall volume and moves the measured center by
1 mm. Its check fails at a 0.05 mm position tolerance. The
[acceptance evidence](independent-step-results.md) records the measured variants
and the [agent experiment protocol](step-acceptance-experiment.md) describes how
to evaluate repair outcomes separately.

### FreeCAD headless authoring

With the FreeCAD `Part` extension installed for Debian's system Python,
use a separate authoring process. This was exercised with FreeCAD 1.0.0,
OCCT 7.8.1 and Python 3.13.5. Adjust the module directory for other
FreeCAD distributions.

```bash
mkdir -p outputs/external-freecad
for model in clevis sensor_block split_block; do
  PYTHONPATH=/usr/lib/freecad/lib /usr/bin/python3 \
    examples/step_acceptance/freecad_models.py "$model" "outputs/external-freecad/$model.step"
  python scripts/verify_step.py "examples/step_acceptance/$model.yaml" "outputs/external-freecad/$model.step" \
    > "outputs/external-freecad/$model.report.json"
done
python docs/acceptance-evidence/compare_geometry.py outputs/external-build123d outputs/external-freecad
```

Add `--move-mount` to the FreeCAD clevis command to shift the mounting bore
1 mm. The independent position check then fails while total volume passes.
[Three-backend replay evidence](acceptance-evidence/step-backend-replay.json)

## Opposed planar seats

Use [planar_contact.yaml](../examples/step_acceptance/planar_contact.yaml)
for a nominal seat between distinct solids. The two material witnesses (and
optional bounds) use the same selection rules as `solid_clearance`. Orient
`axis` along positive world x, y or z from the first solid to the second.
The first solid must present one outward planar face at its maximum and
the second one at its minimum. A side face or cylindrical line tangency
cannot establish this requirement. The default `support_mode: single` leaves
split supports unresolved. Use `support_mode: coplanar_total` only for a
combined area requirement. It groups exactly coplanar extreme patches on
each member before taking the common area. A raised foot outside the
resolution guard contributes no area. Distinct levels inside that guard
remain UNKNOWN. The total cannot prove that each foot is loaded.

Require coincident support coordinates, zero measured common solid volume
and a common trimmed area above `minimum_area_mm2`. Inspect
`signed_plane_gap_mm`, `overlap_mm3`, `actual_area_mm2` and `deviation_mm2`
where available. Nonzero plane offsets within 1e-7 mm stay UNKNOWN.
An area within the combined boundary length times 1e-7 mm of the threshold
also stays UNKNOWN. This guard is a numerical precaution. It does not
estimate physical tolerances. A PASS covers nominal geometry only. Surface
finish, preload, deformation and contact pressure require separate evidence.

### Split seat replay

Use a fresh directory. On Debian with FreeCAD 1.0.0, run the generator
using the system interpreter and the verifier in the project environment.

```bash
out=$(mktemp -d)
PYTHONPATH=/usr/lib/freecad/lib /usr/bin/python3 examples/step_acceptance/freecad_models.py split_seat "$out/seat.step" --lift-mm 0
python scripts/verify_step.py examples/step_acceptance/split_seat.yaml "$out/seat.step"
```

The two feet supply 40 mm² against a 25 mm² minimum. Repeat in fresh
directories with `--lift-mm 0.5` for a 20 mm² failure or `--lift-mm 1e-8`
for unresolved support levels.

### Local support requirements

For a separate design requirement that both feet touch at specified world
locations, add the following field to a reviewed copy of the split seat
check. Preserve the original total-area contract for comparison.

```yaml
    contact_points_mm: [[1, 2, 5], [9, 2, 5]]
```

Each point must lie on the support plane and strictly inside one trimmed
support face per member. The report lists results in contract order and
`support_states` in first, second order. A point in a hole fails. A point
on a boundary, including a face seam, is unresolved unless the other
member definitely misses it. A projected point off the plane fails outside
the resolution guard. These local tests establish neither minimum area
per foot nor continuous contact between the points.
