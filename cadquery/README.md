# build123d enclosure

`scripts/generate_step.py` is the STEP entry point. It reads a YAML spec, builds the solid with build123d, and writes `outputs/housing_v1.step` by default. `part.family` selects the enclosure or a circular plate, rectangular plate, coaxial shaft, or inside-corner bracket. A rectangular plate with no thickness is DXF only. `scripts/assembly.py` places those solids with an explicit pose in one frame. It does not add a feature and it does not solve a mate. The DN 50 closure is `python cadquery/scripts/assembly.py`.

The solid is an open-top tub:

- outer size, wall, and vertical corner fillets from `enclosure`
- cable-gland holes through the named side wall
- PCB standoffs on the inner floor, each with a pilot drilled to `hole_depth`

`scripts/enclosure.py` is the builder. `scripts/render_png.py` tessellates the solid and draws iso, front, top, and section PNGs with VTK offscreen. That render path does not need an MCP server.

```bash
python cadquery/scripts/generate_step.py
python validators/step/check_step.py
```

`python scripts/generate_all.py` also writes STL, the DXF, the PNG views, and the v1/v2 comparison.

build123d is the kernel so the same STEP can be imported by [build123d-mcp](https://github.com/pzfreo/build123d-mcp). See `mcp/README.md`.
