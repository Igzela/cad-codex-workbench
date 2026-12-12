"""Parse the independent STEP acceptance contract, without a CAD runtime."""

from __future__ import annotations

from typing import Any

import yaml

from validators.common.fields import as_number, require_positive
from validators.common.geometry import norm


class ContractLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in mapping:
                raise ValueError(f"contract keys must be unique strings (line {key_node.start_mark.line + 1})")
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


CHECK_FIELDS = {
    "solid_count": {"expected"},
    "solid_validity": set(),
    "shell_edge_endpoints": set(),
    "bounding_box": {"min_mm", "max_mm", "tolerance_mm"},
    "volume": {"expected_mm3", "tolerance_mm3"},
    "planar_contact": {"first_inside_mm", "second_inside_mm", "axis", "minimum_area_mm2"},
    "solid_clearance": {"first_inside_mm", "second_inside_mm", "minimum_mm"},
    "center_of_volume": {"expected_mm", "tolerance_mm"},
    "cylindrical_hole": {
        "kind", "position_mm", "axis", "search_radius_mm",
        "diameter_mm", "diameter_tolerance_mm", "position_tolerance_mm", "angle_tolerance_deg",
    },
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


def _box_fields(box: dict) -> dict:
    lower = _vector(box["min_mm"], "min_mm")
    upper = _vector(box["max_mm"], "max_mm")
    if any(lo >= hi for lo, hi in zip(lower, upper)):
        raise ValueError("each max_mm coordinate must exceed min_mm")
    return {"min_mm": lower, "max_mm": upper, "tolerance_mm": _number(box, "tolerance_mm")}


def _check_fields(check: dict) -> dict:
    kind = check["type"]
    if kind not in CHECK_FIELDS:
        return check
    optional = {"required"}
    if kind == "cylindrical_hole":
        optional |= {"approach", "opening_side", "length_mm", "length_tolerance_mm", "tip_angle_deg", "tip_angle_tolerance_deg"}
    if kind in ("solid_clearance", "planar_contact"):
        optional |= {"first_bounds", "second_bounds"}
    if kind == "planar_contact":
        optional |= {"support_mode", "contact_points_mm"}
    if kind == "solid_clearance":
        optional.add("maximum_mm")
    _keys(check, {"id", "type"} | CHECK_FIELDS[kind], optional, check["id"])

    if kind == "solid_count":
        if type(check["expected"]) is not int or check["expected"] < 1:
            raise ValueError("expected solid count must be a positive integer")
    elif kind == "bounding_box":
        check.update(_box_fields(check))
    elif kind == "volume":
        check["expected_mm3"] = _number(check, "expected_mm3", positive=True)
        check["tolerance_mm3"] = _number(check, "tolerance_mm3")
    elif kind in ("solid_clearance", "planar_contact"):
        for key in ("first_inside_mm", "second_inside_mm"):
            check[key] = _vector(check[key], key)
        for key in ("first_bounds", "second_bounds"):
            if key in check:
                _keys(check[key], CHECK_FIELDS["bounding_box"], set(), key)
                check[key] = _box_fields(check[key])
        if kind == "planar_contact":
            if "contact_points_mm" in check:
                points = check["contact_points_mm"]
                if not isinstance(points, list) or not points:
                    raise ValueError("contact_points_mm must be a nonempty list of world points")
                check["contact_points_mm"] = [_vector(p, "contact_points_mm") for p in points]
            if check.get("support_mode", "single") not in ("single", "coplanar_total"):
                raise ValueError("support_mode must be single or coplanar_total")
            if check["axis"] not in ("x", "y", "z"):
                raise ValueError("axis must be x, y or z from first to second")
            check["minimum_area_mm2"] = _number(check, "minimum_area_mm2", positive=True)
            return check
        check["minimum_mm"] = _number(check, "minimum_mm", positive=True)
        if "maximum_mm" in check:
            check["maximum_mm"] = _number(check, "maximum_mm", positive=True)
            if check["maximum_mm"] <= check["minimum_mm"]:
                raise ValueError("maximum_mm must exceed minimum_mm")
    elif kind == "center_of_volume":
        check["expected_mm"] = _vector(check["expected_mm"], "expected_mm")
        check["tolerance_mm"] = _number(check, "tolerance_mm")
    elif kind == "cylindrical_hole":
        if check["kind"] not in ("through", "blind"):
            raise ValueError("hole kind must be through or blind")
        if "approach" in check:
            if check["kind"] != "blind":
                raise ValueError("approach requires a blind bore with one opening")
            approach = check["approach"]
            fields = {"length_mm", "minimum_radius_mm"}
            _keys(approach, fields, set(), "approach")
            check["approach"] = {key: _number(approach, key, positive=True) for key in sorted(fields)}
        if "opening_side" in check and (
            check["kind"] != "blind" or check["opening_side"] not in ("positive", "negative")
        ):
            raise ValueError("opening_side must be positive or negative on a blind bore")
        for key in ("position_mm", "axis"):
            check[key] = _vector(check[key], key)
        if abs(norm(check["axis"]) - 1.0) > 1e-6:
            raise ValueError("axis must be a unit vector")
        for key in ("diameter_tolerance_mm", "position_tolerance_mm", "angle_tolerance_deg"):
            check[key] = _number(check, key)
        for key in ("diameter_mm", "search_radius_mm"):
            check[key] = _number(check, key, positive=True)
        if check["search_radius_mm"] < check["position_tolerance_mm"]:
            raise ValueError("search_radius_mm must cover position_tolerance_mm")
        if check["angle_tolerance_deg"] >= 90:
            raise ValueError("angle_tolerance_deg must be less than 90")
        if ("length_mm" in check) != ("length_tolerance_mm" in check):
            raise ValueError("length_mm and length_tolerance_mm must be supplied together")
        if "length_mm" in check:
            check["length_mm"] = _number(check, "length_mm", positive=True)
            check["length_tolerance_mm"] = _number(check, "length_tolerance_mm")
        if ("tip_angle_deg" in check) != ("tip_angle_tolerance_deg" in check):
            raise ValueError("tip_angle_deg and tip_angle_tolerance_deg must be supplied together")
        if "tip_angle_deg" in check:
            check["tip_angle_deg"] = _number(check, "tip_angle_deg", positive=True)
            check["tip_angle_tolerance_deg"] = _number(check, "tip_angle_tolerance_deg")
            if check["kind"] != "blind" or check["tip_angle_deg"] >= 180:
                raise ValueError("tip angle must be below 180 degrees and requires a blind bore")
    return check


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
        return checks
    except (yaml.YAMLError, UnicodeError, RecursionError) as exc:
        raise ValueError(str(exc)) from exc
