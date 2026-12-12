from pathlib import Path
import math
import sys

import ezdxf


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from validators.common.dxf_rules import normalize_xy_profiles
from validators.common.geometry import bulge_radius
from validators.common.reporting import ENCLOSURE_NOT_RUN, check_close, print_geometry_report
from validators.common.spec_loader import load_spec, part_family


SPEC_PATH = REPO_ROOT / "specs/examples/housing_v1.yaml"
DXF_PATH = REPO_ROOT / "outputs/housing_v1.dxf"
EXPECTED_LAYERS = {"OUTLINE", "WALL", "HOLES", "PCB", "STANDOFFS"}
LINEAR_TOL_MM = 0.05
DIAMETER_TOL_MM = 0.05
TOLERANCES = [
    f"linear ±{LINEAR_TOL_MM:g} mm",
    f"diameter ±{DIAMETER_TOL_MM:g} mm",
]
CHECKS = [
    "DXF file exists",
    "DXF parses",
    "millimetre units",
    "layers OUTLINE, WALL, HOLES, PCB, STANDOFFS",
    "closed OUTLINE and WALL polylines with bulges",
    "outline and wall corner radii",
    "wall inset",
    "PCB origin and size",
    "HOLES centres and diameters",
    "STANDOFFS centres and diameters",
    "no repeated (layer, center, diameter)",
    "no separate ARC entities",
]


def validate_dxf(spec_path: Path = SPEC_PATH, dxf_path: Path = DXF_PATH) -> list[str]:
    spec = load_spec(spec_path)
    family = part_family(spec)
    if family == "kerosene_cooler":
        from validators.kerosene_cooler import validate_cooler_dxf
        return validate_cooler_dxf(spec_path, dxf_path)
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
    return _validate_enclosure_dxf(spec, spec_path, dxf_path)


def _validate_enclosure_dxf(spec: dict, spec_path: Path, dxf_path: Path) -> list[str]:
    errors: list[str] = []
    measured: list[str] = []
    if not dxf_path.exists():
        errors.append(f"DXF file does not exist: {dxf_path}")
        _report(spec_path, errors, measured, CHECKS[:1])
        return errors

    try:
        doc = ezdxf.readfile(dxf_path)
    except ezdxf.DXFError as exc:
        errors.append(f"DXF could not be parsed: {exc}")
        _report(spec_path, errors, measured, CHECKS[:2])
        return errors

    insunits = int(doc.header.get("$INSUNITS", 0))
    if insunits != 4:
        errors.append(f"DXF $INSUNITS is {insunits}; expected 4 (millimetres)")

    layers = {layer.dxf.name for layer in doc.layers}
    missing_layers = EXPECTED_LAYERS - layers
    if missing_layers:
        errors.append(f"Missing layers: {sorted(missing_layers)}")

    modelspace = doc.modelspace()
    normalize_xy_profiles(modelspace, errors)
    arcs = list(modelspace.query("ARC"))
    if arcs:
        errors.append(
            f"corner arcs must be bulges on the closed LWPOLYLINE, not separate ARC entities; found {len(arcs)}"
        )
    unexpected = sorted(
        {entity.dxftype() for entity in modelspace if entity.dxftype() not in {"LWPOLYLINE", "CIRCLE"}}
    )
    if unexpected:
        errors.append(f"expected polylines and circles, found {unexpected}")

    enclosure = spec["enclosure"]
    width = float(enclosure["outer_width"])
    height = float(enclosure["outer_height"])
    wall = float(enclosure["wall_thickness"])
    corner_radius = float(enclosure["corner_radius"])
    _check_loop(
        errors,
        measured,
        _one_polyline(errors, modelspace, "OUTLINE"),
        "outline",
        0.0,
        0.0,
        width,
        height,
        corner_radius,
    )
    _check_loop(
        errors,
        measured,
        _one_polyline(errors, modelspace, "WALL"),
        "wall",
        wall,
        wall,
        width - 2.0 * wall,
        height - 2.0 * wall,
        corner_radius - wall,
    )
    _check_pcb(errors, measured, spec, _one_polyline(errors, modelspace, "PCB"))

    circles = list(modelspace.query("CIRCLE"))
    for circle in circles:
        if circle.dxf.layer not in {"HOLES", "STANDOFFS"}:
            errors.append(f"CIRCLE on layer {circle.dxf.layer}")
    _reject_repeated_circles(errors, circles)

    pcb = spec["pcb"]
    standoffs = pcb["standoffs"]
    hole_targets = []
    for hole in spec["cable_gland_holes"]:
        center = hole["center"]
        hole_targets.append(
            {
                "label": f"cable hole {hole.get('id', 'unnamed')}",
                "center": (float(center[0]), float(center[1])),
                "diameter": float(hole["diameter"]),
            }
        )
    for index, position in enumerate(standoffs["positions"]):
        hole_targets.append(
            {
                "label": f"pilot {index}",
                "center": (float(position[0]), float(position[1])),
                "diameter": float(standoffs["hole_diameter"]),
            }
        )
    boss_targets = [
        {
            "label": f"standoff {index}",
            "center": (float(position[0]), float(position[1])),
            "diameter": float(standoffs["diameter"]),
        }
        for index, position in enumerate(standoffs["positions"])
    ]
    hole_circles = [circle for circle in circles if circle.dxf.layer == "HOLES"]
    boss_circles = [circle for circle in circles if circle.dxf.layer == "STANDOFFS"]
    _assign_circles(errors, hole_circles, hole_targets)
    _assign_circles(errors, boss_circles, boss_targets)
    measured.append(f"HOLES {len(hole_circles)}")
    measured.append(f"STANDOFFS {len(boss_circles)}")
    _report(spec_path, errors, measured)
    return errors


def _report(spec_path: Path, errors: list[str], measured: list[str], checks: list[str] | None = None) -> None:
    print_geometry_report(
        spec_path,
        TOLERANCES,
        CHECKS if checks is None else checks,
        errors,
        measured,
        not_run=ENCLOSURE_NOT_RUN,
    )


def _one_polyline(errors: list[str], modelspace, layer: str):
    found = [
        entity
        for entity in modelspace
        if entity.dxftype() == "LWPOLYLINE" and entity.dxf.layer == layer
    ]
    if len(found) != 1:
        errors.append(f"expected 1 {layer} LWPOLYLINE, found {len(found)}")
        return None
    if not found[0].closed:
        errors.append(f"{layer} LWPOLYLINE is not closed")
        return None
    return found[0]


def _check_loop(errors, measured, entity, label: str, min_x: float, min_y: float, width: float, height: float, radius: float) -> None:
    if entity is None:
        return
    points = [(float(point[0]), float(point[1]), float(point[2])) for point in entity.get_points("xyb")]
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    check_close(errors, f"{label} min x", min(xs), min_x, LINEAR_TOL_MM, "mm")
    check_close(errors, f"{label} min y", min(ys), min_y, LINEAR_TOL_MM, "mm")
    check_close(errors, f"{label} width", max(xs) - min(xs), width, LINEAR_TOL_MM, "mm")
    check_close(errors, f"{label} height", max(ys) - min(ys), height, LINEAR_TOL_MM, "mm")
    measured.append(
        f"{label} {max(xs) - min(xs):.4f} x {max(ys) - min(ys):.4f} mm "
        f"from ({min(xs):.4f}, {min(ys):.4f})"
    )
    radii = []
    for index, point in enumerate(points):
        if abs(point[2]) <= 1e-9:
            continue
        nxt = points[(index + 1) % len(points)]
        radii.append(bulge_radius((point[0], point[1]), (nxt[0], nxt[1]), point[2]))
    if len(radii) != 4:
        errors.append(f"expected 4 {label} corner bulges, found {len(radii)}")
    for index, measured_radius in enumerate(radii, start=1):
        check_close(errors, f"{label} corner radius {index}", measured_radius, radius, LINEAR_TOL_MM, "mm")
    if radii:
        measured.append(f"{label} corner radius " + ", ".join(f"{value:.4f}" for value in radii) + " mm")


def _check_pcb(errors, measured, spec: dict, entity) -> None:
    if entity is None:
        return
    origin = spec["pcb"]["origin"]
    size = spec["pcb"]["size"]
    points = [(float(point[0]), float(point[1])) for point in entity.get_points("xy")]
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    check_close(errors, "PCB origin x", min(xs), float(origin[0]), LINEAR_TOL_MM, "mm")
    check_close(errors, "PCB origin y", min(ys), float(origin[1]), LINEAR_TOL_MM, "mm")
    check_close(errors, "PCB width", max(xs) - min(xs), float(size[0]), LINEAR_TOL_MM, "mm")
    check_close(errors, "PCB height", max(ys) - min(ys), float(size[1]), LINEAR_TOL_MM, "mm")
    measured.append(
        f"PCB {max(xs) - min(xs):.4f} x {max(ys) - min(ys):.4f} mm "
        f"at ({min(xs):.4f}, {min(ys):.4f})"
    )


def _reject_repeated_circles(errors: list[str], circles) -> None:
    seen: set[tuple] = set()
    for circle in circles:
        center = circle.dxf.center
        key = (
            circle.dxf.layer,
            round(float(center.x), 4),
            round(float(center.y), 4),
            round(2.0 * float(circle.dxf.radius), 4),
        )
        if key in seen:
            errors.append(
                f"repeated (layer, center, diameter) on {key[0]} "
                f"at ({key[1]:.4f}, {key[2]:.4f}) diameter {key[3]:.4f} mm"
            )
        seen.add(key)


def _assign_circles(errors: list[str], circles, expected: list[dict]) -> None:
    remaining = list(circles)
    for item in expected:
        target_x, target_y = item["center"]
        if not remaining:
            errors.append(f"{item['label']}: no circle within {LINEAR_TOL_MM:g} mm of ({target_x:.4f}, {target_y:.4f})")
            continue
        match = min(
            remaining,
            key=lambda entity: math.hypot(
                float(entity.dxf.center.x) - target_x,
                float(entity.dxf.center.y) - target_y,
            ),
        )
        distance = math.hypot(float(match.dxf.center.x) - target_x, float(match.dxf.center.y) - target_y)
        if distance > LINEAR_TOL_MM:
            errors.append(
                f"{item['label']}: no circle within {LINEAR_TOL_MM:g} mm of ({target_x:.4f}, {target_y:.4f})"
            )
            continue
        remaining.remove(match)
        center = match.dxf.center
        check_close(errors, f"{item['label']} center x", float(center.x), target_x, LINEAR_TOL_MM, "mm")
        check_close(errors, f"{item['label']} center y", float(center.y), target_y, LINEAR_TOL_MM, "mm")
        check_close(
            errors,
            f"{item['label']} diameter",
            2.0 * float(match.dxf.radius),
            item["diameter"],
            DIAMETER_TOL_MM,
            "mm",
        )
    for extra in remaining:
        center = extra.dxf.center
        errors.append(
            f"unexpected {extra.dxf.layer} circle at ({float(center.x):.4f}, {float(center.y):.4f}) "
            f"diameter {2.0 * float(extra.dxf.radius):.4f} mm"
        )


if __name__ == "__main__":
    if validate_dxf():
        raise SystemExit(1)
