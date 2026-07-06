# CAD Codex Workbench

CAD Codex Workbench is a maintainable engineering workspace for Codex-driven CAD automation. It is designed for repeatable work: Codex reads structured requirements, generates executable automation code, produces CAD output, runs validators, and repairs only the failed parts.

This repository is not meant for one-off prompt experiments or direct "LLM draws CAD" workflows. The default loop is:

1. Capture requirements in a structured YAML spec.
2. Generate CAD automation code from that spec.
3. Run the generator to create a CAD artifact.
4. Validate the artifact with scriptable checks.
5. Repair the generator or spec based on validator output.

## Why Scripts And Validators

CAD files can exist while still being wrong: wrong units, shifted origins, missing holes, invalid solids, or weak exports are common. Codex should operate through scripts and validators because executable code is inspectable, repeatable, versioned, and repairable. Validators give Codex a concrete failure signal instead of relying on visual guesswork.

## Supported Now

- AutoCAD / DXF path using Python and `ezdxf`.
- A realistic electronics housing YAML spec.
- A runnable DXF generator for `outputs/housing_v1.dxf`.
- A DXF validator that checks parseability, layers, circle count, and rough bounding box.
- Shared YAML spec loading.
- Initial pytest coverage for the spec loader and DXF loop.
- SolidWorks, CadQuery, prompts, workflows, and validation documentation.

## Supported Later

- Native SolidWorks execution on Windows with SolidWorks installed.
- Deeper SolidWorks VBA and C# API examples.
- Full CadQuery/build123d STEP generation once dependencies are installed.
- Optional AutoCAD and SolidWorks MCP integrations.
- Stronger geometric validation and human review workflows.

## Recommended First Workflow

Run the day-1 loop:

```bash
python autocad/scripts/generate_dxf.py
python autocad/validators/check_dxf.py
pytest
```

Then change `specs/examples/housing_v1.yaml`, regenerate the DXF, rerun validation, and repair only the failing requirement.

## Repository Map

- `specs/` contains structured CAD requirements.
- `autocad/` contains DXF generators, AutoLISP notes, and AutoCAD validators.
- `solidworks/` contains SolidWorks macro, C# API, and validator guidance.
- `cadquery/` contains headless STEP generation guidance.
- `validators/` contains shared validation helpers.
- `prompts/` contains reusable Codex task prompts.
- `workflows/` describes repeatable project loops.
- `docs/` explains architecture, operations, validation, and failure modes.
