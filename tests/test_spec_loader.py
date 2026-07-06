from validators.common.spec_loader import load_spec


def test_load_housing_spec_uses_mm():
    spec = load_spec("specs/examples/housing_v1.yaml")

    assert spec["part"]["unit"] == "mm"
    assert spec["enclosure"]["outer_width"] == 120.0
    assert len(spec["pcb"]["standoffs"]["positions"]) == 4
