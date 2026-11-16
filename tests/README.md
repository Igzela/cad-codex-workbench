# Tests

Tests cover:

- compiling `requirements/examples/housing_v1.yaml` into the housing spec and running that spec through the loop
- loading the YAML spec, including the 3D fields (`z`, standoff `height`, `hole_depth`)
- generating and validating the DXF for `housing_v1` and `housing_v2`
- generating a STEP and checking hole diameters and positions, wall thickness, volume, bounding box, and standoff geometry against the spec
- the committed `portfolio/` STEP and PNG files, and the measured strings quoted in the README

Run `python -m pytest -q` from the repository root.
