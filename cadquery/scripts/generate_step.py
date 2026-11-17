"""Generate a STEP solid for the enclosure spec.

The historical entry point lived here as a CadQuery box placeholder. The solid
is now built with build123d so the same kernel can be measured by
build123d-mcp. The function name, default spec, and default ``outputs/`` path
are unchanged.
"""

from __future__ import annotations

from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadquery.scripts.assembly import build_assembly
from cadquery.scripts.circular_plate import build_circular_plate
from cadquery.scripts.coaxial_shaft import build_coaxial_shaft
from cadquery.scripts.enclosure import build_enclosure
from cadquery.scripts.inside_corner_bracket import build_inside_corner_bracket
from cadquery.scripts.rectangular_plate import build_rectangular_plate, parse_rectangular_plate
from cadquery.scripts.shaft_in_pillow_blocks import build_shaft_in_pillow_blocks
from validators.common.spec_loader import load_spec, part_family


SPEC_PATH = REPO_ROOT / "specs/examples/housing_v1.yaml"
OUTPUT_PATH = REPO_ROOT / "outputs/housing_v1.step"
# Fixed timestamp so repeated exports of an unchanged solid stay byte-stable.
STEP_TIMESTAMP = "2026-11-13T00:00:00"
# Chord tolerances for the STL mesher. Linear is millimetres; angular is radians.
STL_LINEAR_TOLERANCE_MM = 0.05
STL_ANGULAR_TOLERANCE = 0.2


def build_solid(spec: dict):
    """Build the solid for a loaded spec. Field errors happen before the kernel import."""
    family = part_family(spec)
    if family == "kerosene_cooler":
        from cadquery.scripts.kerosene_cooler import build_kerosene_cooler
        return build_kerosene_cooler(spec)
    if family == "enclosure":
        return build_enclosure(spec)
    if family == "circular_plate":
        return build_circular_plate(spec)
    if family == "rectangular_plate":
        if parse_rectangular_plate(spec)["thickness"] is None:
            raise ValueError("rectangular_plate has no thickness; write DXF only, not STEP")
        return build_rectangular_plate(spec)
    if family == "coaxial_shaft":
        return build_coaxial_shaft(spec)
    if family == "inside_corner_bracket":
        return build_inside_corner_bracket(spec)
    if family == "assembly":
        return build_assembly(spec)
    if family == "shaft_in_pillow_blocks":
        return build_shaft_in_pillow_blocks(spec)
    raise ValueError(f"part family {family!r} has no STEP output")


def generate_step(
    spec_path: Path = SPEC_PATH,
    output_path: Path = OUTPUT_PATH,
    stl_path: Path | None = None,
) -> Path:
    """Build the spec's solid and write STEP. Optionally write STL too."""
    spec = load_spec(spec_path)
    if part_family(spec) == "rectangular_plate" and parse_rectangular_plate(spec)["thickness"] is None:
        raise ValueError("rectangular_plate has no thickness; write DXF only, not STEP")
    try:
        from build123d import Unit, export_step, export_stl
    except ImportError as exc:
        raise RuntimeError(
            "build123d is not installed. Install the requirements.txt dependencies "
            "to enable STEP generation; the flow is spec -> build123d solid -> STEP."
        ) from exc

    solid = build_solid(spec)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    export_step(solid, output_path, unit=Unit.MM, timestamp=STEP_TIMESTAMP)
    if stl_path is not None:
        stl_path.parent.mkdir(parents=True, exist_ok=True)
        export_stl(
            solid,
            stl_path,
            tolerance=STL_LINEAR_TOLERANCE_MM,
            angular_tolerance=STL_ANGULAR_TOLERANCE,
        )
    return output_path


if __name__ == "__main__":
    generated = generate_step()
    print(f"Generated {generated.relative_to(REPO_ROOT)}")
