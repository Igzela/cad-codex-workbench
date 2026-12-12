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

| `center_of_volume` | Centroid of one solid at uniform density. Grade each world coordinate against the specified absolute tolerance. |
| `cylindrical_hole` | Axis at the supplied datum plane, angular alignment, diameter, and `through` or `blind` topology in a single solid. |
| `counterbored_hole` | Dimensions, shoulder and opening direction of a round counterbore with a through pilot. |
| `hole_center_distance` | In-plane spacing between two successful hole measurements. |

The [key pocket contract](../examples/step_acceptance/key_pocket.yaml) uses
`expected_mm` and `tolerance_mm` for a balance-sensitive block. Its nominal
volume is 7,632 mm³. Moving the 48 mm³ pocket by +10 mm in X keeps the same
envelope and volume, but moves the volume centroid by −0.06289 mm in X and
fails its 0.02 mm tolerance. This check measures nominal geometry for a
single uniform-density solid. Material density, an assembly centroid and
the local shape or location of a specific pocket require separate evidence.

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
3D endpoints against the infinite line or the 3D circle when the representation declares
length uncertainty. Supported SI and conversion-based length units are
converted to representation coordinates using OCCT. The report gives the largest
point-to-line distance and limit in native STEP coordinates. Parent assembly
uncertainty cannot relax a member's limit. This import consistency check
never modifies the contract tolerance. Circles use distance to the
circumference in its own plane, including axial displacement. Endpoint
checks cannot prove the path between endpoints, particularly for a closed
circle with one seam vertex. For a circular edge returning to its start
vertex the reader also checks declared planar and cylindrical supports.
It computes the maximum plane distance from the center offset and tilt,
and the maximum parallel-cylinder deviation from the two radial extrema.
For oblique cylinder axes, four samples can expose contradictions but
cannot bound the maximum. Open arcs receive only the endpoint check.
Other curved edges apart from the spline witnesses described below and representations without
declared length uncertainty are outside this distance check.

### Bore selection and evidence

`position_mm` and the unit vector `axis` define a plane through the expected
bore center, perpendicular to that vector. Place the datum on an opening or
within the straight cylindrical region you intend to measure. For coaxial
holes in different walls, use one plane per wall. Angular alignment treats the axis as undirected.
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
patches of the same cylinder can form one wall when their area and both
rings prove full coverage. The verifier checks the arcs for gaps and
overlap and measures the original imported geometry. `wall_face_count`
reports the number of contributing faces. By default, a blind bore has a
planar open rim and flat circular bottom. A split bottom may pass when its
coplanar faces share every non-perimeter edge and their total area equals
the complete circular disk. The
first axial boundary in the drilling direction must be that bottom. A
convex external cylinder is excluded. A nearby incomplete cylinder, including
a cylinder with an oblique mouth, can yield `UNKNOWN`. Counterbores and
chamfers at the measured opening are unresolved. Spline cylinders,
intersecting bores, and complex exit geometry have limited

a cylinder with an oblique mouth, can yield `UNKNOWN`. Chamfered mouths
and stepped bores require stronger evidence. The separate counterbore check
covers the supported stepped geometry. Split blind sockets, spline cylinders,
drill-tip bottoms, intersecting bores, and complex exit geometry have limited
coverage. The topology recognizer uses its own 1e-6 mm numerical epsilon. Acceptance
compares measured checks against the contract tolerances. A resolved bore
reports its axial length and the world coordinates of both ends, ordered
along the contract axis. The end roles identify openings and flat bottoms.

For a blind socket, add `opening_side: positive` to require an opening
at the higher end along the declared axis. Use `negative` for the lower
end. For example, along [0, 0, 1] a top opening is positive. Reversing
the axis swaps these labels. The verifier orders measured ends along the
contract axis after resolving the bore. Side never selects a preferred
candidate among ambiguous bores. Omitting this field leaves the side
unconstrained. It is invalid on a through bore.

Supply both `length_mm` and `length_tolerance_mm` on a cylindrical-hole
check to grade that length. For the supported flat-bottom blind geometry it
is the depth from the opening plane to the bottom. For a through bore it is
the axial span between the two openings. A candidate with unresolved
topology provides neither an authoritative length nor end locations.

For a drilled blind socket, specify both `tip_angle_deg` and
`tip_angle_tolerance_deg` to require and measure a coaxial conical tip. The
angle is the full included angle. The verifier uses the actual closed
analytic cone, circular joint and apex, including an independent axial
intersection. Here `length_mm` measures only the straight cylinder from
the opening to the tip start. The report also gives the conical depth and
apex position in world coordinates. A measured flat bottom fails a tip
requirement. Truncated, off-axis or otherwise unresolved tips cannot pass.

```bash
# Use the Python runtime that can import FreeCAD for the export.
python examples/step_acceptance/freecad_models.py drilled_socket outputs/drilled_socket.step
python scripts/verify_step.py examples/step_acceptance/drilled_socket.yaml outputs/drilled_socket.step
```

The [split blind block](../examples/step_acceptance/split_blind_block.yaml)
passes with a three-face wall, a 6 mm diameter and 5 mm depth in both
build123d and headless FreeCAD exports. Both model scripts accept
`split_blind_block`. A through version fails the blind requirement and
a punctured bottom remains `UNKNOWN`. Split conical tips require
additional topology proof.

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

### Requiring endpoint coverage

Add `- {id: edge_evidence, type: shell_edge_endpoints}` to require both
endpoint distances for every distinct edge per declared closed shell.
An empty shell inventory or missing distance limit yields UNKNOWN.
Unhandled loops or curves yield UNSUPPORTED. This is optional for existing
contracts. Definite source contradictions still block import in every mode.

`artifact.exchange_coverage` counts shell edges once per shell, including
zero residuals. It also distinguishes maximum, sampled and untested ring
support incidences. Endpoints alone cannot establish complete edge paths
or topology beyond the supported STEP entities. Counts describe source
declarations and can differ from placed instance counts.

For B_SPLINE_CURVE_WITH_KNOTS the verifier asks OCCT StepToGeom for the
natural parameter endpoints and accounts for the declared edge direction.
Both distances must be within the representation uncertainty. A mismatch
can indicate an interior trim, so it remains unmeasured and blocks a
required endpoint check as UNSUPPORTED. This positive evidence does not
establish spline shape between endpoints or parameter uniqueness.

When evidence is incomplete, look for
`artifact.exchange_coverage.first_unmeasured_edge`. It gives one example,
including the shell reader index, reason and available curve and endpoint
data. These coordinates are local to the STEP declaration in native units,
before assembly placement. The distance for a spline compares its natural
domain ends to the vertices. It cannot establish that the vertices lie
off the trimmed curve. Reader indices are local to this artifact.

### Blind socket approach clearance

The optional [socket approach](../examples/step_acceptance/socket_approach.yaml)
requires clearance around a finite straight path. Add this mapping to a
blind cylindrical hole check.

```yaml
    approach: {length_mm: 20, minimum_radius_mm: 2.5}
```

The segment starts at the measured opening center and follows the
measured outward axis for 20 mm. The check measures the smallest
distance from that segment to any material of the same solid. A sphere
of radius 2.5 mm swept along the segment includes both rounded ends.
A shallow bottom can therefore limit clearance even at the opening.
The report includes the actual radius, signed margin and one pair of
nearest points when available. Multiple nearest pairs are possible.
Distances within 1e-6 mm of the requirement and path lengths at or below
1e-6 mm stay UNKNOWN. An unresolved or failed socket provides no
approach measurement. This requirement covers a straight swept sphere
in the nominal model. Verify tool shape, fixtures, access beyond the
segment and real machining conditions separately.

### Replaying the covered socket

Run `python -m pytest -q tests/test_step_approach.py` with the pinned
Workbench dependencies. Six compressed exports in
`tests/fixtures/step_approach` retain the independent authoring results.
Their hashes identify input bytes. Tests re-import and measure each STEP
against the same contract. The threshold case must return UNKNOWN for the
radius limit, so an unrelated failure cannot satisfy it.

To author new files, run each command with its own interpreter. Use
CadQuery 2.7.0 for the first and Debian FreeCAD 1.0.0 for the second.
The example refuses to reuse an output directory.

```bash
"$CADQUERY_PYTHON" examples/step_acceptance/approach_models.py cadquery outputs/cover-cq
PYTHONPATH=/usr/lib/freecad/lib /usr/bin/python3 examples/step_acceptance/approach_models.py freecad outputs/cover-fc
python scripts/verify_step.py examples/step_acceptance/socket_approach.yaml outputs/cover-cq/cadquery_cover_10.step
```

File suffixes 2, 5 and 10 give passage diameters in mm. Expect FAIL,
UNKNOWN and PASS respectively. A fresh export can have a new timestamp.
Review the geometry evidence before replacing any stored fixture.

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

A shared STEP placement allows the counterbore check to compare both
analytic cylinder axes exactly in their common local frame. Positions
and opening directions in the report stay in STEP world coordinates.
An export that bakes the rotation into independently rounded cylinder
origins can still yield UNKNOWN. Positional tolerance on a mounting
hole does not authorize eccentricity between pilot and recess.

### Exact delivery inventory

Run `python docs/acceptance-evidence/compare_geometry.py baseline candidate --exact-inventory`
when the top-level STEP file list is part of acceptance. Both modes compare
every baseline .step or .stp entry (case-insensitive extension, exact
filename). Default replay permits extra candidate files for legacy subsets.
Strict mode reports each unexpected STEP name as FAIL without inventing
a measured difference. An empty strict baseline is NOT_TESTED. Both modes
exit nonzero without evidence. Subdirectories, other formats, product
identity and BOM completeness are outside this comparison.

Each instance is used once. Candidate ranking first checks whether the
absolute volume difference can meet the 0.5 mm³ limit. Center distance
and envelope dimensions then order the candidates. Passing still
requires measured Boolean overlap. A reported zero difference with
contradictory outer bounds returns UNKNOWN and lists the changed axes
in `bounds_changes`. Internal changes with unchanged bounds can remain
unresolved at kernel precision. Use separate feature checks for critical
positions and clearances.

For both single-part and directory regression, a zero Boolean result
also triggers a comparison of the combined bounds of analytic cylinder
faces when present on both sides. Unexplained motion appears as
`scope: cylindrical_faces` in `bounds_changes` and blocks acceptance.
A disjoint edit window cannot explain that motion. This check does not
establish feature identity. Multiple cylinders can hide internal motion
within their combined envelope.
