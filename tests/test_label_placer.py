"""Tests for autocad.scripts.label_placer (2D callout & dimension collision solver)."""

from __future__ import annotations

import math
from pathlib import Path

import ezdxf
from shapely.geometry import Point

from autocad.scripts.label_placer import (
    CalloutRequest,
    LinearDimRequest,
    PlacerConfig,
    RadialDimRequest,
    Rect2D,
    circle_arrow_clears_ring,
    emit_callouts_to_dxf,
    solve_sheet_labels,
    sort_witness_points,
)


def test_callout_fan_places_without_bubble_overlap_or_title_block_collision() -> None:
    # A3 printable frame with GB/T 10609.1 180x56 title block + bottom-up BOM above it
    sheet = Rect2D(25.0, 10.0, 410.0, 287.0)
    title_and_bom = Rect2D(230.0, 10.0, 410.0, 130.0)
    view = Rect2D(70.0, 90.0, 210.0, 210.0)

    callouts = [
        CalloutRequest(item_id=f"item_{i}", label=str(i), anchor=(90.0 + i * 18.0, 195.0), view_rect=view, preferred_side="top")
        for i in range(1, 7)
    ]
    report = solve_sheet_labels(
        sheet,
        exclusions=[title_and_bom, view],
        callouts=callouts,
    )
    assert report.clean
    assert len(report.callouts) == 6
    assert report.residual_crossings == []

    # Verify pairwise zero bubble overlap and zero title-block overlap
    tb_poly = title_and_bom.to_polygon()
    for i, ca in enumerate(report.callouts):
        pa = Point(ca.bubble_center).buffer(ca.bubble_radius_mm)
        assert not pa.intersects(tb_poly)
        assert sheet.to_polygon().contains(pa)
        for cb in report.callouts[i + 1 :]:
            dist = math.hypot(
                ca.bubble_center[0] - cb.bubble_center[0],
                ca.bubble_center[1] - cb.bubble_center[1],
            )
            assert dist >= ca.bubble_radius_mm + cb.bubble_radius_mm


def test_linear_dim_nested_span_ordering_and_witness_sorting() -> None:
    # Reversed witness points must be sorted ascending
    p1, p2 = sort_witness_points((180.0, 100.0), (80.0, 100.0), "horizontal")
    assert p1 == (80.0, 100.0) and p2 == (180.0, 100.0)

    sheet = Rect2D(10.0, 10.0, 410.0, 287.0)
    view = Rect2D(80.0, 80.0, 220.0, 180.0)

    # Inner span [100, 160] and outer span [80, 220] on the same top side
    dims = [
        LinearDimRequest("outer", "140.0", (220.0, 180.0), (80.0, 180.0), "horizontal", "top", view),
        LinearDimRequest("inner", "60.0", (160.0, 180.0), (100.0, 180.0), "horizontal", "top", view),
    ]
    report = solve_sheet_labels(sheet, exclusions=[view], linear_dims=dims)
    assert report.clean
    by_id = {d.item_id: d for d in report.linear_dims}
    assert by_id["inner"].p1[0] < by_id["inner"].p2[0]
    assert by_id["outer"].p1[0] < by_id["outer"].p2[0]
    # Shorter inner span must sit strictly closer to the view than outer overall span
    assert by_id["inner"].dim_line_pos < by_id["outer"].dim_line_pos


def test_analytical_circle_arrow_clearance_rejects_obstructed_concentric_ring() -> None:
    # Inner bore R=10, outer concentric ring R=12 -> 4 mm arrow pointing outward from R=10 hits R=12
    tip = (10.0, 0.0)
    arrow = [tip, (14.0, 0.6), (14.0, -0.6)]
    assert circle_arrow_clears_ring(arrow, (0.0, 0.0), 10.0, 0.35, is_target_circle=True)
    assert not circle_arrow_clears_ring(arrow, (0.0, 0.0), 12.0, 0.35, is_target_circle=False)
    # Outer ring R=20 is well clear of the 4 mm arrow (ends at R=14)
    assert circle_arrow_clears_ring(arrow, (0.0, 0.0), 20.0, 0.35, is_target_circle=False)


def test_radial_dim_avoids_concentric_obstruction_or_reports_unplaced() -> None:
    sheet = Rect2D(10.0, 10.0, 410.0, 287.0)
    view = Rect2D(100.0, 100.0, 200.0, 200.0)

    # Unobstructed bore at (150, 150) R=15
    ok_report = solve_sheet_labels(
        sheet,
        exclusions=[view],
        model_circles=[((150.0, 150.0), 15.0, 0.35)],
        radial_dims=[RadialDimRequest("d1", "Ø30", (150.0, 150.0), 15.0, view)],
    )
    assert ok_report.clean
    assert len(ok_report.radial_dims) == 1
    assert ok_report.radial_dims[0].angle_deg % 90 != 0

    # Concentric outer ring at R=17 blocks every outward 4 mm arrow from R=15 -> must fail closed
    blocked_report = solve_sheet_labels(
        sheet,
        exclusions=[view],
        model_circles=[((150.0, 150.0), 15.0, 0.35), ((150.0, 150.0), 17.0, 0.35)],
        radial_dims=[RadialDimRequest("d_blocked", "Ø30", (150.0, 150.0), 15.0, view)],
    )
    assert not blocked_report.clean
    assert any(u.item_id == "d_blocked" for u in blocked_report.unplaced)


def test_emit_callouts_to_dxf_round_trip(tmp_path: Path) -> None:
    sheet = Rect2D(25.0, 10.0, 410.0, 287.0)
    view = Rect2D(80.0, 90.0, 220.0, 200.0)
    report = solve_sheet_labels(
        sheet,
        exclusions=[view],
        callouts=[
            CalloutRequest("c1", "1", (110.0, 180.0), view, preferred_side="top"),
            CalloutRequest("c2", "2", (170.0, 180.0), view, preferred_side="top"),
        ],
    )
    assert report.clean

    doc = ezdxf.new("R2018")
    doc.units = ezdxf.units.MM
    handles = emit_callouts_to_dxf(doc.modelspace(), report.callouts)
    assert len(handles) == 8  # 2 lines + 1 circle + 1 text per callout

    out_path = tmp_path / "callouts.dxf"
    doc.saveas(out_path)
    reopened = ezdxf.readfile(out_path)
    circles = list(reopened.modelspace().query("CIRCLE[layer=='CALLOUTS']"))
    texts = list(reopened.modelspace().query("TEXT[layer=='CALLOUTS']"))
    assert len(circles) == 2
    assert {t.dxf.text for t in texts} == {"1", "2"}


def test_fail_closed_when_sheet_too_small_for_callout() -> None:
    tiny_sheet = Rect2D(0.0, 0.0, 10.0, 10.0)
    view = Rect2D(1.0, 1.0, 9.0, 9.0)
    report = solve_sheet_labels(
        tiny_sheet,
        exclusions=[view],
        callouts=[CalloutRequest("c_fail", "1", (5.0, 5.0), view)],
        config=PlacerConfig(default_bubble_radius_mm=4.0),
    )
    assert not report.clean
    assert len(report.unplaced) == 1
    assert report.unplaced[0].item_id == "c_fail"
