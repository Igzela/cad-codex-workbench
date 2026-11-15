"""Generate DXF, STEP, STL, and PNG outputs for the example housings.

One command for a clean environment:

    python scripts/generate_all.py

Runtime files land in ``outputs/``. The same STEP, DXF, PNG, and measurement
files are copied to ``portfolio/`` so the README can show a committed snapshot.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from autocad.scripts.generate_dxf import generate_dxf
from cadquery.scripts.enclosure import build_enclosure
from cadquery.scripts.generate_step import (
    STEP_TIMESTAMP,
    STL_ANGULAR_TOLERANCE,
    STL_LINEAR_TOLERANCE_MM,
    generate_step,
)
from cadquery.scripts.render_png import comparison_caption, render_comparison, render_enclosure_views
from validators.common.spec_loader import load_spec
from validators.step.check_step import measure_step
from validators.step.check_stl import check_stl_vertex_box


OUTPUT_DIR = REPO_ROOT / "outputs"
PORTFOLIO_DIR = REPO_ROOT / "portfolio"
HOUSING_V1 = REPO_ROOT / "specs/examples/housing_v1.yaml"
HOUSING_V2 = REPO_ROOT / "specs/examples/housing_v2.yaml"

PORTFOLIO_NAMES = [
    "housing_v1.dxf",
    "housing_v1.step",
    "housing_v1_iso.png",
    "housing_v1_front.png",
    "housing_v1_top.png",
    "housing_v1_section.png",
    "housing_v2.dxf",
    "housing_v2.step",
    "housing_v2_iso.png",
    "comparison_v1_v2.png",
    "measurements.json",
]


def _relative(path: str) -> str:
    candidate = Path(path)
    try:
        return str(candidate.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(candidate)


def _round_report(report: dict) -> dict:
    def round_numbers(value):
        if isinstance(value, float):
            rounded = round(value, 6)
            return 0.0 if rounded == 0.0 else rounded
        if isinstance(value, list):
            return [round_numbers(item) for item in value]
        if isinstance(value, dict):
            return {key: round_numbers(item) for key, item in value.items()}
        return value

    rounded = round_numbers(report)
    if "spec_path" in rounded:
        rounded["spec_path"] = _relative(rounded["spec_path"])
    if "step_path" in rounded:
        rounded["step_path"] = _relative(rounded["step_path"])
    rounded["volume_mm3_display"] = f"{report['volume_mm3']:.3f}"
    rounded["expected_volume_mm3_display"] = f"{report['expected_volume_mm3']:.3f}"
    size = report["bounding_box_mm"]["size"]
    rounded["bounding_box_size_display"] = f"{size[0]:.3f} x {size[1]:.3f} x {size[2]:.3f}"
    return rounded


def generate_all(output_dir: Path = OUTPUT_DIR, portfolio_dir: Path = PORTFOLIO_DIR) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    generate_dxf(HOUSING_V1, output_dir / "housing_v1.dxf")
    generate_dxf(HOUSING_V2, output_dir / "housing_v2.dxf")
    generate_step(HOUSING_V1, output_dir / "housing_v1.step", output_dir / "housing_v1.stl")
    generate_step(HOUSING_V2, output_dir / "housing_v2.step", output_dir / "housing_v2.stl")

    part_v1 = build_enclosure(load_spec(HOUSING_V1))
    part_v2 = build_enclosure(load_spec(HOUSING_V2))
    views_v1 = render_enclosure_views(part_v1, output_dir, "housing_v1")
    views_v2 = render_enclosure_views(part_v2, output_dir, "housing_v2")
    render_comparison(
        views_v1["iso"],
        views_v2["iso"],
        comparison_caption(load_spec(HOUSING_V1)),
        comparison_caption(load_spec(HOUSING_V2)),
        output_dir / "comparison_v1_v2.png",
    )

    import build123d
    import vtk

    v1 = _round_report(measure_step(HOUSING_V1, output_dir / "housing_v1.step"))
    v2 = _round_report(measure_step(HOUSING_V2, output_dir / "housing_v2.step"))
    stl_errors = {
        name: check_stl_vertex_box(
            output_dir / f"{name}.step",
            output_dir / f"{name}.stl",
            STL_LINEAR_TOLERANCE_MM,
        )
        for name in ("housing_v1", "housing_v2")
    }
    if v1["errors"] or v2["errors"] or any(stl_errors.values()):
        raise RuntimeError(
            {
                "housing_v1": v1["errors"],
                "housing_v2": v2["errors"],
                "stl": {name: errors for name, errors in stl_errors.items() if errors},
            }
        )

    measurements = {
        "unit": "mm",
        "step_timestamp": STEP_TIMESTAMP,
        "build123d": build123d.__version__,
        "vtk": vtk.vtkVersion.GetVTKVersion(),
        "linear_tolerance_mm": v1["tolerances"]["linear_mm"],
        "diameter_tolerance_mm": v1["tolerances"]["diameter_mm"],
        "volume_tolerance_mm3": v1["tolerances"]["volume_mm3"],
        "stl_linear_tolerance_mm": STL_LINEAR_TOLERANCE_MM,
        "stl_angular_tolerance": STL_ANGULAR_TOLERANCE,
        "section_y_fraction": 0.65,
        "parts": {"housing_v1": v1, "housing_v2": v2},
    }
    measurements_path = output_dir / "measurements.json"
    measurements_path.write_text(json.dumps(measurements, indent=2) + "\n", encoding="utf-8")

    portfolio_dir.mkdir(parents=True, exist_ok=True)
    for name in PORTFOLIO_NAMES:
        shutil.copy2(output_dir / name, portfolio_dir / name)
    return measurements


def main() -> None:
    measurements = generate_all()
    v1 = measurements["parts"]["housing_v1"]
    print(f"build123d {measurements['build123d']}, VTK {measurements['vtk']}")
    print(
        "housing_v1 volume "
        f"{v1['volume_mm3_display']} mm^3, "
        f"bbox {v1['bounding_box_size_display']} mm"
    )
    print(f"Wrote outputs to {OUTPUT_DIR.relative_to(REPO_ROOT)} and {PORTFOLIO_DIR.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
