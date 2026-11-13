# build123d-mcp

The measure-and-render loop uses the existing server [pzfreo/build123d-mcp](https://github.com/pzfreo/build123d-mcp). This directory does not contain a server implementation.

The version exercised in this repo is **0.3.91**. `health_check` reported PNG, SVG, STEP, and STL export working, `validate` returned PASS on `housing_v1.step`, and `measure` reported volume 65065.2821 mm³ with bounding box 120.0 × 80.0 × 35.0 mm. The record is `portfolio/mcp_summary.json`.

## Client config

`client.mcp.json` is a stdio snippet for Cursor, Claude Code, or another MCP client. The upstream project documents the same command:

```json
{
  "mcpServers": {
    "build123d-mcp": {
      "command": "uv",
      "args": ["tool", "run", "--python", "3.12", "build123d-mcp@latest"]
    }
  }
}
```

If the package is already installed, the command can be `build123d-mcp` with no arguments. Check it with:

```bash
build123d-mcp --version
```

## Exercise the server on a generated STEP

```bash
python scripts/generate_all.py
python scripts/exercise_mcp.py
```

`scripts/exercise_mcp.py` speaks newline-delimited JSON-RPC, which is the stdio framing in MCP Python SDK 2.x (the SDK build123d-mcp 0.3.91 uses). It calls:

1. `health_check`
2. `import_cad_file` on `outputs/housing_v1.step`
3. `measure`
4. `validate`
5. `render_view` (`direction=iso`, `azimuth=-40`, `elevation=55`)
6. `execute` with `find_holes()` and `find_bosses()`

The full tool text stays in `outputs/mcp_feedback.json`. The numeric summary and the server PNG are copied to `portfolio/`.

CI does not start this server. The committed gallery PNGs are drawn by `cadquery/scripts/render_png.py` with VTK offscreen, which is the path `.github/workflows/cad.yml` runs.

## What the server measured on housing_v1

From `portfolio/mcp_summary.json`:

- Volume 65065.2821 mm³
- Center of mass (60.0932, 40.0, 11.2158) mm
- Four bosses, diameter 5.0 mm, height 8.0 mm
- Four pilot holes, diameter 2.6 mm, depth 9.5 mm
- Through holes diameter 12.0 mm and 10.0 mm, depth 3.0 mm, at z = 17.5 mm

Those hole depths and diameters match `specs/examples/housing_v1.yaml`.
