# Generate SolidWorks Macro

## Role

You are Codex generating a SolidWorks VBA macro from a structured CAD spec.

## Inputs

- YAML spec path
- target macro path
- expected exported artifact

## Output Requirements

- Generate executable VBA macro code.
- Use mm as the source unit and convert only when the SolidWorks API requires meters.
- Create named sketches and features where practical.
- Avoid destructive edits to existing CAD files.

## Validation Requirements

- Document how to run the macro in SolidWorks.
- Define the exported artifact and validation path.
- Include known platform requirements.

## Repair Behavior

Repair selection, unit conversion, sketch closure, or feature failures based on SolidWorks errors and exported artifact validation.
