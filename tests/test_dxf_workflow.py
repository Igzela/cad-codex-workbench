from pathlib import Path

from autocad.scripts.generate_dxf import generate_dxf
from autocad.validators.check_dxf import validate_dxf


def test_generate_and_validate_dxf(tmp_path: Path):
    output_path = tmp_path / "housing_v1.dxf"

    generated = generate_dxf(output_path=output_path)
    errors = validate_dxf(dxf_path=generated)

    assert generated.exists()
    assert errors == []


def test_generate_and_validate_variant_dxf(tmp_path: Path):
    spec_path = Path("specs/examples/housing_v2.yaml")
    output_path = tmp_path / "housing_v2.dxf"

    generated = generate_dxf(spec_path=spec_path, output_path=output_path)
    errors = validate_dxf(spec_path=spec_path, dxf_path=generated)

    assert errors == []
