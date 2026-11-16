# Workflows

## Next change

`python scripts/run_loop.py <spec>` is the path. The argument is the spec path. The loader rejects an unknown family before the kernel. The command runs the matching generator, then the matching validator.

A pass prints the checks, the tolerance, and the spec path. It is a geometry check, not a shop release. A failure writes `outputs/<spec>-repair.md` and does not edit the CAD. The note names the spec and the failed check. The next edit is the spec or the generator.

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

## STEP Generation Workflow

1. Inspect the YAML spec.
2. Build the solid with `cadquery/scripts/enclosure.py` (build123d).
3. Export STEP and STL into `outputs/` with `python cadquery/scripts/generate_step.py` or `python scripts/generate_all.py`.
4. Run `python validators/step/check_step.py` or `pytest`.
5. Repair model construction and boolean failures.

`python scripts/generate_all.py` also writes the DXF, the PNG views, and the v1/v2 comparison.

## Repair Loop Workflow

Run `python scripts/run_loop.py <spec>` again after the spec or the generator changes. The repair note under `outputs/` names the failed check. The command does not edit the CAD.

## MCP Workflow

1. Keep scripts and validators as the base layer.
2. Generate the STEP with `python scripts/generate_all.py`.
3. Run `python scripts/exercise_mcp.py` to import that STEP into build123d-mcp and record measure, validate, and render results.
4. Treat MCP output as another source of evidence. pytest still decides whether the solid matches the spec.
5. AutoCAD and SolidWorks MCP stay later, on Windows, after those generators exist.
