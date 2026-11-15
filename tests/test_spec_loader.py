from pathlib import Path

import pytest

from validators.common.spec_loader import load_spec, part_family


def test_load_housing_spec_uses_mm():
    spec = load_spec("specs/examples/housing_v1.yaml")

    assert spec["part"]["unit"] == "mm"
    assert spec["part"]["family"] == "enclosure"
    assert spec["enclosure"]["outer_width"] == 120.0
    assert spec["cable_gland_holes"][0]["z"] == 17.5
    assert spec["pcb"]["standoffs"]["height"] == 8.0
    assert spec["pcb"]["standoffs"]["hole_depth"] == 9.5
    assert len(spec["pcb"]["standoffs"]["positions"]) == 4


def test_missing_family_defaults_to_enclosure():
    assert part_family({"part": {"name": "legacy", "unit": "mm"}}) == "enclosure"


@pytest.mark.parametrize(
    "family",
    [
        "washer",
        "parallel_pin",
        "rounded_rectangle_profile",
        "clevis_pin",
        "blank_flange",
        "plate_flange",
        "shouldered_shaft",
    ],
)
def test_loader_rejects_part_nickname_before_kernel(tmp_path: Path, family: str):
    path = tmp_path / f"{family}.yaml"
    path.write_text(f"part:\n  name: trial\n  unit: mm\n  family: {family}\n", encoding="utf-8")

    with pytest.raises(ValueError, match=family) as caught:
        load_spec(path)

    assert family in str(caught.value)
