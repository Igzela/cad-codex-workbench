# AutoCAD / DXF

This directory contains the first executable CAD path in the repository.

- `scripts/generate_dxf.py` reads a YAML spec and writes a DXF. The enclosure drawing is unchanged. A circular plate, rectangular plate, or one bracket leg is an `OUTLINE` plus `HOLES` drawing in millimetres, with no `WALL`, `PCB`, or `STANDOFFS`. A coaxial shaft has no DXF.
- `validators/check_dxf.py` validates the generated DXF.
- `lisp/` is reserved for AutoCAD-side automation templates.

Run:

```bash
python autocad/scripts/generate_dxf.py
python autocad/validators/check_dxf.py
```
