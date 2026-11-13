# MCP

Headless build123d feedback is wired up. Windows CAD servers are still later.

## In this repository

[build123d-mcp](https://github.com/pzfreo/build123d-mcp) 0.3.91 imports the generated STEP, measures it, validates it, and renders a PNG. The client config is `mcp/client.mcp.json`. The exercise command is `python scripts/exercise_mcp.py`. The numeric record is `portfolio/mcp_summary.json`.

The server is an inspection layer. The generators and pytest checks still run without it. CI uses the VTK renderer in `cadquery/scripts/render_png.py` and does not start the MCP process.

## Still later

- AutoCAD MCP, on a machine with AutoCAD.
- SolidWorks MCP, on a machine with SolidWorks.

## Preconditions that are now in place

- Stable YAML specs for the two example housings.
- Script generators for DXF and STEP.
- Validators that name the feature that failed.
- Generated files written under `outputs/`, with the gallery copied to `portfolio/`.

## Risks

- Tool state may differ from the files in the repository. The exercise script imports the STEP that the generator just wrote.
- MCP output still needs the independent pytest checks. A render is not a dimension check.
- Application automation for AutoCAD and SolidWorks remains tied to Windows installs.
