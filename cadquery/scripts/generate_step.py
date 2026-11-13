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

from cadquery.scripts.enclosure import build_enclosure
from validators.common.spec_loader import load_spec


SPEC_PATH = REPO_ROOT / "specs/examples/housing_v1.yaml"
OUTPUT_PATH = REPO_ROOT / "outputs/housing_v1.step"
# Fixed timestamp so repeated exports of an unchanged solid stay byte-stable.
STEP_TIMESTAMP = "2026-11-13T00:00:00"


def generate_step(
    spec_path: Path = SPEC_PATH,
    output_path: Path = OUTPUT_PATH,
    stl_path: Path | None = None,
) -> Path:
    """Build the enclosure and write STEP. Optionally write STL too."""
    spec = load_spec(spec_path)
    try:
        from build123d import Unit, export_step, export_stl
    except ImportError as exc:
        raise RuntimeError(
            "build123d is not installed. Install the requirements.txt dependencies "
            "to enable STEP generation; the flow is spec -> build123d solid -> STEP."
        ) from exc

    solid = build_enclosure(spec)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    export_step(solid, output_path, unit=Unit.MM, timestamp=STEP_TIMESTAMP)
    if stl_path is not None:
        stl_path.parent.mkdir(parents=True, exist_ok=True)
        export_stl(solid, stl_path, tolerance=0.05, angular_tolerance=0.2)
    return output_path


if __name__ == "__main__":
    generated = generate_step()
    print(f"Generated {generated.relative_to(REPO_ROOT)}")
