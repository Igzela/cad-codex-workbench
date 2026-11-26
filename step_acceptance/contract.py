"""Parse the independent STEP acceptance contract, without a CAD runtime."""

from __future__ import annotations

from typing import Any

import yaml

from validators.common.fields import as_number, require_positive
from validators.common.geometry import cross, dot, norm, sub, unit


class ContractLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in mapping:
                raise ValueError(f"contract keys must be unique strings (line {key_node.start_mark.line + 1})")
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


BORE_SELECTOR = {
    "position_mm", "axis", "search_radius_mm",
    "diameter_tolerance_mm", "position_tolerance_mm", "angle_tolerance_deg",
}
CHECK_FIELDS = {
    "solid_count": {"expected"},
    "solid_validity": set(),
    "bounding_box": {"min_mm", "max_mm", "tolerance_mm"},
    "volume": {"expected_mm3", "tolerance_mm3"},
    "cylindrical_hole": BORE_SELECTOR | {"kind", "diameter_mm"},
    "counterbored_hole": BORE_SELECTOR | {
        "pilot_diameter_mm", "counterbore_diameter_mm", "counterbore_depth_mm", "depth_tolerance_mm",
    },
    "hole_center_distance": {"first_id", "second_id", "expected_mm", "tolerance_mm"},
}


def _keys(mapping: Any, required: set[str], optional: set[str], label: str) -> None:
    if not isinstance(mapping, dict):
        raise ValueError(f"{label} must be a mapping")
    missing = required - mapping.keys()
    extra = mapping.keys() - required - optional
    if missing or extra:
        raise ValueError(f"{label} has missing keys {sorted(missing)} and unexpected keys {sorted(extra)}")


def _number(mapping: dict, key: str, positive: bool = False) -> float:
    value = mapping[key]
    if type(value) not in (int, float):
        raise ValueError(f"{key} must be a YAML number")
    number = as_number(value, key)
    if positive:
        return require_positive(number, key)
    if number < 0:
        raise ValueError(f"{key} must be non-negative")
    return number


def _vector(value: Any, key: str) -> tuple[float, float, float]:
    if not isinstance(value, list) or len(value) != 3 or any(type(item) not in (float, int) for item in value):
        raise ValueError(f"{key} must be a list of three numbers")
    return tuple(as_number(item, key) for item in value)


def _validate_bore_selector(check: dict) -> None:
    for key in ("position_mm", "axis"):
        check[key] = _vector(check[key], key)
    if abs(norm(check["axis"]) - 1.0) > 1e-6:
        raise ValueError("axis must be a unit vector")
    for key in ("diameter_tolerance_mm", "position_tolerance_mm", "angle_tolerance_deg"):
        check[key] = _number(check, key)
    check["search_radius_mm"] = _number(check, "search_radius_mm", positive=True)
    if check["search_radius_mm"] < check["position_tolerance_mm"]:
        raise ValueError("search_radius_mm must cover position_tolerance_mm")
    if check["angle_tolerance_deg"] >= 90:
        raise ValueError("angle_tolerance_deg must be less than 90")


def _check_fields(check: dict) -> dict:
    kind = check["type"]
    if kind not in CHECK_FIELDS:
        return check
    optional = {"required"}
    if kind == "cylindrical_hole":
        optional |= {"length_mm", "length_tolerance_mm"}
    _keys(check, {"id", "type"} | CHECK_FIELDS[kind], optional, check["id"])

    if kind == "solid_count":
        if type(check["expected"]) is not int or check["expected"] < 1:
            raise ValueError("expected solid count must be a positive integer")
    elif kind == "bounding_box":
        for key in ("min_mm", "max_mm"):
            check[key] = _vector(check[key], key)
        if any(lo >= hi for lo, hi in zip(check["min_mm"], check["max_mm"])):
            raise ValueError("each max_mm coordinate must exceed min_mm")
        check["tolerance_mm"] = _number(check, "tolerance_mm")
    elif kind == "volume":
        check["expected_mm3"] = _number(check, "expected_mm3", positive=True)
        check["tolerance_mm3"] = _number(check, "tolerance_mm3")
    elif kind == "cylindrical_hole":
        if check["kind"] not in ("through", "blind"):
            raise ValueError("hole kind must be through or blind")
        _validate_bore_selector(check)
        check["diameter_mm"] = _number(check, "diameter_mm", positive=True)
        if ("length_mm" in check) != ("length_tolerance_mm" in check):
            raise ValueError("length_mm and length_tolerance_mm must be supplied together")
        if "length_mm" in check:
            check["length_mm"] = _number(check, "length_mm", positive=True)
            check["length_tolerance_mm"] = _number(check, "length_tolerance_mm")
    elif kind == "counterbored_hole":
        _validate_bore_selector(check)
        for key in ("pilot_diameter_mm", "counterbore_diameter_mm", "counterbore_depth_mm"):
            check[key] = _number(check, key, positive=True)
        if check["counterbore_diameter_mm"] <= check["pilot_diameter_mm"]:
            raise ValueError("counterbore diameter must exceed pilot diameter")
        check["depth_tolerance_mm"] = _number(check, "depth_tolerance_mm")
    elif kind == "hole_center_distance":
        for key in ("first_id", "second_id"):
            if not isinstance(check[key], str) or not check[key].strip():
                raise ValueError(f"{key} must be a nonempty check id")
        if check["first_id"] == check["second_id"]:
            raise ValueError("center distance needs two different check ids")
        check["expected_mm"] = _number(check, "expected_mm", positive=True)
        check["tolerance_mm"] = _number(check, "tolerance_mm")
        if check["tolerance_mm"] >= check["expected_mm"]:
            raise ValueError("center distance tolerance must exclude zero spacing")
    return check


def _validate_hole_references(checks: list[dict]) -> None:
    holes = {check["id"]: check for check in checks
             if check["type"] in ("cylindrical_hole", "counterbored_hole")}
    for check in checks:
        if check["type"] != "hole_center_distance":
            continue
        first, second = (holes.get(check[key]) for key in ("first_id", "second_id"))
        if first is None or second is None:
            raise ValueError(f"{check['id']}: center distance needs two existing hole checks")
        normal = unit(first["axis"])
        if norm(cross(normal, unit(second["axis"]))) > 1e-10 or abs(
            dot(sub(second["position_mm"], first["position_mm"]), normal)
        ) > 1e-6:
            raise ValueError(f"{check['id']}: the referred hole checks must use the same datum plane")


def parse_contract(source: bytes) -> list[dict]:
    try:
        contract = yaml.load(source, Loader=ContractLoader)
        _keys(contract, {"version", "artifact", "checks"}, set(), "contract")
        if type(contract["version"]) is not int or contract["version"] != 1:
            raise ValueError("contract version must be 1")
        if contract["artifact"] != {"format": "step", "units": "mm", "frame": "step_world"}:
            raise ValueError("artifact must declare format: step, units: mm and frame: step_world")
        if not isinstance(contract["checks"], list) or not contract["checks"]:
            raise ValueError("checks must be a nonempty list")

        checks = []
        ids = set()
        for entry in contract["checks"]:
            if not isinstance(entry, dict) or not {"id", "type"} <= entry.keys():
                raise ValueError("each check must be a mapping with id and type")
            check_id, kind = entry["id"], entry["type"]
            if any(not isinstance(value, str) or not value.strip() for value in (check_id, kind)):
                raise ValueError("check id and type must be nonempty strings")
            if check_id in ids:
                raise ValueError(f"duplicate check id {check_id!r}")
            ids.add(check_id)
            required = entry.get("required", True)
            if type(required) is not bool:
                raise ValueError(f"{check_id}.required must be a boolean")
            try:
                checks.append(_check_fields({**entry, "required": required}))
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"{check_id}: {exc}") from exc
        if not any(check["required"] for check in checks):
            raise ValueError("at least one check must be required")
        _validate_hole_references(checks)
        return checks
    except (yaml.YAMLError, UnicodeError, RecursionError) as exc:
        raise ValueError(str(exc)) from exc
