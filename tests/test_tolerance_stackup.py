"""Unit & real-spec integration tests for `validators.common.tolerance_stackup`."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
import yaml

from validators.common.assembly_sanity import audit_assembly_spec
from validators.common.engineering_sanity import audit_spec_sanity
from validators.common.spec_loader import load_spec
from validators.common.tolerance_stackup import (
    GATE_METHOD_VERSION,
    ToleranceContributor,
    analyze_stackup,
    main,
    perturb_spec_sensitivity,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
COOLER_SPEC = REPO_ROOT / "specs" / "assemblies" / "kerosene_cooler.yaml"
FLANGE_SPEC = REPO_ROOT / "specs" / "assemblies" / "dn50_pn16_flange_closure.yaml"
SHAFT_SPEC = REPO_ROOT / "specs" / "assemblies" / "shaft_in_pillow_blocks.yaml"


def test_wc_rss_bender_and_linear_vs_variance_share_separation() -> None:
    """Verify WC linear share (3:1 = 75%/25%) is NOT conflated with RSS variance share (9:1 = 90%/10%)."""
    contribs = [
        ToleranceContributor("hole_diam", nominal=25.5, plus_tol=0.30, minus_tol=0.30, sensitivity=1.0),
        ToleranceContributor("tube_od", nominal=25.0, plus_tol=0.10, minus_tol=0.10, sensitivity=-1.0),
    ]
    rep = analyze_stackup(contribs, lsl=0.05, usl=1.00, mc_trials=20_000, seed=7, require_positive_clearance=True)
    assert rep.passed is True
    assert rep.exit_code == 0
    assert rep.gate_method_version == GATE_METHOD_VERSION
    assert rep.nominal_mean == pytest.approx(0.50)
    assert rep.wc_half_band == pytest.approx(0.40)
    assert rep.wc_min == pytest.approx(0.10)
    assert rep.wc_max == pytest.approx(0.90)
    assert rep.rss_half_band == pytest.approx(math.hypot(0.30, 0.10))
    assert rep.bender_half_band == pytest.approx(1.5 * math.hypot(0.30, 0.10))

    b0, b1 = rep.contributors
    assert b0.wc_linear_share == pytest.approx(0.75)
    assert b1.wc_linear_share == pytest.approx(0.25)
    assert b0.rss_variance_share == pytest.approx(0.90)
    assert b1.rss_variance_share == pytest.approx(0.10)
    assert b0.mc_variance_share == pytest.approx(0.90, abs=0.02)
    assert b1.mc_variance_share == pytest.approx(0.10, abs=0.02)
    assert rep.cp is not None and rep.cp > 1.33
    assert rep.cpk is not None and rep.cpk > 1.33
    assert rep.yield_rate == pytest.approx(1.0)


def test_welford_mean_centered_mc_precision_on_large_nominals() -> None:
    """Large nominals (4500 mm ± 0.05 mm) must not suffer catastrophic variance cancellation."""
    contribs = [
        ToleranceContributor("tube_len", nominal=4500.0, plus_tol=0.05, minus_tol=0.05, sensitivity=1.0),
        ToleranceContributor("shell_len", nominal=4499.5, plus_tol=0.05, minus_tol=0.05, sensitivity=-1.0),
    ]
    rep = analyze_stackup(contribs, mc_trials=30_000, seed=123, truncate_normal=False)
    expected_std = math.sqrt(2.0) * (0.05 / 3.0)
    assert rep.mc_mean == pytest.approx(0.50, abs=1e-3)
    assert rep.mc_std == pytest.approx(expected_std, rel=0.03)
    assert rep.mc_quantiles["P0.135"] < rep.mc_quantiles["P2.5"] < rep.mc_quantiles["P50.0"]
    assert rep.mc_quantiles["P50.0"] < rep.mc_quantiles["P97.5"] < rep.mc_quantiles["P99.865"]


def test_asymmetric_uniform_triangular_and_interference_detection() -> None:
    contribs = [
        ToleranceContributor("slot", nominal=10.0, plus_tol=0.08, minus_tol=0.02, sensitivity=1.0, distribution="uniform"),
        ToleranceContributor("tab", nominal=10.0, plus_tol=0.10, minus_tol=0.00, sensitivity=-1.0, distribution="triangular"),
    ]
    rep = analyze_stackup(contribs, lsl=0.0, mc_trials=10_000, seed=99, require_positive_clearance=True)
    assert rep.nominal_mean == pytest.approx(-0.02)
    assert rep.wc_min == pytest.approx(-0.12)
    assert rep.passed is False
    assert rep.exit_code == 1
    rules = {f.rule for f in rep.findings}
    assert "worst-case-interference" in rules
    assert "low-cpk" in rules


def test_zero_clearance_warning_and_small_nsigma_clamp_diagnostic() -> None:
    zero_gap = [
        ToleranceContributor("a", nominal=10.0, plus_tol=0.05, minus_tol=0.05, sensitivity=1.0),
        ToleranceContributor("b", nominal=9.90, plus_tol=0.05, minus_tol=0.05, sensitivity=-1.0),
    ]
    rep_zero = analyze_stackup(zero_gap, mc_trials=2_000, seed=5, require_positive_clearance=True)
    assert rep_zero.wc_min == pytest.approx(0.0)
    assert rep_zero.passed is True
    assert rep_zero.exit_code == 2
    assert any(f.rule == "zero-clearance-risk" for f in rep_zero.findings)

    tiny_sigma = [
        ToleranceContributor("tiny", nominal=1.0, plus_tol=0.1, minus_tol=0.1, n_sigma=0.02),
    ]
    rep_clamp = analyze_stackup(tiny_sigma, mc_trials=500, seed=1, truncate_normal=True)
    assert rep_clamp.truncation_clamp_count > 0
    assert any(f.rule == "truncation-fallback-clamped" for f in rep_clamp.findings)


def test_perturbation_classifies_robust_coupling_and_brittle() -> None:
    base = {"x": 100.0, "y": 100.0, "z": 100.0}

    def validator(spec: dict[str, float]) -> list[str]:
        errs: list[str] = []
        if not (80.0 <= spec["x"] <= 120.0):
            errs.append("x out of bounds")
        if not (92.0 <= spec["y"] <= 108.0):
            errs.append("y coupled bound")
        if not (98.0 <= spec["z"] <= 102.0):
            errs.append("z brittle bound")
        return errs

    rep = perturb_spec_sensitivity(base, validator, ["x", "y", "z"], spec_label="synthetic")
    assert rep.baseline_passed is True
    assert rep.passed is True
    assert rep.exit_code == 2
    by_name = {p.param_path: p.classification for p in rep.parameters}
    assert by_name == {"x": "robust", "y": "coupling", "z": "brittle"}
    assert rep.counts == {"robust": 1, "coupling": 1, "brittle": 1, "baseline_invalid": 0}


@pytest.mark.skipif(not COOLER_SPEC.exists(), reason="kerosene_cooler.yaml missing")
def test_real_kerosene_cooler_spec_perturbation(tmp_path: Path) -> None:
    spec = load_spec(COOLER_SPEC)
    params = [
        "kerosene_cooler.mechanical.shell_id",
        "kerosene_cooler.mechanical.tube_pitch",
        "kerosene_cooler.mechanical.baffle_count",
        "kerosene_cooler.mechanical.flange_bolt_circle",
    ]
    cand_file = tmp_path / "cand_cooler.yaml"

    def _validate(s: dict) -> list[str]:
        cand_file.write_text(yaml.safe_dump(s, sort_keys=False), encoding="utf-8")
        res = audit_spec_sanity(cand_file)
        return list(res.get("errors", []))

    rep = perturb_spec_sensitivity(spec, _validate, params, spec_label=str(COOLER_SPEC))
    assert rep.metric_errors == []
    assert len(rep.parameters) == len(params)
    assert sum(rep.counts.values()) == len(params)
    assert "baseline_spec_validation" in rep.confidence_budget.checked


@pytest.mark.skipif(not FLANGE_SPEC.exists(), reason="dn50_pn16_flange_closure.yaml missing")
def test_real_flange_assembly_spec_valid_baseline() -> None:
    spec = load_spec(FLANGE_SPEC)
    base_res = audit_assembly_spec(spec)
    assert base_res.passed is True


def test_cli_stackup_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = {
        "contributors": [
            {"name": "bore", "nominal": 25.5, "plus_tol": 0.10, "minus_tol": 0.10, "sensitivity": 1.0},
            {"name": "tube", "nominal": 25.0, "plus_tol": 0.10, "minus_tol": 0.10, "sensitivity": -1.0},
        ],
        "lsl": 0.1,
        "usl": 0.9,
        "mc_trials": 2000,
        "seed": 42,
        "require_positive_clearance": True,
    }
    p = tmp_path / "stack.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    rc = main(["stackup", str(p), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["passed"] is True
    assert out["nominal_mean"] == pytest.approx(0.5)


@pytest.mark.parametrize("option", ["lsl", "usl", "bender_k", "zero_clearance_eps"])
def test_nonfinite_limits_rejected(option):
    with pytest.raises(ValueError, match="finite"):
        analyze_stackup([ToleranceContributor("hole", 25, 0.1, 0.1)], **{option: math.nan})
