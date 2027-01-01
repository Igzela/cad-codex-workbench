"""Golden-handbook unit & QA tests for `validators.common.iso_fits_and_balloons`."""

from __future__ import annotations

import json

import pytest

from validators.common.iso_fits_and_balloons import (
    GATE_METHOD_VERSION,
    BalloonMarker,
    BomItem,
    assign_stable_balloons,
    audit_fit_callout,
    compute_sheet_zone,
    iso2768_general_tolerance,
    iso286_fit,
    iso286_limit,
    main,
    reconcile_bom_balloons,
)


def test_iso286_golden_handbook_fits_and_delta_exceptions() -> None:
    # Ø25 H7/g6 clearance fit: H7 (+21/0 um), g6 (-7/-20 um)
    fit_clr = iso286_fit(25.0, "H7", "g6")
    assert fit_clr.fit_kind == "clearance"
    assert (fit_clr.hole.upper_um, fit_clr.hole.lower_um) == (21.0, 0.0)
    assert (fit_clr.shaft.upper_um, fit_clr.shaft.lower_um) == (-7.0, -20.0)
    assert (fit_clr.min_clearance_um, fit_clr.max_clearance_um) == (7.0, 41.0)

    # Ø50 H7/k6 transition fit: H7 (+25/0 um), k6 (+18/+2 um)
    fit_tr = iso286_fit(50.0, "H7", "k6")
    assert fit_tr.fit_kind == "transition"
    assert (fit_tr.min_clearance_um, fit_tr.max_clearance_um) == (-18.0, 23.0)

    # Ø50 H7/p6 interference fit: H7 (+25/0 um), p6 (+42/+26 um)
    fit_int = iso286_fit(50.0, "H7", "p6")
    assert fit_int.fit_kind == "interference"
    assert (fit_int.min_clearance_um, fit_int.max_clearance_um) == (-42.0, -1.0)

    # Ø50 K7 hole with Delta = IT7(25) - IT6(16) = 9 -> ES = -2 + 9 = +7 um, EI = -18 um
    k7 = iso286_limit(50.0, "K7")
    assert (k7.upper_um, k7.lower_um) == (7.0, -18.0)

    # ISO 286-1 unique exception: 250 < d <= 315 mm M6 hole has ES = -9 um (not -11 um)
    m6_300 = iso286_limit(300.0, "M6")
    assert (m6_300.upper_um, m6_300.lower_um) == (-9.0, -41.0)

    # Odd-micron JS7 (25 mm -> IT7 = 21 um -> ±10 um)
    js7 = iso286_limit(25.0, "JS7")
    assert (js7.upper_um, js7.lower_um) == (10.0, -10.0)


def test_defensive_fit_callout_auditor_catches_stale_text() -> None:
    ok_res = audit_fit_callout("Ø25 H7 (+0.021/0)")
    assert ok_res.passed is True
    assert ok_res.expected_upper_mm == pytest.approx(0.021)
    assert ok_res.expected_lower_mm == pytest.approx(0.0)

    # 200 mm is in (180, 250] where H7 is +0.046/0, NOT +0.040/0
    stale_res = audit_fit_callout("⌀200 H7 (+0.040/0)")
    assert stale_res.passed is False
    assert stale_res.expected_upper_mm == pytest.approx(0.046)
    assert "Stale/mismatched" in stale_res.message

    fit_only = audit_fit_callout("Ø50 H7/g6")
    assert fit_only.passed is True
    assert fit_only.shaft_class == "g6"


def test_iso2768_general_tolerances_and_sub_half_mm_guard() -> None:
    assert iso2768_general_tolerance(25.0, "m").tolerance_value == pytest.approx(0.2)
    assert iso2768_general_tolerance(100.0, "m").tolerance_value == pytest.approx(0.3)
    assert iso2768_general_tolerance(800.0, "m").tolerance_value == pytest.approx(0.8)
    assert iso2768_general_tolerance(3000.0, "m").tolerance_value == pytest.approx(2.0)

    # < 0.5 mm must NOT crash; returns None with requires_explicit_tolerance=True
    sub = iso2768_general_tolerance(0.3, "m")
    assert sub.tolerance_value is None
    assert sub.requires_explicit_tolerance is True

    # Chamfer & angular
    ch = iso2768_general_tolerance(2.0, "m", kind="chamfer")
    assert ch.tolerance_value == pytest.approx(0.2)
    ang = iso2768_general_tolerance(30.0, "m", kind="angular")
    assert ang.unit == "deg"
    assert ang.tolerance_value == pytest.approx(0.5)


def test_stable_ballooning_prevents_cascading_renumber() -> None:
    rev1 = ["shell", "baffle", "tube_bundle"]
    rev2 = ["shell", "tube_bundle", "saddle_left", "nozzle_dn100"]
    res = assign_stable_balloons(rev1, rev2)

    by_id = {a.source_id: a.item_no for a in res.assignments}
    assert by_id == {
        "shell": 1,
        "tube_bundle": 3,
        "saddle_left": 4,
        "nozzle_dn100": 5,
    }
    assert res.retired_source_ids == ["baffle"]
    assert [a.source_id for a in res.assignments if a.is_new] == ["saddle_left", "nozzle_dn100"]


def test_iso5457_sheet_zoning_skips_i_and_o() -> None:
    # A0 sheet: 1189 x 841 mm -> ~17 rows (A..S skipping I, O)
    assert compute_sheet_zone(10.0, 830.0, 1189.0, 841.0) == "A1"
    # Verify no zone ever contains 'I' or 'O' across full sheet height
    zones = {compute_sheet_zone(25.0, y, 1189.0, 841.0)[0] for y in range(0, 841, 10)}
    assert "I" not in zones
    assert "O" not in zones


def test_reconcile_bom_balloons_detects_missing_and_orphan() -> None:
    bom = [BomItem(1, "Shell", 1), BomItem(2, "Tubesheet", 2), BomItem(3, "Tube", 392)]
    balloons_ok = [
        BalloonMarker(1, 300.0, 500.0),
        BalloonMarker(2, 150.0, 500.0),
        BalloonMarker(3, 450.0, 500.0),
    ]
    rep_ok = reconcile_bom_balloons(bom, balloons_ok)
    assert rep_ok.passed is True
    assert rep_ok.exit_code == 0
    assert rep_ok.gate_method_version == GATE_METHOD_VERSION
    assert rep_ok.matched_item_nos == [1, 2, 3]

    balloons_bad = [BalloonMarker(1, 300.0, 500.0), BalloonMarker(9, 700.0, 200.0)]
    rep_bad = reconcile_bom_balloons(bom, balloons_bad)
    assert rep_bad.passed is False
    assert rep_bad.exit_code == 1
    assert rep_bad.missing_balloons == [2, 3]
    assert rep_bad.orphan_balloons == [9]


def test_cli_fit_and_audit_callout(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["fit", "25", "H7", "g6", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["fit_kind"] == "clearance"

    assert main(["audit-callout", "Ø25 H7 (+0.021/0)", "--json"]) == 0
    aud_ok = json.loads(capsys.readouterr().out)
    assert aud_ok["passed"] is True

    assert main(["audit-callout", "Ø200 H7 (+0.040/0)", "--json"]) == 1
    aud_bad = json.loads(capsys.readouterr().out)
    assert aud_bad["passed"] is False


def test_reject_partially_parsed_fit():
    for text in ("Ø25 H7/G6", "Ø25 H7/g", "Ø25 H7 (+0.021/?)", "-25 H7"):
        assert not audit_fit_callout(text).passed
