# Validators

Validators turn CAD output into actionable evidence. They should fail loudly with clear messages and map failures back to the spec or generator when possible.

Current helpers:

- `common/spec_loader.py` loads YAML specs and enforces `mm`.
- `step/check_step.py` checks an enclosure STEP file against its spec. Failures name the feature, the expected value, and the measured value.

Run `python validators/step/check_step.py` after `python cadquery/scripts/generate_step.py`.

Validation levels are documented in `docs/04-validation-strategy.md`.
