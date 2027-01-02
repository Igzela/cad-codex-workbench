import math
from pathlib import Path

import ezdxf
import pytest
import yaml
from build123d import Box, Pos, export_step, import_step

from autocad.scripts.bent_strip import develop, generate
from validators.board_clearance import measure

SPEC = Path(__file__).resolve().parents[1] / "examples/sheet_metal/strip.yaml"


def test_development_roundtrip(tmp_path):
    path = tmp_path / "flat.dxf"
    result = generate(SPEC, path)
    doc = ezdxf.readfile(path)
    assert not doc.audit().errors
    assert doc.units == ezdxf.units.MM and doc.dxfversion == "AC1024"
    m = doc.modelspace()
    poly, = m.query('LWPOLYLINE[layer=="CUT_OUTER"]')
    assert poly.closed
    allowance = math.pi * 0.7
    assert poly[1][0] + 2 * (4 - allowance) == pytest.approx(64)
    assert result["bd_90"] == pytest.approx(4 - allowance)
    assert doc.layers.get("BEND_LINE").dxf.linetype == "DASHED"
    lines = m.query('LINE[layer=="BEND_LINE"]')
    assert [e.dxf.start.x for e in lines] == pytest.approx([10+allowance/2, 46+1.5*allowance])
    assert len(m.query('TEXT[layer=="ANNOTATION"]')) == 2
    assert m.query('CIRCLE[layer=="CUT_HOLES"]').first.dxf.radius == 1
    with pytest.raises(FileExistsError):
        generate(SPEC, path)


@pytest.mark.parametrize("change", [
    dict(k_factor=1.2), dict(width=math.nan), dict(outside_legs=[3, 4, 3]),
    dict(flat_holes=[[11, 5, 1]]), dict(flat_holes=[[1, 1, 3]]),
    dict(flat_holes=[[3, 3, 2], [4, 3, 2]]),
])
def test_invalid_strip(change):
    with pytest.raises(ValueError):
        develop(**(yaml.safe_load(SPEC.read_text()) | change))


def check(board, wall, **changes):
    limits = dict(nominal_mm=1, tolerance_mm=0.01, minimum_mm=0.5, missing_3d_count=0)
    return measure(board, wall, **(limits | changes))


def test_step_roundtrip(tmp_path):
    parts = []
    for i, z in enumerate([0, 2]):
        path = tmp_path / f"box{i}.step"
        export_step(Pos(0, 0, z) * Box(5, 5, 1), path)
        parts.append(import_step(path))
    report = check(*parts)
    assert report["nearest_mm"] == pytest.approx(1)
    assert not report["issues"]
    clash = check(*parts, components=Pos(0, 0, 1.75) * Box(1, 1, 1))
    assert clash["pairwise_overlap_mm3"] == pytest.approx(0.75)
    assert clash["issues"] == ["interference", "clearance"]


def test_contact_and_incomplete_evidence():
    board = Box(4, 4, 1)
    wall = Pos(0, 0, 1) * Box(2, 2, 1)
    assert check(board, wall)["issues"] == ["clearance"]
    report = check(board, wall, minimum_mm=0, nominal_mm=2, missing_3d_count=1)
    assert report["issues"] == ["missing_models", "board_thickness"]
    with pytest.raises(ValueError):
        check(board, wall, minimum_mm=math.nan)


def test_signed_development_and_slot(tmp_path):
    spec = yaml.safe_load(SPEC.read_text())
    spec.update(bend_degrees=[60, -90], flat_slots=[[25, 10, 8, 3]], margin=0.5)
    src = tmp_path / 'spec.yaml'
    src.write_text(yaml.safe_dump(spec))
    out = tmp_path / 'strip.dxf'
    generate(src, out)
    doc = ezdxf.readfile(out)
    assert not doc.audit().errors
    m = doc.modelspace()
    slot, = m.query('LWPOLYLINE[layer=="CUT_HOLES"]')
    assert slot.closed and [p[4] for p in slot] == [0, 1, 0, 1]
    assert [t.dxf.text for t in m.query('TEXT')] == ['+60 deg', '-90 deg']
    outer, = m.query('LWPOLYLINE[layer=="CUT_OUTER"]')
    assert outer[1][0] == pytest.approx(64 - 4*(1+1/math.sqrt(3)) + 1.4*math.pi*5/6)


@pytest.mark.parametrize('changes', [
    dict(bend_degrees=[90]), dict(bend_degrees=[0, 90]),
    dict(bend_degrees=[180, -45]), dict(flat_slots=[[10, 4, 5, 2]]),
    dict(flat_slots=[[5, 10, 5, 2]]), dict(flat_slots=[[23, 6, 2, 3]]),
    dict(flat_slots=[[25, 5, 6, 2], [30, 5, 6, 2]]), dict(margin=-1),
])
def test_invalid_development(changes):
    with pytest.raises(ValueError):
        develop(**(yaml.safe_load(SPEC.read_text()) | changes))


def test_both_sides_and_cavity():
    board = Box(5, 5, 1)
    wall = Pos(10, 0, 0) * Box(1, 5, 1)
    parts = (Pos(0, 0, 2) * Box(1, 1, 3)) + (Pos(0, 0, -1) * Box(1, 1, 1))
    report = check(board, wall, components=parts, cavity=(-2, 4, 1, 1))
    assert report["bottom_mm"] == report["top_mm"] == pytest.approx(.5)
    assert report["issues"] == ["bottom", "top"]
    with pytest.raises(ValueError):
        check(board, wall, cavity=(4, -2, 1, 1))


@pytest.mark.parametrize("x,z,area,issues", [
    (1, 1.5, 12, []), (5, 1.5, 0, ["contact_area"]),
    (0, 0.9, 16, ["thermal_gap"]), (0, 2, 16, ["thermal_gap"]),
])
def test_interface_area(x, z, area, issues):
    from validators.board_clearance import thermal_interface
    result = thermal_interface(Box(4, 4, 1), Pos(x, 0, z) * Box(4, 4, 1),
                               minimum_mm=.4, maximum_mm=.6, minimum_area_mm2=10)
    assert result["gap_mm"] == pytest.approx(z-1)
    assert result["projected_area_mm2"] == pytest.approx(area)
    assert result["issues"] == issues


def test_reject_displaced_hole(tmp_path):
    from validators.bent_strip import validate
    path = tmp_path / "flat.dxf"
    generate(SPEC, path)
    doc = ezdxf.readfile(path)
    doc.modelspace().query("CIRCLE").first.dxf.center = (4, 10)
    changed = tmp_path / "other.dxf"
    doc.saveas(changed)
    with pytest.raises(ValueError, match="geometry mismatch"):
        validate(changed, yaml.safe_load(SPEC.read_text()))
