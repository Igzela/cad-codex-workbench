# Day-1 Minimum Loop

The full Linux command is `python scripts/generate_all.py`, which writes DXF, STEP, STL, and PNG files. The original DXF loop is still the smallest check:

spec YAML -> DXF generation -> DXF validation -> repair loop.

## Steps

1. Edit `specs/examples/housing_v1.yaml`.
2. Run `python autocad/scripts/generate_dxf.py`.
3. Confirm `outputs/housing_v1.dxf` exists.
4. Run `python autocad/validators/check_dxf.py`.
5. If validation fails, repair the generator or spec.
6. Rerun until validation passes.

## Done Criteria

- The DXF is generated from the YAML spec.
- The validator can parse the DXF and reads millimetre units.
- `OUTLINE` and `WALL` are each one closed polyline with corner bulges.
- The wall inset, PCB rectangle, and hole and standoff circles match the spec at ±0.05 mm.
