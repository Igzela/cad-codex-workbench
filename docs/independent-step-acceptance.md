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
| `cylindrical_hole` | Axis at the supplied datum plane, angular alignment, diameter, and `through` or `blind` topology in a single solid. |
| `counterbored_hole` | Dimensions, shoulder and opening direction of a round counterbore with a through pilot. |
| `hole_center_distance` | In-plane spacing between two successful hole measurements. |

The reader leaves OCCT's shell reorientation disabled during transfer. An
inside-out solid or a void outside its declared exterior must be visible
to the integrity gate. A successful transfer still uses OCCT's normal
geometric translation of faces, edges and wires.
A closed shell declaring the same face reference more than once is
rejected before transfer, which could otherwise discard the duplicate.
Each declared edge loop must connect end to start at every step. In a
closed shell built from edge and vertex loops, every referenced edge
must have two opposing topological uses. These checks read the exchange
declarations. The transferred solid still receives independent B-rep
and signed-volume checks.
For a direct LINE or the 3D LINE of a surface curve with Cartesian
endpoints, the endpoint displacement projected onto the line must agree
with EDGE_CURVE.same_sense. Reversing both is legal. For directly represented
manifold solids including their void shells, the reader also checks both
3D endpoints against the infinite line when the representation declares
length uncertainty. Supported SI and conversion-based length units are
converted to representation coordinates using OCCT. The report gives the largest
point-to-line distance and limit in native STEP coordinates. Parent assembly
uncertainty cannot relax a member's limit. This import consistency check
never modifies the contract tolerance. Cases without declared length uncertainty
and curved-edge residuals are outside this distance check.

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
a cylinder with an oblique mouth, can yield `UNKNOWN`. Chamfered mouths
and stepped bores require stronger evidence. The separate counterbore check
covers the supported stepped geometry. Split blind sockets, spline cylinders,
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

### Hole center distance

A spacing check can refer to two `cylindrical_hole` or `counterbored_hole`
checks anywhere in the same contract. The source checks must use the same
datum plane and both must pass. The normal can face either way. The verifier
measures the in-plane distance between the actual bore centers. A failed or
unresolved prerequisite leaves spacing `NOT_TESTED`.

```yaml
- id: mounting_pitch
  type: hole_center_distance
  first_id: left_mount
  second_id: right_mount
  expected_mm: 3
  tolerance_mm: 0.05
```

The tolerance must exclude zero spacing. If a single physical bore is
selected by both individual checks, its measured pitch is zero and the
spacing requirement fails.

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

### Round counterbores

`counterbored_hole` verifies a through pilot and one larger coaxial
cylindrical recess. The two complete round walls must join at one complete
planar annular shoulder. Both ends must open and the axis must be clear.
Use the bore selector fields above and supply `pilot_diameter_mm`,
`counterbore_diameter_mm`, `counterbore_depth_mm`, and
`depth_tolerance_mm`. The common diameter tolerance applies to both
diameters. Set the **signed** `axis` to point towards the larger opening.
The report identifies both openings and the shoulder's center.

Interrupted shoulders, off-axis recesses, blind pilots and split or
chamfered walls can remain `UNKNOWN`. This contract grades a nominal
annular seat and a through pilot as measured from the STEP. It leaves
seating strength and manufacturing quality to their own checks.

```bash
python examples/step_acceptance/build123d_models.py counterbore_block outputs/counterbore.step
python scripts/verify_step.py examples/step_acceptance/counterbore_block.yaml outputs/counterbore.step
python -m pytest -q tests/test_step_counterbore.py
```

The same example works in the FreeCAD authoring script. Both measured a
Ø6 pilot and Ø10 × 4 mm recess with the shoulder at (10, 10, 6) mm.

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

A shared STEP placement allows the counterbore check to compare both
analytic cylinder axes exactly in their common local frame. Positions
and opening directions in the report stay in STEP world coordinates.
An export that bakes the rotation into independently rounded cylinder
origins can still yield UNKNOWN. Positional tolerance on a mounting
hole does not authorize eccentricity between pilot and recess.
