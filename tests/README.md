# Tests

Tests cover:

- compiling each requirement under `requirements/` into the spec it names, and running the housing example through the loop
- reading a written repair note for the spec path, the failed checks, and the allowed next edit, and refusing a missing note or a note that does not name a spec
- gating both loop entry points with explicit file timestamps: no note, newer or equal note, newer spec or generator, and deletion only after validation passes; unchanged requirement compilation preserves the spec timestamp
- rejecting an unknown family, a missing field, or an extra field before a generator runs
- loading the YAML spec, including the 3D fields (`z`, standoff `height`, `hole_depth`)
- generating and validating the DXF for `housing_v1` and `housing_v2`
- generating a STEP and checking hole diameters and positions, wall thickness, volume, bounding box, and standoff geometry against the spec
- the committed `portfolio/` STEP and PNG files, and the measured strings quoted in the README

Run `python -m pytest -q` from the repository root.
