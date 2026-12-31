"""Unit and live-artifact tests for pure-ezdxf 2D DXF sheet-layout QA."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import ezdxf
import pytest

from validators.common.dxf_sheet_qa import audit_dxf_sheets


REPO_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_DXF = REPO_ROOT / "portfolio/kerosene_cooler_v2/kerosene_cooler.dxf"


def _make_clean_gbt_a0(path: Path) -> ezdxf.document.Drawing:
    """Create a minimal compliant GB/T 14689 + 10609.1 A0 paper-space sheet."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    layout = doc.layouts.new("01-ga")
    layout.page_setup(size=(1189, 841), margins=(0, 0, 0, 0), units="mm")
    # Outer trim border (0,0 -> 1189,841)
    layout.add_lwpolyline([(0, 0), (1189, 0), (1189, 841), (0, 841)], close=True)
    # Inner drawing frame: 25 mm left binding margin, 10 mm other sides
    layout.add_lwpolyline([(25, 10), (1179, 10), (1179, 831), (25, 831)], close=True)
    # Standard GB/T 10609.1 180 x 56 mm title block flush bottom-right
    layout.add_lwpolyline([(999, 10), (1179, 10), (1179, 66), (999, 66)], close=True)
    # Well-spaced compliant annotations (>= 2.5 mm height, inside frame, no TBD)
    layout.add_text("BEM800 Kerosene Cooler GA", dxfattribs={"height": 5.0, "insert": (1010, 42)})
    layout.add_text("KJ-01-00", dxfattribs={"height": 4.0, "insert": (1010, 20)})
    layout.add_text("主视图 比例 1:10", dxfattribs={"height": 5.0, "insert": (200, 700)})
    doc.saveas(path)
    return doc


def test_clean_gbt_a0_sheet_passes_strict(tmp_path: Path):
    dxf_path = tmp_path / "clean_gbt.dxf"
    _make_clean_gbt_a0(dxf_path)

    report = audit_dxf_sheets(dxf_path, profile="gbt")

    assert report["passed"] is True
    assert report["strict_passed"] is True
    assert report["error_count"] == 0
    assert report["warning_count"] == 0
    assert report["layout_count"] == 1


def test_detects_out_of_frame_text_bleed(tmp_path: Path):
    dxf_path = tmp_path / "bleed.dxf"
    doc = _make_clean_gbt_a0(dxf_path)
    layout = doc.layouts.get("01-ga")
    layout.add_text("CLIPPED LABEL", dxfattribs={"height": 5.0, "insert": (5, 400)})
    doc.saveas(dxf_path)

    report = audit_dxf_sheets(dxf_path, profile="gbt")
    codes = [f["code"] for f in report["layouts"][0]["findings"]]

    assert report["passed"] is False
    assert "TEXT_OUT_OF_FRAME" in codes


def test_detects_text_overlap_as_warning_and_fails_strict(tmp_path: Path):
    dxf_path = tmp_path / "overlap.dxf"
    doc = _make_clean_gbt_a0(dxf_path)
    layout = doc.layouts.get("01-ga")
    layout.add_text("N6 排液 DN40", dxfattribs={"height": 5.0, "insert": (300, 300)})
    layout.add_text("A型固定鞍座", dxfattribs={"height": 5.0, "insert": (310, 301)})
    doc.saveas(dxf_path)

    report = audit_dxf_sheets(dxf_path, profile="gbt")
    codes = [f["code"] for f in report["layouts"][0]["findings"]]

    assert "TEXT_OVERLAP" in codes
    # Text overlap is a calibrated warning by default (avoids brittle font-metric CI blocks)
    assert report["passed"] is True
    assert report["strict_passed"] is False


def test_detects_placeholder_leaks_and_undersized_text(tmp_path: Path):
    dxf_path = tmp_path / "hygiene.dxf"
    doc = _make_clean_gbt_a0(dxf_path)
    layout = doc.layouts.get("01-ga")
    layout.add_text("Material: TBD", dxfattribs={"height": 4.0, "insert": (100, 200)})
    layout.add_text("tiny note", dxfattribs={"height": 1.5, "insert": (100, 260)})
    doc.saveas(dxf_path)

    gbt_report = audit_dxf_sheets(dxf_path, profile="gbt")
    review_report = audit_dxf_sheets(dxf_path, profile="review")

    gbt_codes = {f["code"] for f in gbt_report["layouts"][0]["findings"]}
    assert {"PLACEHOLDER_TEXT", "UNDERSIZED_TEXT"}.issubset(gbt_codes)
    assert gbt_report["passed"] is False
    # In review profile, placeholders and undersized text are warnings rather than hard errors
    assert review_report["passed"] is True
    assert review_report["warning_count"] >= 2


def test_detects_non_gbt_binding_margin_and_zero_length_line(tmp_path: Path):
    dxf_path = tmp_path / "margin_and_degenerate.dxf"
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    layout = doc.layouts.new("01-bad")
    # 20 mm left margin (non-GB/T)
    layout.add_lwpolyline([(20, 10), (1179, 10), (1179, 831), (20, 831)], close=True)
    # Degenerate zero-length line
    layout.add_line((100, 100), (100, 100))
    doc.saveas(dxf_path)

    report = audit_dxf_sheets(dxf_path, profile="gbt")
    codes = {f["code"] for f in report["layouts"][0]["findings"]}

    assert report["passed"] is False
    assert "LEFT_BINDING_MARGIN" in codes
    assert "ZERO_LENGTH_LINE" in codes


@pytest.mark.skipif(not PORTFOLIO_DXF.exists(), reason="Checked-in portfolio DXF missing")
def test_live_audit_on_checked_in_portfolio_cooler_dxf():
    """Verify the validator audits the real 3-sheet A0 portfolio DXF and catches known gaps."""
    report = audit_dxf_sheets(PORTFOLIO_DXF, profile="gbt")

    assert report["layout_count"] == 3
    all_codes = {
        f["code"]
        for lr in report["layouts"]
        for f in lr["findings"]
    }
    # Current cooler_drawing.py uses 20 mm left margin, 400x64 title block, and TBD placeholders
    assert "LEFT_BINDING_MARGIN" in all_codes
    assert "NONSTANDARD_TITLE_BLOCK" in all_codes
    assert "PLACEHOLDER_TEXT" in all_codes


def test_cli_json_output_and_exit_codes(tmp_path: Path):
    clean_dxf = tmp_path / "clean_cli.dxf"
    _make_clean_gbt_a0(clean_dxf)

    proc = subprocess.run(
        [sys.executable, "-m", "validators.common.dxf_sheet_qa", str(clean_dxf), "--strict", "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["strict_passed"] is True
