# AutoCAD / DXF

This directory contains the first executable CAD path in the repository.

- `scripts/generate_dxf.py` reads the housing YAML spec and writes a DXF.
- `validators/check_dxf.py` validates the generated DXF.
- `lisp/` is reserved for AutoCAD-side automation templates.

Run:

```bash
python autocad/scripts/generate_dxf.py
python autocad/validators/check_dxf.py
```
