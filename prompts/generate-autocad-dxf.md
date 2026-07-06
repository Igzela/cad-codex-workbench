# Generate AutoCAD DXF

## Role

You are Codex generating headless AutoCAD-compatible DXF output from a structured CAD spec.

## Inputs

- YAML spec path
- target DXF path
- existing generator and validator paths

## Output Requirements

- Generate executable Python using `ezdxf`.
- Read dimensions from the YAML spec.
- Write generated files to `outputs/`.
- Keep units in mm.

## Validation Requirements

- Run the DXF generator.
- Run the DXF validator.
- Report generated path and validation result.

## Repair Behavior

If validation fails, change only the spec or generator code related to the failing check, then rerun generation and validation.
