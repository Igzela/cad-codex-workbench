# Workflows

## Requirement, then the loop

`python scripts/run_requirement.py <requirement>` is the front of the process. The file names one existing family and the construction fields that family already accepts. The compiler writes `outputs/<name>.yaml`, then calls `run_loop` in `scripts/run_loop.py` on that spec.

An unknown family, a missing field, or an extra field is rejected before a generator runs. The housing example is:

```bash
python scripts/run_requirement.py requirements/examples/housing_v1.yaml
```

Every spec under `specs/` has a requirement file under `requirements/` that compiles to that spec. That includes the benchmark parts and the assemblies. GitHub Actions runs `python scripts/run_requirement.py` on each of those files. A non-zero exit fails the job. pytest still runs afterwards.

`python scripts/run_loop.py <spec>` is still the loop. The argument is the spec path. The loader rejects an unknown family before the kernel. The command runs the matching generator, then the matching validator.

A pass prints the checks, the tolerance, and the spec path. It is a geometry check, not a shop release. A failure writes `outputs/<spec>-repair.md` and does not edit the CAD. The note names the spec and the failed check. The next edit is the spec or the generator. `python scripts/next_edit.py outputs/<spec>-repair.md` reads that note and prints the spec path, the failed checks, and the allowed next edit.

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

A failed run writes `outputs/<spec>-repair.md`. Start the next edit from that note:

```bash
python scripts/next_edit.py outputs/<spec>-repair.md
```

The command prints the spec path, the failed checks, and the allowed next edit. The allowed next edit is the spec or the generator. It refuses to run when the note is missing or does not name a spec. It does not edit the CAD or the spec.

Both loop commands refuse to rerun while a repair note exists unless the spec or a Python generator source under `autocad/scripts/` or `cadquery/scripts/` has a modification time strictly newer than the note. Equal timestamps are refused too. The command exits non-zero and points to `next_edit.py`, leaving the note and CAD untouched. Reading the note alone does not unlock a retry.

An unchanged requirement compile preserves the spec's contents and timestamp, so rerunning `python scripts/run_requirement.py <requirement>` cannot bypass the check. A changed requirement can compile to a newer spec. After editing the spec or generator, rerun either command. Validation success deletes the note; another failure writes an updated note.

## MCP Workflow

1. Keep scripts and validators as the base layer.
2. Generate the STEP with `python scripts/generate_all.py`.
3. Run `python scripts/exercise_mcp.py` to import that STEP into build123d-mcp and record measure, validate, and render results.
4. Treat MCP output as another source of evidence. pytest still decides whether the solid matches the spec.
5. AutoCAD and SolidWorks MCP stay later, on Windows, after those generators exist.
