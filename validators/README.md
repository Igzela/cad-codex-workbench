# Validators

Validators turn CAD output into actionable evidence. They should fail loudly with clear messages and map failures back to the spec or generator when possible.

Current helpers:

- `common/spec_loader.py` loads YAML specs, enforces `mm`, and rejects an unknown `part.family` before a kernel call. The error names that family.
- `step/check_step.py` checks an enclosure STEP file against its spec. Failures name the feature, the expected value, and the measured value. The same entry point dispatches `circular_plate`, `rectangular_plate`, `coaxial_shaft`, `inside_corner_bracket`, and an assembly. An assembly is measured by `assembly_checks.py` (poses, named frames, overlap, instance count, fastener stack). The DN 50 closure also runs `flange_joint.py`.
- Those family checkers print the checks that ran, the tolerance, and the spec path. A pass is a geometry match, not a production release.

Run `python validators/step/check_step.py` after `python cadquery/scripts/generate_step.py`.

Validation levels are documented in `docs/04-validation-strategy.md`.
