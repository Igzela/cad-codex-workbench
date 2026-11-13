# Overview

This workbench organizes CAD automation around a repeatable loop. A YAML spec is the source of truth. Generators write CAD files. Validators check those files and make the next edit specific.

The executable Linux path is an electronics enclosure:

spec YAML → DXF (`ezdxf`) and STEP (build123d) → dimension checks → PNG views.

`python scripts/generate_all.py` runs that path for `housing_v1` and `housing_v2`. The measured results are in the README and in `portfolio/measurements.json`.

SolidWorks VBA, SolidWorks C#, AutoCAD COM, and AutoLISP stay Windows-only notes. They are not implemented here.

## Design boundaries

- Keep generators small and spec-driven.
- Keep generated files in `outputs/`. The README gallery is the committed copy in `portfolio/`.
- Add validators before describing output quality.
- Document platform limits, especially SolidWorks and AutoCAD COM.
