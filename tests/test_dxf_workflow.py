from pathlib import Path

import ezdxf
import pytest

from autocad.scripts.generate_dxf import generate_dxf
from autocad.validators.check_dxf import validate_dxf


def test_generate_and_validate_dxf(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    output_path = tmp_path / "housing_v1.dxf"

    generated = generate_dxf(output_path=output_path)
    errors = validate_dxf(dxf_path=generated)

    assert generated.exists()
    assert errors == []
    document = ezdxf.readfile(generated)
    modelspace = document.modelspace()
    assert int(document.header["$INSUNITS"]) == 4
    assert not list(modelspace.query("ARC"))
    for layer in ("OUTLINE", "WALL", "PCB"):
        loops = [entity for entity in modelspace if entity.dxftype() == "LWPOLYLINE" and entity.dxf.layer == layer]
        assert len(loops) == 1
        assert loops[0].closed
    report = capsys.readouterr().out
    assert "tolerance:" in report
    assert "checks run:" in report
    assert "±0.05 mm" in report
    assert "self-intersection" in report
    assert "not a production release" in report


def test_generate_and_validate_variant_dxf(tmp_path: Path):
    spec_path = Path("specs/examples/housing_v2.yaml")
    output_path = tmp_path / "housing_v2.dxf"

    generated = generate_dxf(spec_path=spec_path, output_path=output_path)
    errors = validate_dxf(spec_path=spec_path, dxf_path=generated)

    assert errors == []


def test_enclosure_dxf_rejects_a_hole_moved_by_one_millimetre(tmp_path: Path):
    output_path = tmp_path / "housing_v1.dxf"
    generate_dxf(output_path=output_path)
    document = ezdxf.readfile(output_path)
    moved = False
    for circle in document.modelspace().query("CIRCLE"):
        if circle.dxf.layer != "HOLES":
            continue
        circle.translate(1.0, 0.0, 0.0)
        moved = True
        break
    assert moved
    document.saveas(output_path)

    errors = validate_dxf(dxf_path=output_path)

    assert errors
    assert any("circle" in error or "cable hole" in error for error in errors)


def test_enclosure_dxf_rejects_separate_corner_arcs(tmp_path: Path):
    output_path = tmp_path / "housing_v1.dxf"
    generate_dxf(output_path=output_path)
    document = ezdxf.readfile(output_path)
    modelspace = document.modelspace()
    width, height, radius = 120.0, 80.0, 6.0
    for center, start, end in (
        ((radius, radius), 180, 270),
        ((width - radius, radius), 270, 360),
        ((width - radius, height - radius), 0, 90),
        ((radius, height - radius), 90, 180),
    ):
        modelspace.add_arc(center, radius, start, end, dxfattribs={"layer": "OUTLINE"})
    document.saveas(output_path)

    errors = validate_dxf(dxf_path=output_path)

    assert errors
    assert any("ARC" in error for error in errors)


def test_enclosure_dxf_rejects_a_repeated_circle(tmp_path: Path):
    output_path = tmp_path / "housing_v1.dxf"
    generate_dxf(output_path=output_path)
    document = ezdxf.readfile(output_path)
    modelspace = document.modelspace()
    circle = next(entity for entity in modelspace.query("CIRCLE") if entity.dxf.layer == "HOLES")
    center = circle.dxf.center
    modelspace.add_circle(
        (float(center.x), float(center.y)),
        float(circle.dxf.radius),
        dxfattribs={"layer": "HOLES"},
    )
    document.saveas(output_path)

    errors = validate_dxf(dxf_path=output_path)

    assert any("repeated (layer, center, diameter)" in error for error in errors)
