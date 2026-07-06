# Workflows

## DXF Generation Workflow

1. Inspect the YAML spec.
2. Generate or update a Python `ezdxf` script.
3. Run the script to write a DXF into `outputs/`.
4. Run the DXF validator.
5. Repair only failing dimensions, layers, or entities.

## SolidWorks Macro Generation Workflow

1. Inspect the YAML spec and identify required SolidWorks features.
2. Generate a VBA macro that creates sketches, dimensions, features, and exports.
3. Run the macro on Windows with SolidWorks installed.
4. Validate exported geometry or drawing outputs.
5. Repair macro selection, feature, or unit failures.

## CadQuery STEP Generation Workflow

1. Inspect the YAML spec.
2. Generate a CadQuery or build123d script.
3. Export a STEP file into `outputs/`.
4. Validate parseability, dimensions, topology, body count, and volume where tooling is available.
5. Repair model construction and boolean failures.

## Repair Loop Workflow

1. Preserve the failing command output.
2. Identify whether the failure is in the spec, generator, dependency, or validator.
3. Make the smallest relevant change.
4. Rerun the generator and validator.
5. Record the result when the output passes.

## Future MCP Workflow

1. Keep scripts and validators as the base layer.
2. Add MCP tools only after the manual script loop is stable.
3. Use MCP for controlled CAD application operations, file inspection, and scripted command execution.
4. Treat MCP output as another source of validation evidence, not as a replacement for validators.
