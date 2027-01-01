"""Unit & real-artifact integration tests for `validators.common.step_static_lint`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from validators.common.step_static_lint import (
    GATE_METHOD_VERSION,
    diff_step_files,
    lint_step_file,
    lint_step_text,
    main,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
HOUSING_V1 = REPO_ROOT / "portfolio" / "housing_v1.step"
HOUSING_V2 = REPO_ROOT / "portfolio" / "housing_v2.step"

MINIMAL_VALID_STEP = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('Minimal test; with semicolon'),'2;1');
FILE_NAME('minimal.step','2026-12-31T00:00:00',('Author'),('Org'),'Proc','Tool','');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
/* Multi-line block comment with fake ; and #999 inside */
#1 = PRODUCT('P1','Housing ''Rev A''','',());
#2 = MANIFOLD_SOLID_BREP('Body',#3);
#3 = CLOSED_SHELL('',(#4));
#4 = ADVANCED_FACE('',(),#5,.T.);
#5 = PLANE('',#6);
#6 = AXIS2_PLACEMENT_3D('',#7,#8,#9);
#7 = CARTESIAN_POINT('',(0.,0.,0.));
#8 = DIRECTION('',(0.,0.,1.));
#9 = DIRECTION('',(1.,0.,0.));
#10 = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );
#11 = UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),#10,'distance_accuracy_value','');
ENDSEC;
END-ISO-10303-21;
"""


def test_minimal_valid_step_passes_with_confidence_budget() -> None:
    report = lint_step_text(
        MINIMAL_VALID_STEP,
        expected_unit="mm",
        expected_solid_count=1,
        expected_product_names=["Housing 'Rev A'"],
    )
    assert report.passed is True
    assert report.exit_code == 0
    assert report.error_count == 0
    assert report.warning_count == 0
    assert report.gate_method_version == GATE_METHOD_VERSION
    assert report.summary.application_protocol == "AP214"
    assert report.summary.length_unit == "mm"
    assert report.summary.uncertainty_value == pytest.approx(1e-7)
    assert report.summary.manifold_solid_brep_count == 1
    assert report.summary.closed_shell_count == 1
    assert report.summary.advanced_face_count == 1
    assert report.summary.surface_breakdown == {"PLANE": 1}
    assert report.summary.product_names == ["Housing 'Rev A'"]
    assert "part21_framing" in report.confidence_budget.checked
    assert "occt_brep_boolean_interference_volume" in report.confidence_budget.not_checked


def test_detects_missing_header_and_footer() -> None:
    broken = "DATA;\n#1 = PRODUCT('P','P','',());\nENDSEC;\n"
    report = lint_step_text(broken, require_solid=False)
    rules = {f.rule for f in report.findings}
    assert report.passed is False
    assert report.exit_code == 1
    assert "missing-iso-header" in rules
    assert "missing-header-section" in rules
    assert "missing-iso-footer" in rules


def test_detects_duplicate_entity_id_with_line_caret() -> None:
    bad = MINIMAL_VALID_STEP.replace(
        "#9 = DIRECTION('',(1.,0.,0.));",
        "#9 = DIRECTION('',(1.,0.,0.));\n#9 = DIRECTION('',(0.,1.,0.));",
    )
    report = lint_step_text(bad)
    dups = [f for f in report.findings if f.rule == "duplicate-entity-id"]
    assert report.passed is False
    assert len(dups) == 1
    assert dups[0].entity_id == 9
    assert dups[0].line is not None
    assert dups[0].caret_context is not None and "^" in dups[0].caret_context


def test_detects_dangling_reference_and_self_reference() -> None:
    bad = MINIMAL_VALID_STEP.replace("#3 = CLOSED_SHELL('',(#4));", "#3 = CLOSED_SHELL('',(#4,#999,#3));")
    report = lint_step_text(bad)
    rules = {f.rule for f in report.findings}
    assert report.passed is False
    assert "dangling-reference" in rules
    assert "self-reference" in rules


def test_detects_double_comma_double_semicolon_unbalanced_parens_and_nan() -> None:
    bad = MINIMAL_VALID_STEP.replace(
        "#7 = CARTESIAN_POINT('',(0.,0.,0.));",
        "#7 = CARTESIAN_POINT('',(0.,,NaN));;\n#12 = DIRECTION('',(1.,0.,0.);",
    )
    report = lint_step_text(bad)
    rules = {f.rule for f in report.findings}
    assert report.passed is False
    assert "double-comma" in rules
    assert "double-semicolon" in rules
    assert "non-finite-number" in rules
    assert "unbalanced-parens" in rules


def test_detects_open_shell_warning_vs_forbid_error() -> None:
    with_open = MINIMAL_VALID_STEP.replace(
        "#11 = UNCERTAINTY_MEASURE_WITH_UNIT",
        "#12 = OPEN_SHELL('',(#4));\n#11 = UNCERTAINTY_MEASURE_WITH_UNIT",
    )
    warn_rep = lint_step_text(with_open, forbid_open_shells=False)
    assert warn_rep.passed is True
    assert warn_rep.exit_code == 2
    assert any(f.rule == "open-shell-present" and f.severity == "warning" for f in warn_rep.findings)

    err_rep = lint_step_text(with_open, forbid_open_shells=True)
    assert err_rep.passed is False
    assert err_rep.exit_code == 1
    assert any(f.rule == "open-shell-present" and f.severity == "error" for f in err_rep.findings)


def test_detects_solid_without_closed_shell_and_empty_closed_shell() -> None:
    broken = MINIMAL_VALID_STEP.replace("#2 = MANIFOLD_SOLID_BREP('Body',#3);", "#2 = MANIFOLD_SOLID_BREP('Body',#5);")
    broken = broken.replace("#3 = CLOSED_SHELL('',(#4));", "#3 = CLOSED_SHELL('',());")
    report = lint_step_text(broken)
    rules = {f.rule for f in report.findings}
    assert report.passed is False
    assert "solid-without-closed-shell" in rules
    assert "empty-closed-shell" in rules


def test_detects_unit_and_bom_reconciliation_mismatches() -> None:
    report = lint_step_text(
        MINIMAL_VALID_STEP,
        expected_unit="m",
        expected_solid_count=3,
        expected_product_names=["Housing 'Rev A'", "MissingPart"],
    )
    rules = {f.rule for f in report.findings}
    assert report.passed is False
    assert "unit-mismatch" in rules
    assert "expected-solid-count-mismatch" in rules
    assert "expected-product-missing" in rules


@pytest.mark.skipif(not HOUSING_V1.exists() or not HOUSING_V2.exists(), reason="Portfolio STEP fixtures missing")
def test_real_portfolio_housing_steps_and_diff() -> None:
    r1 = lint_step_file(HOUSING_V1, expected_unit="mm", expected_solid_count=1)
    r2 = lint_step_file(HOUSING_V2, expected_unit="mm", expected_solid_count=1)
    assert r1.passed is True and r1.exit_code == 0
    assert r2.passed is True and r2.exit_code == 0
    assert r1.summary.total_entities > 1000
    assert r1.summary.advanced_face_count > 10
    assert "PLANE" in r1.summary.surface_breakdown
    assert "CYLINDRICAL_SURFACE" in r1.summary.surface_breakdown

    diff = diff_step_files(HOUSING_V1, HOUSING_V2)
    assert diff.before_passed is True
    assert diff.after_passed is True
    assert diff.length_unit_before == "mm"
    assert diff.length_unit_after == "mm"
    assert isinstance(diff.to_dict(), dict)

    same_diff = diff_step_files(HOUSING_V1, HOUSING_V1)
    assert same_diff.changed is False
    assert all(v == 0 for v in same_diff.deltas.values())


@pytest.mark.skipif(not HOUSING_V1.exists() or not HOUSING_V2.exists(), reason="Portfolio STEP fixtures missing")
def test_cli_lint_and_diff_json(capsys: pytest.CaptureFixture[str]) -> None:
    rc_lint = main(["lint", str(HOUSING_V1), "--expected-unit", "mm", "--json"])
    assert rc_lint == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["summary"]["length_unit"] == "mm"

    rc_diff = main(["diff", str(HOUSING_V1), str(HOUSING_V2), "--json"])
    assert rc_diff == 0
    diff_payload = json.loads(capsys.readouterr().out)
    assert diff_payload["before_passed"] is True
    assert diff_payload["after_passed"] is True


def test_reject_missing_section_terminators():
    for left, right in (MINIMAL_VALID_STEP.partition("ENDSEC;")[::2], MINIMAL_VALID_STEP.rpartition("ENDSEC;")[::2]):
        broken = left + right
        report = lint_step_text(broken)
        assert not report.passed
        assert any(item.rule == "missing-endsec" for item in report.findings)
