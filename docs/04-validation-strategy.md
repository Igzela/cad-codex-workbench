# Validation Strategy

Validation should scale with risk and output type.

## L0: Parseability

- File exists.
- File can be opened by a parser or expected tool.
- The output is not empty or corrupt.

## L1: Basic Drawing Properties

- Units are correct.
- Expected layers exist.
- Expected entity count is present.
- Rough bounding box matches the spec.

## L2: Key Dimensions

- Critical dimensions match the spec.
- Hole diameters are correct.
- Hole positions are correct.
- Wall thickness and offsets match the spec.

`validators/step/check_step.py` runs these checks on the enclosure STEP. Positions and wall thickness use 0.02 mm, including the front and back faces. Diameters use 0.02 mm. The expected volume is the analytical shell from the spec, and the imported solid must match it within 0.5 mm³. The enclosure DXF checker uses ±0.05 mm. STL linear tolerance 0.05 mm and angular tolerance 0.2 are recorded beside the volume tolerance. The STL check only rejects a vertex more than four times that linear tolerance outside the re-imported STEP box.

## L3: Solid Validity

- Topology is valid.
- Volume is plausible.
- Body count is correct.
- Booleans and shells succeeded.
- Exported solids can be imported by downstream tools.

The enclosure check requires one valid solid. The build123d-mcp `validate` call on `housing_v1.step` is recorded in `portfolio/mcp_summary.json`.

## L4: Human Engineering Review

- A qualified human reviews manufacturability, tolerances, standards, fit, and design intent.
- Passing L4 is required before production use.

## Benchmark families

`part.family` selects the generator. A missing family is `enclosure`. Any other name fails in `load_spec` before a kernel call, and the error quotes that name. The families with a generator are `circular_plate`, `rectangular_plate`, `coaxial_shaft`, and `inside_corner_bracket`. Specs for BC-01 through BC-08 live in `specs/benchmark/`. They carry construction dimensions only. Area, volume, and bounding-box targets are not in the YAML.

Each new checker prints the checks that ran, the tolerance, and the spec path. A pass means those measurements matched the construction fields. It is a geometry check, not a production release. Threads, product-limit bands, kerf, and a manufacturing review are not run.

| Family | Cases | Checks that run |
| --- | --- | --- |
| `circular_plate` | BC-01, BC-06, BC-07 | Sorted bounding box, thickness, outside diameter, hole count and diameters, radius from the axis, adjacent-hole angle when there are two or more holes, bore only when the spec has one, analytical area and volume. DXF is an outside circle on `OUTLINE` and holes on `HOLES`, in millimetres, with no `WALL`, `PCB`, or `STANDOFFS`. |
| `rectangular_plate` | BC-03 | Bounding box, corner radius from the outline bulges, hole centres and diameters to ±0.05 mm, net area from the rounded-rectangle formula. The outline is one closed `LWPOLYLINE`. No thickness means DXF only. When thickness is present, the STEP check keeps the sorted bounding box and analytical volume, and requires a Z-axis cylinder at each hole and four vertical fillet cylinders at `corner_radius`, at ±0.05 mm in the lower-left plan frame. |
| `coaxial_shaft` | BC-02, BC-05, BC-08 | Sorted bounding box, each diameter and length from the free end, cross-hole axis when the spec has one, no conical face, analytical volume. |
| `inside_corner_bracket` | BC-04 | Sorted bounding box, leg thickness, four hole diameters, pitch and end distance, side offset, analytical volume. DXF is one leg. |

Linear and diameter tolerances on these families are ±0.05 mm. Circular-plate area is ±0.5 mm² and volume is ±0.5 mm³. The rectangular profile area is ±1 mm². Shaft and bracket volume are ±0.5 mm³. The enclosure STEP checker uses ±0.02 mm and ±0.5 mm³, and pins the front and back faces to the wall thickness. The enclosure DXF checker uses ±0.05 mm on the closed outline and wall polylines, the wall inset, the PCB rectangle, and the hole and standoff circles. Self-intersection is not run.

## One assembly

`specs/assemblies/dn50_pn16_flange_closure.yaml` places three circular plates in one frame: an EN 1092-1 Type 05 blank flange, an EN 1514-1 full-face gasket, and an EN 1092-1 Type 01 plate flange, all DN 50 PN 16. The blank flange is the grounded datum. Each pose is written out. Mates are measured after that pose is applied. Nothing solves them.

`validators/assembly_checks.py` measures the imported STEP:

- Each instance sits on its pose, within ±0.05 mm. Where the family has a positive face, that face follows the posed +Z within ±0.05°.
- Named frames: coincident axes, and a face gap equal to the gap the spec states, within ±0.05 mm and ±0.05°.
- Overlap on pairs whose boxes meet after a 0.01 mm swell. A common volume above 0.5 mm³ fails, and the error names both instances. A pair listed as a contact is left out of that boolean.
- A required gap is measured when the boxes, swollen by that gap, still meet. A wider box separation already clears it, and the distance call is skipped.
- The solid count equals the instance count. Product names are not read.
- A declared fastener stack adds the thicknesses the member specs already store. The bolt has to be a plain cylinder. The length has to cover the grip, the washers, and the nut. ISO 273 is applied only to a hole the spec marks with a nominal and a series: fine, medium, or coarse.

The closure names the two touching face pairs as contacts. It declares no fastener. A hex bolt is not a placeable family, so grip is not compared with a bolt length for this file, and the Ø18 flange holes carry no clearance mark. `validators/flange_joint.py` still compares the imported STEP with the published envelope, stack, holes, bores, and volumes. Those targets are not in the YAML. A pass is a geometry check, not a production release. A constraint solver, motion, and a thread helix stay out of this check.
