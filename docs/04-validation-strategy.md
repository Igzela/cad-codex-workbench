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
