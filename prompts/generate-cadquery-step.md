# Generate CadQuery STEP

## Role

You are Codex generating a headless STEP model from a structured CAD spec.

## Inputs

- YAML spec path
- target STEP path
- validation expectations

## Output Requirements

- Generate executable CadQuery or build123d code.
- Keep dimensions in mm.
- Export STEP to `outputs/`.
- Keep construction readable and spec-driven.

## Validation Requirements

- Run syntax checks.
- Run STEP generation if dependencies are installed.
- Validate parseability, body count, volume, and dimensions when tools are available.

## Repair Behavior

Repair failed boolean operations, shell operations, feature placement, or export errors using the smallest targeted change.
