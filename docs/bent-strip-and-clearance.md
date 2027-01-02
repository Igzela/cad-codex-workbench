# Bent strips and enclosure checks

Run in the repository root with the CAD requirements installed.

```bash
python -m autocad.scripts.bent_strip examples/sheet_metal/strip.yaml
python -m validators.board_clearance "$BARE_BOARD" "$HOUSING" \
  --components "$POPULATED_SOLIDS" --nominal-mm "$THICKNESS" \
  --tolerance-mm "$TOLERANCE" --minimum-mm "$GAP" --missing-3d-count "$MISSING"
python -m pytest -q tests/test_bent_strip_clearance.py
```

The synthetic strip uses parallel right-angle bends and outside virtual sharp
dimensions. Each bend subtracts twice the outside setback minus the neutral
axis arc. Flat hole coordinates start at the lower left. The generator refuses
existing outputs, edge breakouts and bend-zone holes. The test reopens the DXF,
audits it and recovers the original outside length. Check tooling, K factor,
relief, bend direction, self-contact and manufacturing margins separately.

Supply solid STEP inputs in one frame with board thickness along Z. Use a bare
substrate for the thickness check. Component input is optional for a bare board.
The caller supplies missing model count from an independent inventory. Unknown
coverage must stay unresolved. A zero count is an assertion by the caller.
The report covers nearest solid distance and summed pairwise common volume.
Overlapping input bodies can double count volume. Contact has zero distance.
Select only relevant solids for each interface and exclude intentional mating
features where appropriate. This does not validate sealing or thermal performance.

Issues exit 1. A kernel or input error leaves the assessment incomplete.

## Additional features

```bash
python -m cadquery.scripts.industrial_features specs/examples/housing_v1.yaml examples/enclosure/features.yaml
python -m pytest -q tests/test_industrial_features.py tests/test_bent_strip_clearance.py
```

The overlay is a separate input to the specialized generator. It reuses the
base enclosure's cable ports and mounting bosses. Select a rim gasket groove,
rear fin array, rectangular front panel opening with optional top hood, and
paired mounting ears. Omit unused sections. The IP target is recorded only.
The independent STEP check measures one valid solid, analytical net volume,
and sampled material/void locations. It does not prove ingress protection,
thermal dissipation, tooling access or full dimensional conformance.

For strips, bend_degrees gives one signed change of direction per junction.
The default is +90. Values must be strictly between -180 and 180 and nonzero.
The magnitude sets development length. The sign labels the bending direction.
flat_slots entries are [center_x, center_y, overall_length, diameter] parallel
to X. The optional margin is a nonnegative minimum kept clear of all cuts,
strip edges and bend tangents. Both generators write a temporary file,
reopen it for validation and publish by a non-overwriting hard link on the
same filesystem. Use a local filesystem with hard links enabled.

The clearance command accepts --cavity FLOOR_Z LID_Z MIN_BOTTOM MIN_TOP in mm.
Top and bottom gaps use the extreme Z values of substrate and component solids
relative to supplied planes. The separate thermal_interface function accepts
two selected horizontal interface solids and compares both signed Z gap and
overlapping face area. Partial coverage, missing models and nonplanar interfaces
require review. No thermal resistance is inferred.

## Section geometry and drawing review

Call `cadquery.scripts.drawing_geometry.rear_section(parts, plane)` with
valid solid parts and a build123d Plane. View from positive local Z. The
returned section faces and orthographic visible and hidden edges share
the plane's XY origin. Solids wholly in front are removed before projection.
Use a plane through the interior of the intended parts. Tangent and
coincident cuts require separate review. The projected edges include
cut boundaries. Assign their display priority when layering a drawing.

For each planar section, `section_loops(face)` yields the outer polygon
followed by voids. It refuses invalid polygons or an exhausted sampling
budget. Area agreement is a check on hatch geometry, not a bound on local
profile error. Independently inspect small features and dimensions.

Use `validators.common.leader_clearance.audit_leaders` after placing
balloons. Supply two mappings with the same keys, one mapping to
(x, y, radius) and one to ordered polylines starting at the balloon rim.
Coordinates and clearance are in sheet mm. Findings identify bad attachment,
crossing or touching leaders, and insufficient space to other balloons.
Call separately for each sheet. Text extents, other entities and line
thickness must be reviewed separately.

Run `python -m pytest -q tests/test_rear_projection.py` for the synthetic
rotated section, visibility, hole, attachment and crossing controls.
