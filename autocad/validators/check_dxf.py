from pathlib import Path
import sys

import ezdxf


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from validators.common.spec_loader import load_spec, part_family


SPEC_PATH = REPO_ROOT / "specs/examples/housing_v1.yaml"
DXF_PATH = REPO_ROOT / "outputs/housing_v1.dxf"
EXPECTED_LAYERS = {"OUTLINE", "WALL", "HOLES", "PCB", "STANDOFFS"}


def validate_dxf(spec_path: Path = SPEC_PATH, dxf_path: Path = DXF_PATH) -> list[str]:
    spec = load_spec(spec_path)
    family = part_family(spec)
    if family == "circular_plate":
        from validators.circular_plate import validate_circular_plate_dxf

        return validate_circular_plate_dxf(spec_path, dxf_path)
    if family == "rectangular_plate":
        from validators.rectangular_plate import validate_rectangular_plate_dxf

        return validate_rectangular_plate_dxf(spec_path, dxf_path)
    if family == "inside_corner_bracket":
        from validators.inside_corner_bracket import validate_bracket_dxf

        return validate_bracket_dxf(spec_path, dxf_path)
    if family == "shaft_in_pillow_blocks":
        from validators.shaft_in_pillow_blocks import validate_shaft_support_dxf

        return validate_shaft_support_dxf(spec_path, dxf_path)
    if family != "enclosure":
        return [f"part family {family!r} has no DXF output"]
    return _validate_enclosure_dxf(spec, dxf_path)


def _validate_enclosure_dxf(spec: dict, dxf_path: Path) -> list[str]:
    errors: list[str] = []
    if not dxf_path.exists():
        return [f"DXF file does not exist: {dxf_path}"]

    try:
        doc = ezdxf.readfile(dxf_path)
    except ezdxf.DXFError as exc:
        return [f"DXF could not be parsed: {exc}"]

    layers = {layer.dxf.name for layer in doc.layers}
    missing_layers = EXPECTED_LAYERS - layers
    if missing_layers:
        errors.append(f"Missing layers: {sorted(missing_layers)}")

    msp = doc.modelspace()
    circles = list(msp.query("CIRCLE"))
    expected_circles = len(spec["cable_gland_holes"]) + len(spec["pcb"]["standoffs"]["positions"]) * 2
    if len(circles) != expected_circles:
        errors.append(f"Expected {expected_circles} circles, found {len(circles)}")

    extents = _rough_extents(msp, layers={"OUTLINE"})
    if extents is None:
        errors.append("Could not compute rough drawing extents")
    else:
        min_x, min_y, max_x, max_y = extents
        expected_width = float(spec["enclosure"]["outer_width"])
        expected_height = float(spec["enclosure"]["outer_height"])
        tolerance = 0.5
        if abs(min_x - 0.0) > tolerance or abs(min_y - 0.0) > tolerance:
            errors.append(f"Expected minimum corner near (0, 0), found ({min_x:.3f}, {min_y:.3f})")
        if abs(max_x - expected_width) > tolerance or abs(max_y - expected_height) > tolerance:
            errors.append(
                f"Expected max corner near ({expected_width}, {expected_height}), "
                f"found ({max_x:.3f}, {max_y:.3f})"
            )

    return errors


def _rough_extents(modelspace, layers: set[str] | None = None) -> tuple[float, float, float, float] | None:
    xs: list[float] = []
    ys: list[float] = []
    for entity in modelspace:
        if layers is not None and entity.dxf.layer not in layers:
            continue
        entity_type = entity.dxftype()
        if entity_type == "LWPOLYLINE":
            for point in entity.get_points("xy"):
                xs.append(float(point[0]))
                ys.append(float(point[1]))
        elif entity_type in {"CIRCLE", "ARC"}:
            center = entity.dxf.center
            radius = float(entity.dxf.radius)
            xs.extend([float(center.x) - radius, float(center.x) + radius])
            ys.extend([float(center.y) - radius, float(center.y) + radius])

    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs), max(ys)


if __name__ == "__main__":
    validation_errors = validate_dxf()
    if validation_errors:
        for error in validation_errors:
            print(f"ERROR: {error}")
        raise SystemExit(1)
    print(f"Validated {DXF_PATH.relative_to(REPO_ROOT)}")
