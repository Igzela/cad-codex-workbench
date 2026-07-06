# Validators

Validators turn CAD output into actionable evidence. They should fail loudly with clear messages and map failures back to the spec or generator when possible.

Current shared helper:

- `common/spec_loader.py` loads YAML specs and enforces `mm`.

Validation levels are documented in `docs/04-validation-strategy.md`.
