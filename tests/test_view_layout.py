"""Tests for autocad.scripts.view_layout (GB/T 14692 auto-layout & provenance engine)."""

from __future__ import annotations

import json
from pathlib import Path

import ezdxf
from ezdxf import recover
import pytest

from autocad.scripts.view_layout import (
    LayoutRect,
    PartExtents,
    ProvenanceRegister,
    classify_provenance,
    compute_inner_frame,
    export_layout_json_atomic,
    export_preview_dxf_atomic,
    largest_empty_rect,
    map_point_to_zone,
    solve_multiview_layout,
)


def test_gbt14692_first_angle_alignment_and_zero_exclusion_overlap_kerosene_cooler(
    tmp_path: Path,
) -> None:
    # Real kerosene_cooler.yaml overall extents (~9528 x 970 x 1210 mm)
    extents = PartExtents(length_x_mm=9528.0, depth_y_mm=970.0, height_z_mm=1210.0)
    plan = solve_multiview_layout(
        extents,
        views=("front", "top", "left"),
        projection="first_angle",
        sheet_size="A1",
        binding=True,
        bom_height_mm=65.0,
        hgt_tables_width_mm=160.0,
        hgt_tables_height_mm=150.0,
        tech_notes_width_mm=180.0,
        tech_notes_height_mm=70.0,
        auxiliary_requests={"detail_saddle_120deg": (90.0, 65.0)},
    )

    assert plan.sheet_size == "A1"
    assert plan.projection == "first_angle"
    assert plan.scale_label in ("1:15", "1:20", "1:25", "1:30", "1:40", "1:50")

    front = plan.views["front"]
    top = plan.views["top"]
    left = plan.views["left"]

    # GB/T 14692 first-angle projection invariants:
    # 1) Top view strictly below Front view & aligned on X center
    assert top.geometry_box.ymax < front.geometry_box.ymin
    assert top.geometry_box.cx == pytest.approx(front.geometry_box.cx, abs=1e-6)
    # 2) Left view strictly to the right of Front view & aligned on Y center
    assert left.geometry_box.xmin > front.geometry_box.xmax
    assert left.geometry_box.cy == pytest.approx(front.geometry_box.cy, abs=1e-6)

    # Post-layout gutter relaxation should expand beyond min_gutter_mm (12 mm)
    assert plan.horizontal_gutter_mm >= 12.0
    assert plan.vertical_gutter_mm >= 12.0

    # Auxiliary saddle detail view placed via largest_empty_rect
    assert "detail_saddle_120deg" in plan.auxiliary_views
    aux = plan.auxiliary_views["detail_saddle_120deg"]

    # Zero interior overlap across all views, auxiliary views, and exclusions
    all_views = [front.reserved_box, top.reserved_box, left.reserved_box, aux.reserved_box]
    for vb in all_views:
        assert plan.inner_frame.contains(vb)
        for ex in plan.exclusions:
            assert vb.interior_overlap_area(ex) == pytest.approx(0.0, abs=1e-6)
    for i in range(len(all_views)):
        for j in range(i + 1, len(all_views)):
            assert all_views[i].interior_overlap_area(all_views[j]) == pytest.approx(0.0, abs=1e-6)

    # Atomic preview DXF + ezdxf.recover + monochrome ACI 7 verification
    dxf_path = export_preview_dxf_atomic(plan, tmp_path / "cooler_layout_preview.dxf")
    doc, auditor = recover.readfile(dxf_path)
    assert not auditor.has_errors
    assert doc.units == ezdxf.units.MM
    for e in doc.modelspace():
        assert e.dxf.get("color", 256) in (0, 7, 256)


def test_auto_sheet_selection_for_compact_housing_v1_and_third_angle() -> None:
    # Real housing_v1.yaml extents (120 x 80 x 35 mm)
    extents = PartExtents(length_x_mm=120.0, depth_y_mm=80.0, height_z_mm=35.0)
    plan = solve_multiview_layout(
        extents,
        views=("front", "top", "right"),
        projection="third_angle",
        sheet_size=None,
        binding=True,
    )
    # Compact part should land cleanly on A4 or A3 at 1:1 or 1:1.5 or 1:2
    assert plan.sheet_size in ("A4", "A3")
    assert plan.scale_ratio >= 0.5
    # Third-angle invariant: Top view is ABOVE Front view
    assert plan.views["top"].geometry_box.ymin > plan.views["front"].geometry_box.ymax
    assert plan.views["top"].geometry_box.cx == pytest.approx(
        plan.views["front"].geometry_box.cx, abs=1e-6
    )


def test_largest_empty_rect_avoids_obstacles_deterministically() -> None:
    drawable = LayoutRect(0.0, 0.0, 400.0, 300.0)
    obstacles = [
        LayoutRect(220.0, 0.0, 400.0, 60.0, label="title_block"),
        LayoutRect(20.0, 120.0, 200.0, 260.0, label="front_view"),
    ]
    best = largest_empty_rect(drawable, obstacles, target_wh=(100.0, 80.0), margin_mm=5.0)
    assert best is not None
    assert best.width >= 100.0 and best.height >= 80.0
    for obs in obstacles:
        assert best.interior_overlap_area(obs) == pytest.approx(0.0, abs=1e-6)


def test_iso5457_reference_zone_skips_i_and_o() -> None:
    frame = compute_inner_frame("A1", binding=True)
    top_left = map_point_to_zone("A1", frame.xmin + 1.0, frame.ymax - 1.0, binding=True)
    bottom_right = map_point_to_zone("A1", frame.xmax - 1.0, frame.ymin + 1.0, binding=True)
    assert top_left == "A1"
    # A1 has 12 rows -> 12th letter skipping 'I' is 'M', 16 columns -> 'M16'
    assert bottom_right == "M16"
    assert "I" not in bottom_right and "O" not in bottom_right


def test_provenance_register_non_vacuous_and_atomic_json_sidecar(tmp_path: Path) -> None:
    assert classify_provenance("GB/T 150-2011") == "source"
    assert classify_provenance("calc: wall_t + CA") == "calc"
    assert classify_provenance("assume: saddle A/L=0.2") == "assumption"
    assert classify_provenance("pending TBD confirm") == "tbd"

    # Empty register must NEVER vacuously pass
    empty_audit = ProvenanceRegister().audit()
    assert empty_audit["checked"] == 0
    assert empty_audit["conforms"] is False

    reg = ProvenanceRegister()
    reg.record(view="front", label="DN800", value_mm=800.0, provenance="specs/kerosene_cooler.yaml", zone="C4")
    reg.record(view="front", label="L=9528", value_mm=9528.0, provenance="calc: tube_length+channels", zone="C6")
    ok_audit = reg.audit(fail_on_tbd=True)
    assert ok_audit["conforms"] is True
    assert ok_audit["checked"] == 2

    reg.record(view="left", label="H_saddle", value_mm=120.0, provenance="TBD advisor sign-off", zone="D11")
    fail_audit = reg.audit(fail_on_tbd=True)
    assert fail_audit["conforms"] is False
    assert fail_audit["counts"]["tbd"] == 1

    # Export atomic JSON sidecar
    plan = solve_multiview_layout(PartExtents(120.0, 80.0, 35.0), sheet_size="A3")
    json_path = export_layout_json_atomic(plan, tmp_path / "housing.layout.json", provenance_audit=ok_audit)
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded["layout"]["sheet_size"] == "A3"
    assert loaded["provenance_audit"]["conforms"] is True
