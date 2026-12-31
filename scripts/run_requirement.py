"""Compile one requirement into a YAML spec, then run the loop.

    python scripts/run_requirement.py requirements/examples/housing_v1.yaml

The requirement names one existing family and the construction fields that
family already accepts. The compiler writes ``outputs/<name>.yaml`` and calls
``run_loop`` in ``scripts/run_loop.py`` on that spec.

An unknown family, a missing field, or an extra field raises ``ValueError``
before a generator runs. A later failure is the loop's repair note. A pass is
the loop's geometry check, not a shop release.
"""

from __future__ import annotations

import argparse
import copy
from pathlib import Path
import sys
from typing import Any

import yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_loop import OUTPUT_DIR, run_loop
from validators.common.spec_loader import SUPPORTED_FAMILIES


_LEAF = object()
_HEADER_REQUIRED = ("family", "name", "unit", "construction")
_HEADER_OPTIONAL = ("description",)
_ENCLOSURE_BOX = (
    "outer_width",
    "outer_height",
    "outer_depth",
    "wall_thickness",
    "corner_radius",
)
_SPECS_DIR = REPO_ROOT / "specs"


def _fields(
    required: dict[str, Any], optional: dict[str, Any] | None = None
) -> dict[str, Any]:
    node: dict[str, Any] = {"required": required}
    if optional:
        node["optional"] = optional
    return node


def _list(item: dict[str, Any]) -> dict[str, Any]:
    return {"sequence": item}


_HOLE = _fields(
    {"center": _LEAF, "z": _LEAF, "diameter": _LEAF, "side": _LEAF},
    {"id": _LEAF},
)
_STANDOFFS = _fields(
    {
        "diameter": _LEAF,
        "hole_diameter": _LEAF,
        "height": _LEAF,
        "hole_depth": _LEAF,
        "positions": _LEAF,
    }
)
_PCB = _fields({"size": _LEAF, "origin": _LEAF, "standoffs": _STANDOFFS})
_PLATE_HOLE = _fields({"center": _LEAF, "diameter": _LEAF}, {"clearance": _LEAF})
_BOLT_CIRCLE = _fields(
    {"diameter": _LEAF, "hole_diameter": _LEAF, "count": _LEAF},
    {"clearance": _LEAF},
)
_SEGMENT = _fields({"diameter": _LEAF, "length": _LEAF})
_CROSS_HOLE = _fields({"diameter": _LEAF, "distance_from_free_end": _LEAF})
_CLEARANCE = _fields({"nominal": _LEAF, "series": _LEAF})
_SHAFT = _fields({"end_chamfer": _LEAF, "segments": _list(_SEGMENT)})
_SUPPORT = _fields(
    {
        "base_length": _LEAF,
        "base_width": _LEAF,
        "base_thickness": _LEAF,
        "web_width": _LEAF,
        "bore_axis_height": _LEAF,
        "boss_radius": _LEAF,
        "bore_diameter": _LEAF,
        "hole_diameter": _LEAF,
        "hole_offset": _LEAF,
    },
    {"hole_clearance": _CLEARANCE},
)
_PLACEMENT = _fields({"center_from_long_end": _LEAF})
_MACHINE_BASE = _fields(
    {"length": _LEAF, "width": _LEAF, "thickness": _LEAF, "hole_diameter": _LEAF},
    {"hole_clearance": _CLEARANCE},
)
_FASTENERS = _fields(
    {
        "shank_diameter": _LEAF,
        "length": _LEAF,
        "nut_diameter": _LEAF,
        "nut_thickness": _LEAF,
        "nut_bore": _LEAF,
    },
    {"kind": _LEAF},
)
_BENCH = _fields(
    {
        "hole_diameter": _LEAF,
        "hole_clearance": _CLEARANCE,
        "along_from_gap_center": _LEAF,
        "across_from_center": _LEAF,
        "shank_diameter": _LEAF,
        "length": _LEAF,
        "nut_diameter": _LEAF,
        "nut_thickness": _LEAF,
        "nut_bore": _LEAF,
    }
)
_PULLEY = _fields(
    {"bore": _LEAF, "hub_diameter": _LEAF, "hub_length": _LEAF, "clear_of_block": _LEAF}
)

# Construction fields each existing family already accepts. Required keys are
# the ones that family's generator reads. Optional keys are the ones it already
# allows. A key that is not listed is rejected.
FAMILY_FIELDS: dict[str, dict[str, Any]] = {
    "enclosure": _fields(
        {
            "outer_width": _LEAF,
            "outer_height": _LEAF,
            "outer_depth": _LEAF,
            "wall_thickness": _LEAF,
            "corner_radius": _LEAF,
            "cable_gland_holes": _list(_HOLE),
            "pcb": _PCB,
        }
    ),
    "circular_plate": _fields(
        {"outside_diameter": _LEAF, "thickness": _LEAF},
        {"bore": _LEAF, "holes": _list(_PLATE_HOLE), "bolt_circle": _BOLT_CIRCLE},
    ),
    "rectangular_plate": _fields(
        {"width": _LEAF, "height": _LEAF, "corner_radius": _LEAF},
        {"thickness": _LEAF, "holes": _list(_PLATE_HOLE)},
    ),
    "coaxial_shaft": _fields(
        {"segments": _list(_SEGMENT)},
        {"cross_hole": _CROSS_HOLE},
    ),
    "inside_corner_bracket": _fields(
        {
            "leg_length": _LEAF,
            "thickness": _LEAF,
            "width": _LEAF,
            "hole_diameter": _LEAF,
            "end_distance": _LEAF,
            "pitch": _LEAF,
            "side_offset": _LEAF,
        }
    ),
    "assembly": _fields(
        {"grounded": _LEAF, "parts": _LEAF},
        {"mates": _LEAF, "contacts": _LEAF, "clearances": _LEAF, "fasteners": _LEAF},
    ),
    "shaft_in_pillow_blocks": _fields(
        {
            "shaft": _SHAFT,
            "support": _SUPPORT,
            "placements": _list(_PLACEMENT),
            "machine_base": _MACHINE_BASE,
            "fasteners": _FASTENERS,
            "bench": _BENCH,
            "pulley": _PULLEY,
        }
    ),
}

from cadquery.scripts.kerosene_cooler import (
    MECHANICAL_FIELDS,
    PROCESS_FIELDS,
    BOLT_FIELDS,
    BEM_OPTIONAL_FIELDS,
    PROCESS_OPTIONAL_FIELDS,
)

FAMILY_FIELDS["kerosene_cooler"] = _fields(
    {
        "mechanical": _fields(
            {key: _LEAF for key in MECHANICAL_FIELDS},
            {key: _LEAF for key in (*BOLT_FIELDS, *BEM_OPTIONAL_FIELDS)},
        ),
        "process": _fields(
            {key: _LEAF for key in PROCESS_FIELDS},
            {key: _LEAF for key in PROCESS_OPTIONAL_FIELDS},
        ),
    }
)


def compile_requirement(
    requirement_path: str | Path, output_dir: Path | None = None
) -> Path:
    """Write the spec YAML for one requirement. No generator is imported."""
    requirement = _load_requirement(requirement_path)
    family = _family(requirement)
    _unit(requirement)
    name = _name(requirement)
    construction = _construction(requirement, family)
    spec = _spec(requirement, family, construction)
    destination = _output_dir(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    spec_path = destination / f"{name}.yaml"
    rendered = _dump(spec).encode("utf-8")
    # An unchanged compile must not count as an edit after a failed run.
    if not spec_path.exists() or spec_path.read_bytes() != rendered:
        spec_path.write_bytes(rendered)
    return spec_path


def run_requirement(
    requirement_path: str | Path, output_dir: Path | None = None
) -> list[str]:
    """Compile, then call ``run_loop`` on the compiled spec."""
    destination = _output_dir(output_dir)
    spec_path = compile_requirement(requirement_path, destination)
    print(f"compiled spec: {_display(spec_path)}")
    return run_loop(spec_path, destination)


def _load_requirement(requirement_path: str | Path) -> dict[str, Any]:
    path = Path(requirement_path)
    if not path.is_absolute():
        path = REPO_ROOT / path
    if not path.is_file():
        raise ValueError(f"requirement file does not exist: {path}")
    try:
        with path.open("r", encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ValueError(f"requirement is not valid YAML: {path}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"requirement must be a YAML mapping: {path}")
    accepted = set(_HEADER_REQUIRED) | set(_HEADER_OPTIONAL)
    for key in loaded:
        if key not in accepted:
            raise ValueError(f"requirement does not accept field {key!r}")
    for key in _HEADER_REQUIRED:
        if key not in loaded or loaded[key] is None:
            raise ValueError(f"missing field {key!r}")
    return loaded


def _family(requirement: dict[str, Any]) -> str:
    family = requirement["family"]
    if isinstance(family, str) and family in FAMILY_FIELDS:
        return family
    accepted = ", ".join(SUPPORTED_FAMILIES)
    raise ValueError(f"unknown family {family!r}; accepted families are {accepted}")


def _unit(requirement: dict[str, Any]) -> None:
    unit = requirement["unit"]
    if unit != "mm":
        raise ValueError(f"Unsupported unit {unit!r}; this project defaults to mm")


def _name(requirement: dict[str, Any]) -> str:
    name = requirement["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValueError("missing field 'name'")
    if name != Path(name).name or name in {".", ".."}:
        raise ValueError(f"requirement name {name!r} is not a file stem")
    return name


def _construction(requirement: dict[str, Any], family: str) -> dict[str, Any]:
    construction = requirement["construction"]
    if not isinstance(construction, dict):
        raise ValueError(
            f"field 'construction' for family {family!r} must be a mapping"
        )
    _check_mapping(family, construction, FAMILY_FIELDS[family], "")
    copied = _copy(construction, FAMILY_FIELDS[family])
    if not isinstance(copied, dict):
        raise ValueError(
            f"field 'construction' for family {family!r} must be a mapping"
        )
    return copied


def _spec(
    requirement: dict[str, Any], family: str, construction: dict[str, Any]
) -> dict[str, Any]:
    part: dict[str, Any] = {"name": requirement["name"], "unit": "mm", "family": family}
    description = requirement.get("description")
    if description is not None:
        if not isinstance(description, str):
            raise ValueError("requirement description must be a string")
        part = {
            "name": requirement["name"],
            "description": description,
            "unit": "mm",
            "family": family,
        }
    if family == "enclosure":
        return {
            "part": part,
            "enclosure": {key: construction[key] for key in _ENCLOSURE_BOX},
            "cable_gland_holes": construction["cable_gland_holes"],
            "pcb": construction["pcb"],
        }
    return {"part": part, family: construction}


def _check_mapping(
    family: str, mapping: dict[str, Any], node: dict[str, Any], prefix: str
) -> None:
    required = node["required"]
    optional = node.get("optional", {})
    accepted = set(required) | set(optional)
    for key in mapping:
        label = f"{prefix}.{key}" if prefix else key
        if key not in accepted:
            raise ValueError(f"family {family!r} does not accept field {label!r}")
    for key, child in required.items():
        label = f"{prefix}.{key}" if prefix else key
        if key not in mapping or mapping[key] is None:
            raise ValueError(f"missing field {label!r} for family {family!r}")
        _check(family, mapping[key], child, label)
    for key, child in optional.items():
        if key not in mapping or mapping[key] is None:
            continue
        label = f"{prefix}.{key}" if prefix else key
        _check(family, mapping[key], child, label)


def _check(family: str, value: Any, node: Any, label: str) -> None:
    if node is _LEAF:
        return
    if "sequence" in node:
        if not isinstance(value, list):
            raise ValueError(f"field {label!r} for family {family!r} must be a list")
        for index, item in enumerate(value):
            item_label = f"{label}[{index}]"
            if not isinstance(item, dict):
                raise ValueError(
                    f"field {item_label!r} for family {family!r} must be a mapping"
                )
            _check_mapping(family, item, node["sequence"], item_label)
        return
    if not isinstance(value, dict):
        raise ValueError(f"field {label!r} for family {family!r} must be a mapping")
    _check_mapping(family, value, node, label)


def _copy(value: Any, node: Any) -> Any:
    if node is _LEAF:
        return copy.deepcopy(value)
    if "sequence" in node:
        return [_copy(item, node["sequence"]) for item in value]
    copied: dict[str, Any] = {}
    for key, child in node["required"].items():
        copied[key] = _copy(value[key], child)
    for key, child in node.get("optional", {}).items():
        if key in value and value[key] is not None:
            copied[key] = _copy(value[key], child)
    return copied


def _output_dir(output_dir: Path | None) -> Path:
    destination = output_dir or OUTPUT_DIR
    if not destination.is_absolute():
        destination = REPO_ROOT / destination
    resolved = destination.resolve()
    specs = _SPECS_DIR.resolve()
    if resolved == specs or specs in resolved.parents:
        raise ValueError(f"compiled spec must stay out of {specs}")
    return destination


def _dump(spec: dict[str, Any]) -> str:
    rendered = yaml.safe_dump(spec, sort_keys=False, allow_unicode=False)
    if not rendered.endswith("\n"):
        rendered += "\n"
    return rendered


def _display(path: Path) -> str:
    candidate = path if path.is_absolute() else REPO_ROOT / path
    try:
        return str(candidate.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compile a requirement into a YAML spec, then run the loop."
    )
    parser.add_argument("requirement", help="Path to a requirement YAML file")
    args = parser.parse_args(argv)
    try:
        errors = run_requirement(args.requirement)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
