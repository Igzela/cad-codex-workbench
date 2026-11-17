from pathlib import Path
from typing import Any

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]

# Geometric families the generators know how to build. A part nickname that is
# not one of these, such as washer or clevis_pin, fails here before any kernel.
SUPPORTED_FAMILIES = (
    "enclosure",
    "circular_plate",
    "rectangular_plate",
    "coaxial_shaft",
    "inside_corner_bracket",
    "assembly",
    "shaft_in_pillow_blocks",
    "kerosene_cooler",
)


def part_family(spec: dict[str, Any]) -> str:
    """Return the spec family. A missing family is the original enclosure."""
    part = spec.get("part")
    if not isinstance(part, dict):
        raise ValueError("spec is missing the part mapping")
    if "family" not in part:
        return "enclosure"
    family = part["family"]
    if isinstance(family, str) and family in SUPPORTED_FAMILIES:
        return family
    supported = ", ".join(SUPPORTED_FAMILIES)
    raise ValueError(
        f"unsupported part family {family!r}; supported families are {supported}"
    )


def load_spec(path: str | Path) -> dict[str, Any]:
    """Load a YAML CAD spec and enforce the default project unit and family.

    Unknown families raise ``ValueError`` naming that family. This happens
    before a generator imports or calls a CAD kernel.
    """
    spec_path = Path(path)
    if not spec_path.is_absolute():
        spec_path = REPO_ROOT / spec_path

    try:
        with spec_path.open("r", encoding="utf-8") as handle:
            spec = yaml.safe_load(handle)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"Spec could not be loaded: {spec_path}: {exc}") from exc

    if not isinstance(spec, dict):
        raise ValueError(f"Spec must be a YAML mapping: {spec_path}")

    unit = (
        spec.get("part", {}).get("unit") if isinstance(spec.get("part"), dict) else None
    )
    if unit != "mm":
        raise ValueError(f"Unsupported unit {unit!r}; this project defaults to mm")

    part_family(spec)
    return spec
