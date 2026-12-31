"""Tests for validators.common.dxf_diff_lint (DXF structural/ink lint & geometric diff)."""

from __future__ import annotations

import json
from pathlib import Path

import ezdxf
from shapely.geometry import Polygon
import pytest

from validators.common.dxf_diff_lint import (
    APPEARANCE_ALL,
    APPEARANCE_COLOR,
    APPEARANCE_LAYER,
    diff_dxf,
    export_report_json_atomic,
    lint_dxf,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_lint_passes_on_real_checked_in_portfolio_dxfs() -> None:
    cooler_dxf = REPO_ROOT / "portfolio/kerosene_cooler_v2/kerosene_cooler.dxf"
    housing_dxf = REPO_ROOT / "portfolio/housing_v1.dxf"

    cooler_rep = lint_dxf(cooler_dxf)
    assert cooler_rep.conforms is True
    assert cooler_rep.entity_count == 253
    assert cooler_rep.error_count == 0
    assert cooler_rep.sha256 is not None and len(cooler_rep.sha256) == 64

    housing_rep = lint_dxf(housing_dxf)
    assert housing_rep.conforms is True
    assert housing_rep.entity_count == 13
    assert housing_rep.error_count == 0


def test_lint_catches_ink_overlap_duplicates_unclosed_layer0_and_collinear_centerline() -> None:
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    doc.layers.add("OUTLINE", color=7)
    doc.layers.add("CENTERLINE", color=7, linetype="CENTER")
    doc.layers.add("TEXT_DIM", color=7)
    msp = doc.modelspace()

    # 1. Layer-0 violation + zero-length line (empty-geometry)
    msp.add_line((0.0, 0.0), (0.0, 0.0), dxfattribs={"layer": "0"})

    # 2. Duplicate overlapping circle on OUTLINE
    msp.add_circle((50.0, 50.0), radius=10.0, dxfattribs={"layer": "OUTLINE"})
    msp.add_circle((50.0, 50.0), radius=10.0, dxfattribs={"layer": "OUTLINE"})

    # 3. Near-closed polyline left open (gap = 0.2 mm <= 0.5 mm)
    msp.add_lwpolyline(
        [(100.0, 0.0), (140.0, 0.0), (140.0, 30.0), (100.0, 0.2)],
        close=False,
        dxfattribs={"layer": "OUTLINE"},
    )

    # 4. Ink cutting through text (>= 0.5 mm)
    msp.add_text("DN800", height=5.0, dxfattribs={"layer": "TEXT_DIM", "insert": (200.0, 20.0)})
    msp.add_line((195.0, 22.5), (230.0, 22.5), dxfattribs={"layer": "OUTLINE"})

    # 5. Centerline: one collinear overlapping leader (should warn) + one perpendicular crossing (should NOT warn)
    msp.add_line((0.0, 100.0), (100.0, 100.0), dxfattribs={"layer": "CENTERLINE"})
    msp.add_line((20.0, 100.0), (40.0, 100.0), dxfattribs={"layer": "OUTLINE"})  # collinear 20 mm
    msp.add_line((70.0, 80.0), (70.0, 120.0), dxfattribs={"layer": "OUTLINE"})  # transverse crossing

    rep = lint_dxf(doc)
    rule_ids = {f.rule_id for f in rep.findings}
    assert rep.conforms is False
    assert "layer-zero" in rule_ids
    assert "empty-geometry" in rule_ids
    assert "duplicate-geometry" in rule_ids
    assert "unclosed-polyline" in rule_ids
    assert "annotation-ink-overlap" in rule_ids
    # Exactly 1 collinear centerline warning (transverse crossing ignored)
    cl_findings = [f for f in rep.findings if f.rule_id == "leader-centerline-overlap"]
    assert len(cl_findings) == 1
    assert len(rep.defect_clouds) >= 1


def test_diff_real_housing_v1_vs_v2_and_self_identity(tmp_path: Path) -> None:
    v1 = REPO_ROOT / "portfolio/housing_v1.dxf"
    v2 = REPO_ROOT / "portfolio/housing_v2.dxf"

    same = diff_dxf(v1, v1)
    assert same.complete is True
    assert same.identical is True
    assert same.matched_count == 13
    assert len(same.revision_clouds) == 0

    delta = diff_dxf(v1, v2, cloud_margin_mm=5.0)
    assert delta.complete is True
    assert delta.identical is False
    assert len(delta.added) + len(delta.modified) + len(delta.removed) > 0
    assert len(delta.revision_clouds) >= 1
    # Verify CCW exterior orientation of every revision-cloud polygon
    for cloud in delta.revision_clouds:
        poly = Polygon(cloud.exterior, cloud.holes)
        assert poly.exterior.is_ccw

    # Atomic JSON report export
    out_json = export_report_json_atomic(delta, tmp_path / "housing_diff.json")
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["identical"] is False


def test_diff_preserves_multiplicity_and_appearance_bitmask() -> None:
    doc_a = ezdxf.new("R2010")
    doc_b = ezdxf.new("R2010")
    doc_a.layers.add("A", color=7)
    doc_b.layers.add("A", color=7)
    doc_b.layers.add("B", color=7)

    # Multiplicity: 2 identical lines in A vs 1 line in B -> must detect 1 removed!
    doc_a.modelspace().add_line((0.0, 0.0), (50.0, 0.0), dxfattribs={"layer": "A", "color": 7})
    doc_a.modelspace().add_line((0.0, 0.0), (50.0, 0.0), dxfattribs={"layer": "A", "color": 7})
    doc_b.modelspace().add_line((0.0, 0.0), (50.0, 0.0), dxfattribs={"layer": "A", "color": 7})

    # Appearance-only change on a circle (layer A -> layer B)
    doc_a.modelspace().add_circle((80.0, 20.0), radius=10.0, dxfattribs={"layer": "A", "color": 7})
    doc_b.modelspace().add_circle((80.0, 20.0), radius=10.0, dxfattribs={"layer": "B", "color": 7})

    strict = diff_dxf(doc_a, doc_b, appearance_mask=APPEARANCE_ALL)
    assert strict.identical is False
    assert len(strict.removed) == 1
    assert len(strict.modified) == 1
    assert strict.modified[0].detail == "appearance_changed"

    # Ignoring layer mask turns the circle into an exact match, while multiplicity diff remains!
    color_only = diff_dxf(doc_a, doc_b, appearance_mask=APPEARANCE_COLOR)
    assert len(color_only.modified) == 0
    assert len(color_only.removed) == 1
    assert color_only.matched_count == 2


def test_diff_fails_closed_on_unsupported_entity() -> None:
    doc_a = ezdxf.new("R2010")
    doc_b = ezdxf.new("R2010")
    doc_a.modelspace().add_spline([(0, 0), (10, 5), (20, 0)])
    doc_b.modelspace().add_spline([(0, 0), (10, 5), (20, 0)])

    rep = diff_dxf(doc_a, doc_b)
    assert rep.complete is False
    assert rep.identical is False
    assert len(rep.unsupported_entities) == 2
