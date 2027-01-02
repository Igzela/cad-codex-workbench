"""Unit, DXF-integration, and CLI tests for pure-Python GD&T rules (zero-OCCT)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys

import ezdxf
import pytest

from validators.common.gdt_rules import (
    CHARACTERISTICS,
    DatumRef,
    FeatureControlFrame,
    PmiRequirement,
    STANDARD_ASME,
    STANDARD_ISO_GBT,
    analyze_drf_dof,
    audit_dxf_gdt,
    audit_pmi_completeness,
    compute_virtual_condition,
    main,
    parse_fcf_string,
    validate_fcf,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_DXF = REPO_ROOT / "portfolio/kerosene_cooler_v2/kerosene_cooler.dxf"


def _make_dxf_with_tolerances(path: Path, contents: list[str]) -> Path:
    """Create a minimal R2010 DXF containing native TOLERANCE entities."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for idx, content in enumerate(contents):
        msp.new_entity("TOLERANCE", {"content": content, "insert": (0.0, idx * 20.0, 0.0)})
    doc.saveas(path)
    return path


def _issue_codes(issues) -> set[str]:
    out = set()
    for item in issues:
        c = item.get("code") if isinstance(item, dict) else getattr(item, "code", None)
        if c:
            out.add(c)
    return out



def _has_error(issues, code=None) -> bool:
    for item in issues:
        sev = item.get("severity") if isinstance(item, dict) else getattr(item, "severity", None)
        c = item.get("code") if isinstance(item, dict) else getattr(item, "code", None)
        if sev == "ERROR" and (code is None or c == code):
            return True
    return False



# ---------------------------------------------------------------------------
# 1. FCF string parsing
# ---------------------------------------------------------------------------


def test_parse_fcf_string_variants_and_invalid():
    all_chars = {c for grp in CHARACTERISTICS.values() for c in grp}
    assert "position" in all_chars and len(all_chars) == 14
    assert "perpendicularity" in all_chars
    assert "flatness" in all_chars

    # Unicode FCF notation
    fcf_uni = parse_fcf_string("|⌖|Ø0.2Ⓜ|A|B|C|")
    assert fcf_uni.characteristic == "position"
    assert fcf_uni.diameter_zone is True
    assert fcf_uni.tolerance == pytest.approx(0.2)
    assert fcf_uni.modifier == "M"
    assert [d.label for d in fcf_uni.datums] == ["A", "B", "C"]

    # AutoCAD GDT font escape sequence notation
    fcf_acad = parse_fcf_string(r"{\Fgdt;j}%%v{\Fgdt;n}0.05{\Fgdt;m}%%vA%%vB")
    assert fcf_acad.characteristic == "position"
    assert fcf_acad.diameter_zone is True
    assert fcf_acad.tolerance == pytest.approx(0.05)
    assert fcf_acad.modifier == "M"
    assert [d.label for d in fcf_acad.datums] == ["A", "B"]

    # ASCII keyword notation
    fcf_ascii = parse_fcf_string("|perpendicularity|0.05|A|")
    assert fcf_ascii.characteristic == "perpendicularity"
    assert fcf_ascii.diameter_zone is False
    assert fcf_ascii.tolerance == pytest.approx(0.05)
    assert fcf_ascii.modifier is None
    assert [d.label for d in fcf_ascii.datums] == ["A"]

    # Malformed strings must raise ValueError
    with pytest.raises(ValueError):
        parse_fcf_string("not-a-valid-fcf")
    with pytest.raises(ValueError):
        parse_fcf_string("|unknown_symbol|0.1|A|")


# ---------------------------------------------------------------------------
# 2. Form tolerance rules & Zero Tolerance at MMC
# ---------------------------------------------------------------------------


def test_form_tolerance_datums_and_zero_tolerance_rules():
    flat_ok = FeatureControlFrame(
        characteristic="flatness",
        tolerance=0.05,
        diameter_zone=False,
        datums=(),
        feature_is_fos=False,
    )
    res_ok = validate_fcf(flat_ok, standard=STANDARD_ISO_GBT)
    assert res_ok["valid"] is True
    assert res_ok["issues"] == []

    flat_with_datum = FeatureControlFrame(
        characteristic="flatness",
        tolerance=0.05,
        diameter_zone=False,
        datums=(DatumRef("A"),),
        feature_is_fos=False,
    )
    res_datum = validate_fcf(flat_with_datum, standard=STANDARD_ISO_GBT)
    assert res_datum["valid"] is False
    assert len(res_datum["issues"]) >= 1

    # Zero tolerance at RFS (no MMC/LMC modifier) is illegal
    pos_zero_rfs = FeatureControlFrame(
        characteristic="position",
        tolerance=0.0,
        diameter_zone=True,
        modifier=None,
        datums=(DatumRef("A"), DatumRef("B"), DatumRef("C")),
        feature_is_fos=True,
    )
    res_zero_rfs = validate_fcf(pos_zero_rfs, standard=STANDARD_ISO_GBT)
    assert res_zero_rfs["valid"] is False
    assert _has_error(res_zero_rfs["issues"])

    # Zero Tolerance at MMC (0.0Ⓜ) is legal on an FOS feature
    pos_zero_mmc = FeatureControlFrame(
        characteristic="position",
        tolerance=0.0,
        diameter_zone=True,
        modifier="M",
        datums=(DatumRef("A"), DatumRef("B"), DatumRef("C")),
        feature_is_fos=True,
    )
    res_zero_mmc = validate_fcf(pos_zero_mmc, standard=STANDARD_ISO_GBT)
    assert res_zero_mmc["valid"] is True


# ---------------------------------------------------------------------------
# 3. GB/T 1182 (ISO 1101) vs ASME Y14.5-2018 divergence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("characteristic", ["concentricity", "symmetry"])
def test_iso_gbt_vs_asme_deprecated_characteristics_and_size_principle(characteristic: str):
    fcf = FeatureControlFrame(
        characteristic=characteristic,
        tolerance=0.05,
        diameter_zone=(characteristic == "concentricity"),
        datums=(DatumRef("A"),),
        feature_is_fos=True,
    )

    iso_res = validate_fcf(fcf, standard=STANDARD_ISO_GBT)
    assert iso_res["standard"] == STANDARD_ISO_GBT
    assert iso_res["default_size_principle"] == "INDEPENDENCY_ISO_8015"
    assert iso_res["valid"] is True

    asme_res = validate_fcf(fcf, standard=STANDARD_ASME)
    assert asme_res["standard"] == STANDARD_ASME
    assert asme_res["default_size_principle"] == "ENVELOPE_RULE_1"
    assert asme_res["valid"] is False
    assert _has_error(asme_res["issues"], "ASME_DEPRECATED_CHARACTERISTIC")
    assert "ASME_DEPRECATED_CHARACTERISTIC" in _issue_codes(asme_res["issues"])


# ---------------------------------------------------------------------------
# 4. Illegal diameter zone, material modifiers, forbidden/duplicate datums
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("characteristic", ["flatness", "circular_runout", "total_runout"])
def test_illegal_diameter_zone_rejected(characteristic: str):
    datums = () if characteristic == "flatness" else (DatumRef("A", feature_type="cylinder_axis"),)
    fcf = FeatureControlFrame(
        characteristic=characteristic,
        tolerance=0.05,
        diameter_zone=True,
        datums=datums,
        feature_is_fos=(characteristic != "flatness"),
    )
    res = validate_fcf(fcf, standard=STANDARD_ISO_GBT)
    assert res["valid"] is False
    assert _has_error(res["issues"])


def test_illegal_material_modifiers_and_datum_labels_rejected():
    # Ⓜ on total_runout
    runout_mmc = FeatureControlFrame(
        characteristic="total_runout",
        tolerance=0.05,
        modifier="M",
        datums=(DatumRef("A", feature_type="cylinder_axis"),),
        feature_is_fos=True,
    )
    assert validate_fcf(runout_mmc)["valid"] is False

    # Ⓜ on non-FOS planar face
    perp_non_fos = FeatureControlFrame(
        characteristic="perpendicularity",
        tolerance=0.05,
        modifier="M",
        datums=(DatumRef("A"),),
        feature_is_fos=False,
    )
    assert validate_fcf(perp_non_fos)["valid"] is False

    # Ⓜ on non-FOS datum plane
    pos_bad_datum_mod = FeatureControlFrame(
        characteristic="position",
        tolerance=0.2,
        diameter_zone=True,
        modifier="M",
        datums=(DatumRef("A", modifier="M", feature_type="plane", is_fos=False),),
        feature_is_fos=True,
    )
    assert validate_fcf(pos_bad_datum_mod)["valid"] is False

    # Forbidden datum letters I, O, Q
    for bad_label in ("I", "O", "Q"):
        fcf_bad_lbl = FeatureControlFrame(
            characteristic="perpendicularity",
            tolerance=0.05,
            datums=(DatumRef(bad_label),),
            feature_is_fos=False,
        )
        res = validate_fcf(fcf_bad_lbl)
        assert res["valid"] is False, f"Forbidden datum label {bad_label!r} should be rejected"

    # Duplicate datum |A|B|A|
    fcf_dup = FeatureControlFrame(
        characteristic="position",
        tolerance=0.2,
        diameter_zone=True,
        datums=(DatumRef("A"), DatumRef("B"), DatumRef("A")),
        feature_is_fos=True,
    )
    assert validate_fcf(fcf_dup)["valid"] is False


# ---------------------------------------------------------------------------
# 5. DRF DOF kinematic matrix
# ---------------------------------------------------------------------------


def test_drf_dof_kinematic_matrix():
    # Classic 3-2-1 plane-plane-plane constrains all 6 DOFs
    drf_321 = analyze_drf_dof(
        (
            DatumRef("A", feature_type="plane"),
            DatumRef("B", feature_type="plane"),
            DatumRef("C", feature_type="plane"),
        )
    )
    assert drf_321["dof_count"] == 6
    assert drf_321["fully_constrained"] is True
    assert drf_321["unconstrained_dofs"] == []
    assert drf_321["redundant_datums"] == []

    # Cylinder axis (4 DOFs) + perpendicular plane (1 DOF along axis) = 5 DOFs
    drf_cyl_plane = analyze_drf_dof(
        (
            DatumRef("A", feature_type="cylinder_axis", is_fos=True),
            DatumRef("B", feature_type="plane"),
        )
    )
    assert drf_cyl_plane["dof_count"] == 5
    assert drf_cyl_plane["fully_constrained"] is False
    assert len(drf_cyl_plane["unconstrained_dofs"]) == 1

    # 4th datum after 3-2-1 full constraint must be flagged as redundant
    drf_redundant = analyze_drf_dof(
        (
            DatumRef("A", feature_type="plane"),
            DatumRef("B", feature_type="plane"),
            DatumRef("C", feature_type="plane"),
            DatumRef("D", feature_type="plane"),
        )
    )
    assert drf_redundant["dof_count"] == 6
    assert drf_redundant["fully_constrained"] is True
    assert "D" in drf_redundant["redundant_datums"]


# ---------------------------------------------------------------------------
# 6. Exact MMC/LMC Virtual Condition & Bonus Tolerance
# ---------------------------------------------------------------------------


def test_virtual_condition_and_bonus_tolerance_internal_and_external():
    # Internal hole: Ø25.5 +0.10/-0.00, ⌖Ø0.20Ⓜ, actual = 25.56
    hole = compute_virtual_condition(
        feature_kind="internal",
        nominal_size=25.5,
        upper_dev=0.10,
        lower_dev=0.00,
        geo_tol=0.20,
        material_modifier="MMC",
        actual_size=25.56,
    )
    assert hole["mmc_size"] == pytest.approx(25.50)
    assert hole["lmc_size"] == pytest.approx(25.60)
    assert hole["virtual_condition"] == pytest.approx(25.30)
    assert hole["in_size_spec"] is True
    assert hole["bonus_tolerance"] == pytest.approx(0.06)
    assert hole["total_geo_tolerance"] == pytest.approx(0.26)

    # External shaft: Ø25.0 +0.00/-0.05, ⌖Ø0.10Ⓜ, actual = 24.97
    shaft = compute_virtual_condition(
        feature_kind="external",
        nominal_size=25.0,
        upper_dev=0.00,
        lower_dev=-0.05,
        geo_tol=0.10,
        material_modifier="MMC",
        actual_size=24.97,
    )
    assert shaft["mmc_size"] == pytest.approx(25.00)
    assert shaft["lmc_size"] == pytest.approx(24.95)
    assert shaft["virtual_condition"] == pytest.approx(25.10)
    assert shaft["in_size_spec"] is True
    assert shaft["bonus_tolerance"] == pytest.approx(0.03)
    assert shaft["total_geo_tolerance"] == pytest.approx(0.13)

    # LMC on internal hole: LMC = 25.60, VC = 25.60 + 0.20 = 25.80
    hole_lmc = compute_virtual_condition(
        feature_kind="internal",
        nominal_size=25.5,
        upper_dev=0.10,
        lower_dev=0.00,
        geo_tol=0.20,
        material_modifier="LMC",
        actual_size=25.56,
    )
    assert hole_lmc["virtual_condition"] == pytest.approx(25.80)
    assert hole_lmc["in_size_spec"] is True
    assert hole_lmc["bonus_tolerance"] == pytest.approx(0.04)
    assert hole_lmc["total_geo_tolerance"] == pytest.approx(0.24)

    # Out-of-size-spec on hole (actual 25.49 < MMC 25.50)
    hole_oos = compute_virtual_condition(
        feature_kind="internal",
        nominal_size=25.5,
        upper_dev=0.10,
        lower_dev=0.00,
        geo_tol=0.20,
        material_modifier="MMC",
        actual_size=25.49,
    )
    assert hole_oos["in_size_spec"] is False
    assert hole_oos["bonus_tolerance"] == pytest.approx(0.0)

    # Invalid numeric inputs (NaN / negative tolerance)
    with pytest.raises(ValueError):
        compute_virtual_condition(
            feature_kind="internal",
            nominal_size=math.nan,
            upper_dev=0.10,
            lower_dev=0.00,
            geo_tol=0.20,
        )
    with pytest.raises(ValueError):
        compute_virtual_condition(
            feature_kind="external",
            nominal_size=25.0,
            upper_dev=0.00,
            lower_dev=-0.05,
            geo_tol=-0.05,
        )


# ---------------------------------------------------------------------------
# 7. 3-state PMI completeness (stated / gap / decided-none)
# ---------------------------------------------------------------------------


def test_pmi_completeness_three_states():
    reqs = [
        PmiRequirement("R1", "Bolt Circle Holes", "position", required_datums=("A", "B")),
        PmiRequirement("R2", "Sealing Face", "flatness", required_datums=()),
        PmiRequirement("R3", "Nameplate Pad", "flatness", required_datums=()),
    ]
    valid_r1 = parse_fcf_string("|⌖|Ø0.2Ⓜ|A|B|C|")
    valid_r2 = parse_fcf_string("|flatness|0.05|")

    # Missing R2 -> gap detected
    res_gap = audit_pmi_completeness(
        reqs,
        stated_fcfs={"R1": valid_r1},
        decided_none={"R3": "Non-functional cast/sheet pad; general tolerance applies."},
        standard=STANDARD_ISO_GBT,
    )
    assert res_gap["passed"] is False
    assert res_gap["stated_count"] == 1
    assert res_gap["gap_count"] == 1
    assert res_gap["decided_none_count"] == 1
    assert len(res_gap["gaps"]) == 1

    # All 3 covered cleanly (2 stated + 1 decided-none with rationale)
    res_ok = audit_pmi_completeness(
        reqs,
        stated_fcfs={"R1": valid_r1, "R2": valid_r2},
        decided_none={"R3": "Non-functional pad; covered by ISO 2768-m."},
        standard=STANDARD_ISO_GBT,
    )
    assert res_ok["passed"] is True
    assert res_ok["stated_count"] == 2
    assert res_ok["gap_count"] == 0
    assert res_ok["decided_none_count"] == 1
    assert res_ok["invalid_stated"] == []

    # Empty rationale on decided-none must fail
    res_empty_rationale = audit_pmi_completeness(
        reqs,
        stated_fcfs={"R1": valid_r1, "R2": valid_r2},
        decided_none={"R3": "   "},
        standard=STANDARD_ISO_GBT,
    )
    assert res_empty_rationale["passed"] is False

    # Stated FCF mismatching characteristic or missing required datum must fail
    wrong_char = parse_fcf_string("|flatness|0.05|")
    wrong_datum = parse_fcf_string("|⌖|Ø0.2Ⓜ|A|")
    res_mismatch = audit_pmi_completeness(
        reqs,
        stated_fcfs={"R1": wrong_datum, "R2": wrong_char},
        decided_none={"R3": "Non-functional pad."},
        standard=STANDARD_ISO_GBT,
    )
    assert res_mismatch["passed"] is False
    assert len(res_mismatch["invalid_stated"]) >= 1

    res_wrong_char = audit_pmi_completeness(
        [PmiRequirement("R1", "Bolt Circle Holes", "position", required_datums=("A",))],
        stated_fcfs={"R1": wrong_char},
        decided_none={},
        standard=STANDARD_ISO_GBT,
    )
    assert res_wrong_char["passed"] is False
    assert len(res_wrong_char["invalid_stated"]) >= 1


# ---------------------------------------------------------------------------
# 8. Live ezdxf synthetic DXF with native TOLERANCE entities
# ---------------------------------------------------------------------------


def test_audit_dxf_gdt_catches_invalid_tolerance_entity(tmp_path: Path):
    dxf_path = _make_dxf_with_tolerances(
        tmp_path / "mixed_gdt.dxf",
        [
            r"{\Fgdt;j}%%v{\Fgdt;n}0.05{\Fgdt;m}%%vA%%vB",  # valid position
            r"|flatness|0.05|A|",  # invalid: flatness with datum
        ],
    )

    report = audit_dxf_gdt(dxf_path, standard=STANDARD_ISO_GBT)
    assert report["passed"] is False
    assert report["fcf_count"] == 2
    assert report["valid_fcf_count"] == 1
    assert report["invalid_fcf_count"] >= 1
    assert len(report["fcfs"]) == 2
    assert len(report["issues"]) >= 1


# ---------------------------------------------------------------------------
# 9. Live audit of checked-in repo DXF (kerosene_cooler.dxf)
# ---------------------------------------------------------------------------


def test_audit_live_kerosene_cooler_dxf_flags_pmi_gaps():
    assert PORTFOLIO_DXF.exists(), f"Missing fixture DXF: {PORTFOLIO_DXF}"

    bem_requirements = [
        PmiRequirement(
            "TS-FLAT",
            "Tubesheet Gasket Face",
            "flatness",
            required_datums=(),
        ),
        PmiRequirement(
            "FLG-PERP",
            "Shell Flange Face",
            "perpendicularity",
            required_datums=("A",),
        ),
        PmiRequirement(
            "NOZ-POS",
            "Nozzle Bolt Circle",
            "position",
            required_datums=("A", "B"),
        ),
    ]

    report = audit_dxf_gdt(
        PORTFOLIO_DXF,
        standard=STANDARD_ISO_GBT,
        requirements=bem_requirements,
    )
    assert report["pmi_audit"] is not None
    assert report["pmi_audit"]["gap_count"] >= 1
    assert report["passed"] is False


# ---------------------------------------------------------------------------
# 10. CLI main() and subprocess exit codes + JSON output
# ---------------------------------------------------------------------------


def test_cli_main_and_subprocess_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    valid_dxf = _make_dxf_with_tolerances(
        tmp_path / "valid.dxf",
        [r"{\Fgdt;j}%%v{\Fgdt;n}0.05{\Fgdt;m}%%vA%%vB"],
    )
    invalid_dxf = _make_dxf_with_tolerances(
        tmp_path / "invalid.dxf",
        [r"|flatness|Ø0.05|A|"],
    )

    rc_valid = main(["--dxf", str(valid_dxf), "--json"])
    out_valid = json.loads(capsys.readouterr().out)
    assert rc_valid == 0
    assert out_valid["passed"] is True

    rc_invalid = main(["--dxf", str(invalid_dxf), "--json"])
    out_invalid = json.loads(capsys.readouterr().out)
    assert rc_invalid == 2
    assert out_invalid["passed"] is False

    proc = subprocess.run(
        [sys.executable, "-m", "validators.common.gdt_rules", "--dxf", str(invalid_dxf), "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    sub_payload = json.loads(proc.stdout)
    assert sub_payload["passed"] is False


# ---------------------------------------------------------------------------
# 11. Red-team QA permanent regressions (P0 + P1)
# ---------------------------------------------------------------------------


def test_redteam_p0_profile_modifier_and_straightness_non_fos_diameter_and_datum_labels():
    prof_surf = FeatureControlFrame(
        characteristic="profile_surface",
        tolerance=0.1,
        modifier="M",
        datums=(DatumRef("A"),),
        feature_is_fos=True,
    )
    res_prof_surf = validate_fcf(prof_surf)
    assert res_prof_surf["valid"] is False
    assert _has_error(res_prof_surf["issues"], "ILLEGAL_MATERIAL_MODIFIER")

    prof_line = FeatureControlFrame(
        characteristic="profile_line",
        tolerance=0.1,
        modifier="L",
        datums=(DatumRef("A"),),
        feature_is_fos=True,
    )
    res_prof_line = validate_fcf(prof_line)
    assert res_prof_line["valid"] is False
    assert _has_error(res_prof_line["issues"], "ILLEGAL_MATERIAL_MODIFIER")

    straight_non_fos_dia = FeatureControlFrame(
        characteristic="straightness",
        tolerance=0.05,
        diameter_zone=True,
        datums=(),
        feature_is_fos=False,
    )
    res_straight = validate_fcf(straight_non_fos_dia)
    assert res_straight["valid"] is False
    assert _has_error(res_straight["issues"], "ILLEGAL_DIAMETER_ZONE")

    for bad_label in ("123", ""):
        fcf_bad = FeatureControlFrame(
            characteristic="perpendicularity",
            tolerance=0.05,
            datums=(DatumRef(bad_label),),
            feature_is_fos=False,
        )
        res_bad = validate_fcf(fcf_bad)
        assert res_bad["valid"] is False
        assert "INVALID_DATUM_LABEL" in _issue_codes(res_bad["issues"])

    # Compound duplicate A-A
    fcf_dup_aa = FeatureControlFrame(
        characteristic="position",
        tolerance=0.2,
        diameter_zone=True,
        datums=(DatumRef("A-A"),),
        feature_is_fos=True,
    )
    res_dup_aa = validate_fcf(fcf_dup_aa)
    assert res_dup_aa["valid"] is False
    assert "DUPLICATE_DATUM" in _issue_codes(res_dup_aa["issues"])

    # Overlap A and A-B
    fcf_overlap = FeatureControlFrame(
        characteristic="position",
        tolerance=0.2,
        diameter_zone=True,
        datums=(DatumRef("A"), DatumRef("A-B")),
        feature_is_fos=True,
    )
    res_overlap = validate_fcf(fcf_overlap)
    assert res_overlap["valid"] is False
    assert "DUPLICATE_DATUM" in _issue_codes(res_overlap["issues"])

    # Boolean tolerance rejected
    fcf_bool_tol = FeatureControlFrame("flatness", True)  # type: ignore[arg-type]
    res_bool = validate_fcf(fcf_bool_tol)
    assert res_bool["valid"] is False
    assert "INVALID_TOLERANCE" in _issue_codes(res_bool["issues"])


def test_redteam_p1_multiline_tolerance_caret_j_and_dxf_pmi_matching(tmp_path: Path):
    # Valid stacked ^J TOLERANCE entity
    valid_path = tmp_path / "stacked_valid.dxf"
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.new_entity(
        "TOLERANCE",
        dxfattribs={
            "insert": (0.0, 0.0, 0.0),
            "content": r"{\Fgdt;j}%%v{\Fgdt;n}0.05{\Fgdt;m}%%vA%%vB^J{\Fgdt;b}%%v0.02%%vA",
        },
    )
    doc.saveas(valid_path)

    reqs = (
        PmiRequirement("POS-1", "Hole Pattern", "position", required_datums=("A", "B")),
        PmiRequirement("PERP-1", "Boss Face", "perpendicularity", required_datums=("A",)),
    )
    report_valid = audit_dxf_gdt(valid_path, standard=STANDARD_ISO_GBT, requirements=reqs)
    assert report_valid["fcf_count"] == 2
    assert report_valid["valid_fcf_count"] == 2
    assert report_valid["passed"] is True
    assert report_valid["pmi_audit"] is not None
    assert report_valid["pmi_audit"]["gap_count"] == 0
    assert report_valid["pmi_audit"]["stated_count"] == 2

    # Stacked ^J TOLERANCE entity where 2nd line is invalid (flatness with datum)
    invalid_path = tmp_path / "stacked_invalid.dxf"
    doc_bad = ezdxf.new("R2010")
    doc_bad.header["$INSUNITS"] = 4
    msp_bad = doc_bad.modelspace()
    msp_bad.new_entity(
        "TOLERANCE",
        dxfattribs={
            "insert": (0.0, 0.0, 0.0),
            "content": r"{\Fgdt;j}%%v{\Fgdt;n}0.05{\Fgdt;m}%%vA%%vB^J{\Fgdt;c}%%v0.02%%vA",
        },
    )
    doc_bad.saveas(invalid_path)

    report_bad = audit_dxf_gdt(invalid_path, standard=STANDARD_ISO_GBT)
    assert report_bad["passed"] is False
    assert report_bad["invalid_fcf_count"] == 1


def test_redteam_p1_parser_strictness_and_vc_min_size_guard():
    fcf = parse_fcf_string("⌖ 0.2 (M) A B")
    assert fcf.characteristic == "position"
    assert fcf.tolerance == pytest.approx(0.2)
    assert fcf.modifier == "M"
    assert [d.label for d in fcf.datums] == ["A", "B"]

    with pytest.raises(ValueError):
        parse_fcf_string("|⌖|Ø0.2(X)|A|B|")

    with pytest.raises(ValueError):
        parse_fcf_string("|position|0.2abc|A|")

    with pytest.raises(ValueError):
        compute_virtual_condition(
            feature_kind="internal",
            nominal_size=1.0,
            upper_dev=0.5,
            lower_dev=-1.0,
            geo_tol=0.1,
            material_modifier="MMC",
        )
