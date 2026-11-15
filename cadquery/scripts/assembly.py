"""Place existing family solids. Does not add a new solid feature.

``origin`` is the family's local origin in millimetres. A circular plate's
origin is the plate axis at the mid-plane. Field checks run before the kernel
import.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadquery.scripts.circular_plate import build_circular_plate, parse_circular_plate
from cadquery.scripts.coaxial_shaft import build_coaxial_shaft, parse_coaxial_shaft
from cadquery.scripts.enclosure import build_enclosure
from cadquery.scripts.inside_corner_bracket import build_inside_corner_bracket, parse_inside_corner_bracket
from cadquery.scripts.rectangular_plate import build_rectangular_plate, parse_rectangular_plate
from validators.common.fields import as_number, require_mapping
from validators.common.spec_loader import load_spec, part_family


SPEC_PATH = REPO_ROOT / "specs/assemblies/dn50_pn16_flange_closure.yaml"
OUTPUT_PATH = REPO_ROOT / "outputs/dn50_pn16_flange_closure.step"

PLACEABLE = (
    "circular_plate",
    "rectangular_plate",
    "coaxial_shaft",
    "inside_corner_bracket",
    "enclosure",
)


def parse_assembly(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Return one record per child. Raises before any CAD kernel import."""
    block = require_mapping(spec, "assembly")
    raw_parts = block.get("parts")
    if not isinstance(raw_parts, list) or not raw_parts:
        raise ValueError("assembly.parts must be a non-empty list")
    parsed = []
    for index, part in enumerate(raw_parts):
        parsed.append(_parse_part(index, part))
    return parsed


def build_assembly(spec: dict[str, Any]):
    """Build each child with its family builder and translate it to ``origin``."""
    parts = parse_assembly(spec)
    from build123d import Compound, Pos

    solids = []
    for part in parts:
        solid = _BUILDERS[part["family"]](part["spec"])
        origin = part["origin"]
        placed = Pos(origin[0], origin[1], origin[2]) * solid
        placed.label = part["name"]
        solids.append(placed)
    assembly = Compound(solids)
    name = spec.get("part", {}).get("name")
    if isinstance(name, str) and name:
        assembly.label = name
    return assembly


def generate_assembly(
    spec_path: Path = SPEC_PATH,
    output_path: Path = OUTPUT_PATH,
) -> Path:
    """Write the assembly STEP. The file is a compound of the child solids."""
    spec = load_spec(spec_path)
    if part_family(spec) != "assembly":
        raise ValueError(f"generate_assembly requires family 'assembly', got {part_family(spec)!r}")
    from build123d import Unit, export_step
    from cadquery.scripts.generate_step import STEP_TIMESTAMP

    compound = build_assembly(spec)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    export_step(compound, output_path, unit=Unit.MM, timestamp=STEP_TIMESTAMP)
    return output_path


def _parse_part(index: int, part: Any) -> dict[str, Any]:
    label = f"assembly part {index}"
    if not isinstance(part, dict):
        raise ValueError(f"{label} must be a mapping")
    family = part.get("family")
    if family not in PLACEABLE:
        supported = ", ".join(PLACEABLE)
        raise ValueError(f"{label} family {family!r} cannot be placed; placeable families are {supported}")
    if family not in part or not isinstance(part[family], dict):
        raise ValueError(f"{label} is missing the {family} mapping")
    name = part.get("name", f"part_{index}")
    if not isinstance(name, str) or not name:
        raise ValueError(f"{label} name must be a non-empty string")
    origin = _origin(part.get("origin", [0.0, 0.0, 0.0]), label)
    child = {"part": {"name": name, "unit": "mm", "family": family}, family: part[family]}
    _validate_child(family, child, label)
    return {"name": name, "family": family, "origin": origin, "spec": child}


def _origin(raw: Any, label: str) -> tuple[float, float, float]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        raise ValueError(f"{label} origin must be [x, y, z] in mm")
    return (
        as_number(raw[0], f"{label} origin x"),
        as_number(raw[1], f"{label} origin y"),
        as_number(raw[2], f"{label} origin z"),
    )


def _validate_child(family: str, child: dict[str, Any], label: str) -> None:
    if family == "circular_plate":
        parse_circular_plate(child)
        return
    if family == "rectangular_plate":
        plate = parse_rectangular_plate(child)
        if plate["thickness"] is None:
            raise ValueError(f"{label} rectangular_plate has no thickness; an assembly needs a solid")
        return
    if family == "coaxial_shaft":
        parse_coaxial_shaft(child)
        return
    if family == "inside_corner_bracket":
        parse_inside_corner_bracket(child)
        return
    if "enclosure" not in child:
        raise ValueError(f"{label} is missing the enclosure mapping")


_BUILDERS = {
    "circular_plate": build_circular_plate,
    "rectangular_plate": build_rectangular_plate,
    "coaxial_shaft": build_coaxial_shaft,
    "inside_corner_bracket": build_inside_corner_bracket,
    "enclosure": build_enclosure,
}


if __name__ == "__main__":
    generated = generate_assembly()
    print(f"Generated {generated.relative_to(REPO_ROOT)}")
