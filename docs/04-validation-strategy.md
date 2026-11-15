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

`validators/step/check_step.py` runs these checks on the enclosure STEP. Positions and wall thickness use 0.02 mm. Diameters use 0.02 mm. The expected volume is the analytical shell from the spec, and the imported solid must match it within 0.5 mm³.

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
| `rectangular_plate` | BC-03 | Bounding box, corner radius from the outline bulges, hole centres and diameters to ±0.05 mm, net area from the rounded-rectangle formula. The outline is one closed `LWPOLYLINE`. No thickness means DXF only. |
| `coaxial_shaft` | BC-02, BC-05, BC-08 | Sorted bounding box, each diameter and length from the free end, cross-hole axis when the spec has one, no conical face, analytical volume. |
| `inside_corner_bracket` | BC-04 | Sorted bounding box, leg thickness, four hole diameters, pitch and end distance, side offset, analytical volume. DXF is one leg. |

Linear and diameter tolerances on these families are ±0.05 mm. Circular-plate area is ±0.5 mm² and volume is ±0.5 mm³. The rectangular profile area is ±1 mm². Shaft and bracket volume are ±0.5 mm³. The enclosure checker is unchanged: ±0.02 mm and ±0.5 mm³.

## One assembly

`specs/assemblies/dn50_pn16_flange_closure.yaml` places three circular plates: an EN 1092-1 Type 05 blank flange, an EN 1514-1 full-face gasket, and an EN 1092-1 Type 01 plate flange, all DN 50 PN 16. `cadquery/scripts/assembly.py` only translates each family solid. `validators/flange_joint.py` compares the imported STEP with the published envelope, stack, hole alignment, bores, and volumes. Those targets are not in the YAML. Hexagon bolts and nuts are not a family, so they are not in the closure. A pass is a geometry check, not a production release.
