"""Tests for autocad.scripts.gbt_sheet (GB/T 14689 / 10609.1-2 / HG/T 20668 template engine)."""

from __future__ import annotations

from pathlib import Path

import ezdxf
from ezdxf import recover
import pytest

from autocad.scripts.gbt_sheet import (
    BomItem,
    GbtSheet,
    NozzleRow,
    TitleBlockData,
    select_standard_scale,
)


def test_standard_scale_selector_returns_gbt14690_ratios_only() -> None:
    label, ratio = select_standard_scale(1000.0, 500.0, 600.0, 400.0)
    assert label == "1:2"
    assert ratio == pytest.approx(0.5)

    # Enlargement scale for small part
    label2, ratio2 = select_standard_scale(40.0, 30.0, 220.0, 180.0)
    assert label2 in ("5:1", "4:1", "2.5:1", "2:1")
    assert ratio2 > 1.0


def test_a1_gbt_and_hgt20668_full_sheet_roundtrip_and_monochrome(tmp_path: Path) -> None:
    sheet = GbtSheet("A1", binding=True, lineweight_group=4)
    assert sheet.width_mm == 841.0 and sheet.height_mm == 594.0
    assert sheet.inner_frame.as_tuple() == (25.0, 10.0, 831.0, 584.0)

    tb = sheet.add_title_block(
        TitleBlockData(
            drawing_title="煤油冷却器 BEM800",
            drawing_number="KC-BEM800-00",
            scale_label="1:10",
            material="Q345R / 20#",
            mass_kg="1850",
            designer="Charlie",
        )
    )
    assert tb.width == pytest.approx(180.0)
    assert tb.height == pytest.approx(56.0)
    assert tb.xmax == pytest.approx(831.0) and tb.ymin == pytest.approx(10.0)

    bom = sheet.add_bottom_up_bom(
        [
            BomItem(1, "GB/T 150", "筒体 DN800", 1, "Q345R", "420"),
            BomItem(2, "NB/T 47065.1", "120° 重型鞍座", 2, "Q235B", "160"),
            BomItem(3, "HG/T 20592", "管箱法兰", 2, "16Mn", "95"),
        ]
    )
    # Bottom-up BOM sits flush on top of 180x56 title block
    assert bom.ymin == pytest.approx(tb.ymax)
    assert bom.width == pytest.approx(180.0)

    spec_tbl = sheet.add_hgt20668_spec_table(
        [
            ("设计压力 (壳/管)", "0.4 / 0.3 MPa"),
            ("设计温度 (壳/管)", "120 / 60 ℃"),
            ("换热面积", "136 m²"),
        ]
    )
    assert spec_tbl.ymax == pytest.approx(584.0) and spec_tbl.xmax == pytest.approx(831.0)

    nozzle_tbl = sheet.add_hgt20668_nozzle_table(
        [
            NozzleRow("a", "DN150", "PN16", "HG/T 20592", "壳程煤油入口"),
            NozzleRow("b", "DN150", "PN16", "HG/T 20592", "壳程煤油出口"),
            NozzleRow("c", "DN200", "PN16", "HG/T 20592", "管程冷却水入口"),
        ],
        below_y=spec_tbl.ymin,
    )
    assert nozzle_tbl.ymax == pytest.approx(spec_tbl.ymin)
    assert nozzle_tbl.ymin > bom.ymax  # zero collision between top-right tables and bottom-up BOM

    tech = sheet.add_technical_requirements(
        [
            "本设备按 GB/T 150、GB/T 151 制造、检验与验收；",
            "全部 A、B 类焊接接头进行 100% 射线检测；",
            "水压试验压力：壳程 0.50 MPa，管程 0.38 MPa。",
        ]
    )
    # Strictly borderless technical requirements -> no rectangle drawn around tech rect
    assert len(sheet.get_exclusions()) == 5
    assert tech.xmax < tb.xmin

    # Atomic save + ezdxf.recover structural audit
    dxf_path = sheet.save_dxf_atomic(tmp_path / "bem800_template.dxf")
    assert dxf_path.exists()
    doc, auditor = recover.readfile(dxf_path)
    assert not auditor.has_errors
    assert doc.units == ezdxf.units.MM

    # Verify monochrome ACI color 7 across all custom layers
    for layer_name in ("BORDER_INNER", "TITLE_BLOCK", "TABLE_GRID", "TEXT_NOTES"):
        assert doc.layers.get(layer_name).color == 7

    # Verify headless monochrome SVG export works end-to-end
    svg_path = sheet.export_monochrome_svg(tmp_path / "bem800_template.svg")
    assert svg_path.exists()
    svg_text = svg_path.read_text(encoding="utf-8")
    assert "<svg" in svg_text and len(svg_text) > 500


def test_a3_non_binding_margins_and_invalid_inputs() -> None:
    sheet = GbtSheet("A3", binding=False, lineweight_group=5)
    assert sheet.inner_frame.as_tuple() == (10.0, 10.0, 410.0, 287.0)

    with pytest.raises(ValueError):
        GbtSheet("A5")
    with pytest.raises(ValueError):
        GbtSheet("A3", lineweight_group=9)
