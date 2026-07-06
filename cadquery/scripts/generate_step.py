from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from validators.common.spec_loader import load_spec


SPEC_PATH = REPO_ROOT / "specs/examples/housing_v1.yaml"
OUTPUT_PATH = REPO_ROOT / "outputs/housing_v1.step"


def generate_step(spec_path: Path = SPEC_PATH, output_path: Path = OUTPUT_PATH) -> Path:
    """Skeleton for future CadQuery/build123d STEP generation."""
    spec = load_spec(spec_path)
    try:
        import cadquery as cq  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "CadQuery is not installed. Install cadquery to enable STEP generation; "
            "the intended flow is spec -> cq.Workplane model -> exporters.export(..., STEP)."
        ) from exc

    enclosure = spec["enclosure"]
    width = float(enclosure["outer_width"])
    height = float(enclosure["outer_height"])
    depth = float(enclosure["outer_depth"])

    # TODO: Add shelling, corner fillets, cable gland holes, PCB standoffs, and validation.
    model = cq.Workplane("XY").box(width, height, depth)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cq.exporters.export(model, str(output_path))
    return output_path


if __name__ == "__main__":
    generated = generate_step()
    print(f"Generated {generated.relative_to(REPO_ROOT)}")
