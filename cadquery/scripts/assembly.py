"""Place existing family solids in one assembly frame.

Each instance carries an explicit pose. A pose is a translation of the
family origin plus an optional rotation in degrees, applied in the family
frame and then translated. Mates are not solved. Field checks run before
the kernel import.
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
from validators.common.fields import as_number, require_mapping, require_positive
from validators.common.iso273 import clearance_diameter_mm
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

# Frames this checker can measure on a solid. An empty set means the family
# has no single mating frame, and a mate that names one is rejected.
FRAMES = {
    "circular_plate": frozenset({"axis", "positive_face", "negative_face"}),
    "coaxial_shaft": frozenset({"axis", "positive_face", "negative_face"}),
    "rectangular_plate": frozenset({"positive_face", "negative_face"}),
    "inside_corner_bracket": frozenset(),
    "enclosure": frozenset(),
}

_FRAME_REJECTION = {
    "rectangular_plate": "rectangular_plate has cap faces and no cylindrical axis",
    "inside_corner_bracket": "inside_corner_bracket has no single axis or cap face",
    "enclosure": "enclosure has no single axis or cap face",
}


def parse_assembly(spec: dict[str, Any]) -> dict[str, Any]:
    """Return the assembly record. Raises before any CAD kernel import."""
    block = require_mapping(spec, "assembly")
    if block.get("solver") or block.get("solve"):
        raise ValueError("assembly poses are explicit; this checker does not solve mates")
    raw_parts = block.get("parts")
    if not isinstance(raw_parts, list) or not raw_parts:
        raise ValueError("assembly.parts must be a non-empty list")
    parts = []
    seen: set[str] = set()
    for index, part in enumerate(raw_parts):
        parsed = _parse_part(index, part)
        if parsed["name"] in seen:
            raise ValueError(f"assembly instance name {parsed['name']!r} is repeated")
        seen.add(parsed["name"])
        parts.append(parsed)
    names = {part["name"] for part in parts}
    grounded = block.get("grounded")
    if not isinstance(grounded, str) or not grounded:
        raise ValueError("assembly.grounded must name the one datum instance")
    if grounded not in names:
        raise ValueError(f"assembly.grounded {grounded!r} is not an instance")
    by_name = {part["name"]: part for part in parts}
    mates = _mates(block.get("mates"), by_name)
    contacts = _name_pairs(block.get("contacts"), names, "assembly.contacts")
    clearances = _clearances(block.get("clearances"), names, contacts)
    fasteners = _fasteners(block.get("fasteners"), by_name)
    return {
        "grounded": grounded,
        "parts": parts,
        "mates": mates,
        "contacts": contacts,
        "clearances": clearances,
        "fasteners": fasteners,
    }


def build_assembly(spec: dict[str, Any]):
    """Build each child with its family builder and place it at ``pose``."""
    parsed = parse_assembly(spec)
    from build123d import Compound

    solids = []
    for part in parsed["parts"]:
        solid = _BUILDERS[part["family"]](part["spec"])
        placed = placement(part["pose"]) * solid
        placed.label = part["name"]
        solids.append(placed)
    assembly = Compound(solids)
    name = spec.get("part", {}).get("name")
    if isinstance(name, str) and name:
        assembly.label = name
    return assembly


def placement(pose: dict[str, Any]):
    """Location that rotates the family frame, then translates its origin."""
    from build123d import Pos, Rot

    tx, ty, tz = pose["translate"]
    rx, ry, rz = pose["rotate_deg"]
    return Pos(tx, ty, tz) * Rot(rx, ry, rz)


def generate_assembly(
    spec_path: Path = SPEC_PATH,
    output_path: Path = OUTPUT_PATH,
) -> Path:
    """Write the assembly STEP. The file is a compound of the child solids."""
    spec = load_spec(spec_path)
    if part_family(spec) != "assembly":
        raise ValueError(f"generate_assembly requires family 'assembly', got {part_family(spec)!r}")
    compound = build_assembly(spec)
    from build123d import Unit, export_step
    from cadquery.scripts.generate_step import STEP_TIMESTAMP

    output_path.parent.mkdir(parents=True, exist_ok=True)
    export_step(compound, output_path, unit=Unit.MM, timestamp=STEP_TIMESTAMP)
    return output_path


def plain_cylinder_length(part: dict[str, Any]) -> float | None:
    """Length of a fastener that is one plain cylinder, or None."""
    family = part["family"]
    if family == "circular_plate":
        plate = parse_circular_plate(part["spec"])
        if plate["bore"] is None and not plate["holes"]:
            return plate["thickness"]
        return None
    if family == "coaxial_shaft":
        shaft = parse_coaxial_shaft(part["spec"])
        if len(shaft["segments"]) == 1 and shaft["cross_hole"] is None:
            return shaft["segments"][0]["length"]
        return None
    return None


def member_thickness(part: dict[str, Any]) -> float:
    """Thickness a stack can add. Raises when the family has no single thickness."""
    length = plain_cylinder_length(part)
    if length is not None:
        return length
    family = part["family"]
    name = part["name"]
    if family == "circular_plate":
        return parse_circular_plate(part["spec"])["thickness"]
    if family == "rectangular_plate":
        plate = parse_rectangular_plate(part["spec"])
        if plate["thickness"] is None:
            raise ValueError(f"{name} has no thickness, so it cannot be a stack member")
        return plate["thickness"]
    if family == "inside_corner_bracket":
        return parse_inside_corner_bracket(part["spec"])["thickness"]
    if family == "enclosure":
        raise ValueError(
            f"{name} is an enclosure. Wall, floor, and outer height are different numbers, "
            "so this checker will not pick a grip thickness."
        )
    if family == "coaxial_shaft":
        raise ValueError(
            f"{name} is a coaxial shaft that is not one plain cylinder. "
            "Its length is not a clamped plate thickness."
        )
    raise ValueError(f"{name} family {family!r} has no thickness this stack can add")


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
    pose = _pose(part, label)
    if family == "inside_corner_bracket" and not _rotation_is_zero(pose):
        raise ValueError(
            f"{name} is an inside_corner_bracket with a rotated pose. "
            "That family is not centrally symmetric, so a rotated pose cannot be matched "
            "to the solid. The rotation has to stay at zero."
        )
    child = {"part": {"name": name, "unit": "mm", "family": family}, family: part[family]}
    _validate_child(family, child, label)
    clearance_holes = _clearance_holes(name, family, part[family])
    return {
        "name": name,
        "family": family,
        "pose": pose,
        "spec": child,
        "clearance_holes": clearance_holes,
    }


def _pose(part: dict[str, Any], label: str) -> dict[str, tuple[float, float, float]]:
    has_pose = "pose" in part
    has_origin = "origin" in part
    if has_pose and has_origin:
        raise ValueError(f"{label} sets pose and origin; use pose")
    if not has_pose and not has_origin:
        raise ValueError(f"{label} needs a pose in the assembly frame")
    if has_origin:
        return {"translate": _vector(part["origin"], f"{label} origin"), "rotate_deg": (0.0, 0.0, 0.0)}
    pose = part["pose"]
    if not isinstance(pose, dict):
        raise ValueError(f"{label} pose must be a mapping")
    translate = _vector(pose.get("translate", [0.0, 0.0, 0.0]), f"{label} pose translate")
    rotate = _vector(pose.get("rotate_deg", [0.0, 0.0, 0.0]), f"{label} pose rotate_deg")
    return {"translate": translate, "rotate_deg": rotate}


def _vector(raw: Any, label: str) -> tuple[float, float, float]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        raise ValueError(f"{label} must be [x, y, z]")
    return (
        as_number(raw[0], f"{label} x"),
        as_number(raw[1], f"{label} y"),
        as_number(raw[2], f"{label} z"),
    )


def _rotation_is_zero(pose: dict[str, tuple[float, float, float]]) -> bool:
    return all(abs(component) <= 1e-9 for component in pose["rotate_deg"])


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


def _clearance_holes(name: str, family: str, block: dict[str, Any]) -> list[dict[str, Any]]:
    if family not in {"circular_plate", "rectangular_plate"}:
        if _has_key(block, "clearance"):
            raise ValueError(
                f"{name} is a {family}. ISO 273 is applied only to a hole the spec marks "
                "on a circular_plate or a rectangular_plate. This checker will not infer one."
            )
        return []
    found = []
    if family == "circular_plate":
        bolt = block.get("bolt_circle")
        if isinstance(bolt, dict) and bolt.get("clearance") is not None:
            found.append(_one_clearance(name, "bolt_circle", bolt.get("hole_diameter"), bolt["clearance"]))
        holes = block.get("holes") or []
        if not isinstance(holes, list):
            holes = []
        for index, hole in enumerate(holes):
            if isinstance(hole, dict) and hole.get("clearance") is not None:
                found.append(_one_clearance(name, f"hole {index}", hole.get("diameter"), hole["clearance"]))
    else:
        holes = block.get("holes") or []
        if not isinstance(holes, list):
            holes = []
        for index, hole in enumerate(holes):
            if isinstance(hole, dict) and hole.get("clearance") is not None:
                found.append(_one_clearance(name, f"hole {index}", hole.get("diameter"), hole["clearance"]))
    return found


def _one_clearance(part: str, where: str, diameter: Any, raw: Any) -> dict[str, Any]:
    label = f"{part} {where} clearance"
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be a mapping with nominal and series")
    nominal = raw.get("nominal")
    series = raw.get("series")
    if not isinstance(nominal, str) or not isinstance(series, str):
        raise ValueError(f"{label} needs nominal and series")
    # Resolve the table here so an unknown nominal fails before a kernel call.
    expected = clearance_diameter_mm(nominal, series)
    hole = require_positive(as_number(diameter, f"{label} diameter"), f"{label} diameter")
    return {
        "part": part,
        "where": where,
        "diameter": hole,
        "nominal": nominal[0].upper() + nominal[1:] if nominal[0] in {"M", "m"} else nominal,
        "series": series,
        "iso_diameter": expected,
    }


def _mates(raw: Any, by_name: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("assembly.mates must be a list")
    mates = []
    for index, mate in enumerate(raw):
        label = f"assembly.mates[{index}]"
        if not isinstance(mate, dict):
            raise ValueError(f"{label} must be a mapping")
        kind = mate.get("kind")
        if kind not in {"coincident_axes", "face_gap"}:
            raise ValueError(f"{label} kind {kind!r} is not coincident_axes or face_gap")
        left = _frame_ref(mate.get("a"), by_name, f"{label} a")
        right = _frame_ref(mate.get("b"), by_name, f"{label} b")
        record: dict[str, Any] = {"kind": kind, "a": left, "b": right}
        if kind == "face_gap":
            if "gap" not in mate:
                raise ValueError(f"{label} face_gap needs gap, in mm")
            record["gap"] = as_number(mate["gap"], f"{label} gap")
        elif "gap" in mate:
            raise ValueError(f"{label} coincident_axes has no gap")
        mates.append(record)
    return mates


def _frame_ref(raw: Any, by_name: dict[str, dict[str, Any]], label: str) -> tuple[str, str]:
    if not isinstance(raw, str) or "." not in raw:
        raise ValueError(f"{label} must be 'instance.frame', got {raw!r}")
    instance, frame = raw.split(".", 1)
    part = by_name.get(instance)
    if part is None:
        raise ValueError(f"{label} names unknown instance {instance!r}")
    allowed = FRAMES[part["family"]]
    if frame not in allowed:
        reason = _FRAME_REJECTION.get(part["family"], f"{part['family']} cannot provide frame {frame!r}")
        known = ", ".join(sorted(allowed)) if allowed else "none"
        raise ValueError(
            f"{label} frame {raw!r} cannot be measured. {reason}. Frames this checker can use: {known}."
        )
    return instance, frame


def _name_pairs(raw: Any, names: set[str], label: str) -> set[frozenset[str]]:
    if raw is None:
        return set()
    if not isinstance(raw, list):
        raise ValueError(f"{label} must be a list of pairs")
    pairs: set[frozenset[str]] = set()
    for index, pair in enumerate(raw):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"{label}[{index}] must be [instance, instance]")
        left, right = pair
        if not isinstance(left, str) or not isinstance(right, str):
            raise ValueError(f"{label}[{index}] names must be strings")
        if left == right:
            raise ValueError(f"{label}[{index}] names {left!r} twice")
        if left not in names or right not in names:
            raise ValueError(f"{label}[{index}] names an instance that is not in the assembly")
        key = frozenset((left, right))
        if key in pairs:
            raise ValueError(f"{label}[{index}] repeats a pair")
        pairs.add(key)
    return pairs


def _clearances(
    raw: Any,
    names: set[str],
    contacts: set[frozenset[str]],
) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("assembly.clearances must be a list")
    clearances = []
    seen: set[frozenset[str]] = set()
    for index, item in enumerate(raw):
        label = f"assembly.clearances[{index}]"
        if not isinstance(item, dict):
            raise ValueError(f"{label} must be a mapping")
        left = item.get("a")
        right = item.get("b")
        if not isinstance(left, str) or not isinstance(right, str):
            raise ValueError(f"{label} needs instances a and b")
        if left == right or left not in names or right not in names:
            raise ValueError(f"{label} must name two instances in the assembly")
        key = frozenset((left, right))
        if key in contacts:
            raise ValueError(
                f"{label} names {left} and {right}, which are a contact. "
                "A contact may sit at zero. A required gap is a different pair."
            )
        if key in seen:
            raise ValueError(f"{label} repeats a pair")
        seen.add(key)
        if "gap" not in item:
            raise ValueError(f"{label} needs gap, in mm")
        gap = as_number(item["gap"], f"{label} gap")
        if gap < 0:
            raise ValueError(f"{label} gap must be >= 0, got {gap}")
        clearances.append({"a": left, "b": right, "gap": gap})
    return clearances


def _fasteners(raw: Any, by_name: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("assembly.fasteners must be a list")
    fasteners = []
    for index, item in enumerate(raw):
        label = f"assembly.fasteners[{index}]"
        if not isinstance(item, dict):
            raise ValueError(f"{label} must be a mapping")
        if item.get("helix") or item.get("thread"):
            raise ValueError(
                f"{label} sets a helix or a thread. A fastener solid is a plain cylinder. "
                "A thread helix is not generated."
            )
        kind = item.get("kind", "through")
        if kind != "through":
            raise ValueError(
                f"{label} kind {kind!r} cannot be checked. Thread engagement, a blind hole, "
                "and a helix are not in the current families. A stack kind must be 'through', "
                "and the bolt must be a plain cylinder."
            )
        name = item.get("name", f"fastener_{index}")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{label} name must be a non-empty string")
        bolt_name = item.get("bolt")
        if not isinstance(bolt_name, str) or bolt_name not in by_name:
            raise ValueError(f"{label} bolt must name an instance")
        bolt = by_name[bolt_name]
        bolt_length = plain_cylinder_length(bolt)
        if bolt_length is None:
            raise ValueError(
                f"{label} bolt {bolt_name!r} is a {bolt['family']} and is not a plain cylinder. "
                "A fastener solid is one cylinder, with no bore, no hole, and no helix."
            )
        grip = _member_list(item.get("grip"), by_name, f"{label} grip", bolt_name)
        washers = _member_list(item.get("washers") or [], by_name, f"{label} washers", bolt_name)
        nut = None
        if item.get("nut") is not None:
            nut_name = item["nut"]
            if not isinstance(nut_name, str) or nut_name not in by_name:
                raise ValueError(f"{label} nut must name an instance")
            if nut_name == bolt_name:
                raise ValueError(f"{label} nut and bolt are the same instance")
            nut = {"name": nut_name, "thickness": member_thickness(by_name[nut_name])}
        if not grip:
            raise ValueError(f"{label} grip must name the clamped instances")
        fasteners.append(
            {
                "name": name,
                "bolt": bolt_name,
                "bolt_length": bolt_length,
                "grip": grip,
                "washers": washers,
                "nut": nut,
            }
        )
    return fasteners


def _member_list(raw: Any, by_name: dict[str, dict[str, Any]], label: str, bolt_name: str) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise ValueError(f"{label} must be a list of instance names")
    members = []
    for index, name in enumerate(raw):
        if not isinstance(name, str) or name not in by_name:
            raise ValueError(f"{label}[{index}] must name an instance")
        if name == bolt_name:
            raise ValueError(f"{label}[{index}] is the bolt. The bolt length is not part of the grip.")
        members.append({"name": name, "thickness": member_thickness(by_name[name])})
    return members


def _has_key(value: Any, key: str) -> bool:
    if isinstance(value, dict):
        if key in value:
            return True
        return any(_has_key(item, key) for item in value.values())
    if isinstance(value, list):
        return any(_has_key(item, key) for item in value)
    return False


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
