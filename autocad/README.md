# AutoCAD / DXF

This directory contains the first executable CAD path in the repository.

- `scripts/generate_dxf.py` reads a YAML spec and writes a DXF. The enclosure `OUTLINE` and `WALL` are each one closed `LWPOLYLINE` with quarter-circle bulges. The wall loop is inset by the wall thickness, and its corner radius is `corner_radius - wall_thickness`. A circular plate, rectangular plate, or one bracket leg is an `OUTLINE` plus `HOLES` drawing in millimetres, with no `WALL`, `PCB`, or `STANDOFFS`. A coaxial shaft has no DXF.
- `validators/check_dxf.py` validates the generated DXF.
- `lisp/` is reserved for AutoCAD-side automation templates.

Run:

```bash
python autocad/scripts/generate_dxf.py
python autocad/validators/check_dxf.py
```
