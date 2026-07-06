from pathlib import Path
from typing import Any

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]


def load_spec(path: str | Path) -> dict[str, Any]:
    """Load a YAML CAD spec and enforce the default project unit."""
    spec_path = Path(path)
    if not spec_path.is_absolute():
        spec_path = REPO_ROOT / spec_path

    with spec_path.open("r", encoding="utf-8") as handle:
        spec = yaml.safe_load(handle)

    if not isinstance(spec, dict):
        raise ValueError(f"Spec must be a YAML mapping: {spec_path}")

    unit = spec.get("part", {}).get("unit")
    if unit != "mm":
        raise ValueError(f"Unsupported unit {unit!r}; this project defaults to mm")

    return spec
