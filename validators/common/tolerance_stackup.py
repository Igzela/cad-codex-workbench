"""Clean-room 1D/sensitivity tolerance stackup (WC / RSS / Bender / Welford MC) & YAML spec perturbation harness.

Pure Python standard library (zero OCCT / NumPy / third-party dependency).
Provides two composable zero-OCCT CI engineering verification gates:

1. `analyze_stackup(...)` — Sensitivity-weighted tolerance stackup:
   - Worst-Case (`wc_min`, `wc_max`, `wc_half_band`)
   - Root-Sum-Square (`rss_half_band`) & Bender Modified RSS (`bender_k * rss_half_band`, default `1.5`)
   - Deterministic seeded Monte Carlo (`normal` truncated/untruncated, `uniform`, `triangular`)
     using mean-centered Welford variance updates to eliminate catastrophic cancellation on
     large nominal dimensions (e.g., `4500.0 ± 0.05 mm`).
   - Explicitly separated contribution metrics: `wc_linear_share` (`|S_i| t_i / sum`),
     `rss_variance_share` (`(S_i t_i)^2 / sum`), and `mc_variance_share` (never conflating
     linear tolerance-band share with variance contribution).
   - Process capability (`Cp`, `Cpk`), quantiles (`P0.135`, `P2.5`, `P50`, `P97.5`, `P99.865`),
     `LSL`/`USL` defect PPM, and `1e-6 mm` zero-clearance interference warning.

2. `perturb_spec_sensitivity(...)` — Parametric YAML/dict perturbation sensitivity harness:
   - Perturbs dot-separated numeric spec parameters by `±5%` and `±10%` (configurable)
     against any pure-Python spec validator and classifies each parameter as
     `robust | coupling | brittle | baseline_invalid`.
   - Emits a fail-closed `ConfidenceBudget` (`checked`, `not_checked`, `assumptions`) and
     `gate_method_version` (`0` pass, `1` fail, `2` warnings-only).
"""

from __future__ import annotations

import argparse
import copy
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import random
from typing import Any, Callable, Literal, Sequence

GATE_METHOD_VERSION = "tolerance_stackup/v1.0"
DEFAULT_ZERO_CLEARANCE_EPS_MM = 1e-6
DEFAULT_BENDER_K = 1.5
MAX_REJECTION_TRIES = 64

Distribution = Literal["normal", "uniform", "triangular"]
Severity = Literal["error", "warning", "advisory"]
SensitivityClass = Literal["robust", "coupling", "brittle", "baseline_invalid"]


@dataclass(frozen=True)
class ToleranceContributor:
    """Single dimension contributor in a 1D or sensitivity-weighted stackup chain.

    Bounds are `[nominal - minus_tol, nominal + plus_tol]`. Asymmetric bilateral or
    unilateral tolerances (e.g. `+0.05 / -0.00` or `+0.03 / +0.01` via negative `minus_tol`)
    are supported as long as `nominal + plus_tol >= nominal - minus_tol`.
    """

    name: str
    nominal: float
    plus_tol: float
    minus_tol: float
    sensitivity: float = 1.0
    distribution: Distribution = "normal"
    n_sigma: float = 3.0
    provenance: str = "specified"

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("Contributor name must be non-empty.")
        if not all(math.isfinite(v) for v in (self.nominal, self.plus_tol, self.minus_tol, self.sensitivity, self.n_sigma)):
            raise ValueError(f"Non-finite numeric value in contributor {self.name!r}.")
        if self.n_sigma <= 0.0:
            raise ValueError(f"n_sigma must be positive for {self.name!r}, got {self.n_sigma}.")
        if self.distribution not in ("normal", "uniform", "triangular"):
            raise ValueError(f"Unsupported distribution {self.distribution!r} for {self.name!r}.")
        if self.min_value > self.max_value:
            raise ValueError(
                f"Invalid tolerance bounds for {self.name!r}: min={self.min_value} > max={self.max_value}."
            )

    @property
    def max_value(self) -> float:
        return self.nominal + self.plus_tol

    @property
    def min_value(self) -> float:
        return self.nominal - self.minus_tol

    @property
    def mean_value(self) -> float:
        return 0.5 * (self.min_value + self.max_value)

    @property
    def half_band(self) -> float:
        return 0.5 * (self.max_value - self.min_value)


@dataclass(frozen=True)
class StackupFinding:
    rule: str
    severity: Severity
    message: str


@dataclass(frozen=True)
class ConfidenceBudget:
    checked: list[str] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ContributorBreakdown:
    name: str
    sensitivity: float
    mean_value: float
    half_band: float
    wc_linear_share: float
    rss_variance_share: float
    mc_variance_share: float
    distribution: Distribution
    provenance: str


@dataclass
class StackupReport:
    gate_method_version: str
    passed: bool
    exit_code: int
    nominal_mean: float
    wc_min: float
    wc_max: float
    wc_half_band: float
    rss_min: float
    rss_max: float
    rss_half_band: float
    bender_k: float
    bender_min: float
    bender_max: float
    bender_half_band: float
    mc_trials: int
    mc_seed: int
    mc_mean: float
    mc_std: float
    mc_min: float
    mc_max: float
    mc_quantiles: dict[str, float]
    truncation_clamp_count: int
    lsl: float | None
    usl: float | None
    cp: float | None
    cpk: float | None
    yield_rate: float | None
    defect_ppm: float | None
    contributors: list[ContributorBreakdown]
    findings: list[StackupFinding] = field(default_factory=list)
    metric_errors: list[str] = field(default_factory=list)
    confidence_budget: ConfidenceBudget = field(default_factory=ConfidenceBudget)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _sample_centered_delta(
    rng: random.Random,
    c: ToleranceContributor,
    *,
    truncate_normal: bool,
) -> tuple[float, bool]:
    """Draw a zero-centered deviation in `[-half_band, +half_band]` (if bounded).

    Returns `(delta, was_clamped)`.
    """
    half = c.half_band
    if half == 0.0:
        return 0.0, False
    if c.distribution == "uniform":
        return rng.uniform(-half, half), False
    if c.distribution == "triangular":
        return rng.triangular(-half, half, 0.0), False

    # Normal distribution centered at 0 with sigma = half / n_sigma
    sigma = half / c.n_sigma
    if not truncate_normal:
        return rng.gauss(0.0, sigma), False

    for _ in range(MAX_REJECTION_TRIES):
        x = rng.gauss(0.0, sigma)
        if -half <= x <= half:
            return x, False
    # Explicit diagnostic fallback if n_sigma is unusually tiny
    x = rng.gauss(0.0, sigma)
    clamped = max(-half, min(half, x))
    return clamped, True


def analyze_stackup(
    contributors: Sequence[ToleranceContributor],
    *,
    lsl: float | None = None,
    usl: float | None = None,
    bender_k: float = DEFAULT_BENDER_K,
    mc_trials: int = 10_000,
    seed: int = 42,
    truncate_normal: bool = True,
    zero_clearance_eps: float = DEFAULT_ZERO_CLEARANCE_EPS_MM,
    require_positive_clearance: bool = False,
) -> StackupReport:
    """Run Worst-Case, RSS, Bender Modified RSS, and Welford-variance Monte Carlo stackup."""
    findings: list[StackupFinding] = []
    metric_errors: list[str] = []

    if not contributors:
        raise ValueError("At least one ToleranceContributor is required.")
    for name, value in (("lsl", lsl), ("usl", usl), ("bender_k", bender_k), ("zero_clearance_eps", zero_clearance_eps)):
        if value is not None and not math.isfinite(value):
            raise ValueError(f"{name} must be finite")
    if zero_clearance_eps < 0:
        raise ValueError("zero_clearance_eps must be nonnegative")
    if lsl is not None and usl is not None and lsl >= usl:
        raise ValueError(f"LSL ({lsl}) must be strictly less than USL ({usl}).")
    if bender_k < 1.0:
        raise ValueError(f"bender_k must be >= 1.0, got {bender_k}.")
    if mc_trials < 100 or mc_trials > 500_000:
        raise ValueError(f"mc_trials must be between 100 and 500,000, got {mc_trials}.")

    checked = [
        "worst_case_envelope",
        "rss_and_bender_envelope",
        "welford_mean_centered_monte_carlo",
        "linear_vs_variance_contribution_split",
        "zero_clearance_threshold",
    ]
    if lsl is not None or usl is not None:
        checked.append("spec_limits_yield_and_cpk")

    budget = ConfidenceBudget(
        checked=checked,
        not_checked=[
            "3d_vector_loop_geometric_coupling",
            "thermal_expansion_shift",
            "correlated_manufacturing_covariances",
        ],
        assumptions=[
            "Contributors are statistically independent random variables centered on their tolerance midpoints.",
            f"Bender modified RSS uses inflation factor k={bender_k}.",
            f"Monte Carlo uses {mc_trials} deterministic trials (seed={seed}, truncate_normal={truncate_normal}).",
        ],
    )

    nominal_mean = sum(c.sensitivity * c.mean_value for c in contributors)
    wc_half = sum(abs(c.sensitivity) * c.half_band for c in contributors)
    wc_min = nominal_mean - wc_half
    wc_max = nominal_mean + wc_half

    rss_var_terms = [(c.sensitivity * c.half_band) ** 2 for c in contributors]
    rss_var_sum = sum(rss_var_terms)
    rss_half = math.sqrt(rss_var_sum)
    rss_min = nominal_mean - rss_half
    rss_max = nominal_mean + rss_half

    bender_half = bender_k * rss_half
    bender_min = nominal_mean - bender_half
    bender_max = nominal_mean + bender_half

    # Mean-centered Welford Monte Carlo (eliminates large-nominal floating cancellation)
    rng = random.Random(seed)
    k_contrib = len(contributors)
    c_mean = [0.0] * k_contrib
    c_m2 = [0.0] * k_contrib
    tot_mean = 0.0
    tot_m2 = 0.0
    deltas: list[float] = [0.0] * mc_trials
    clamp_count = 0
    in_spec = 0

    for t in range(1, mc_trials + 1):
        row_delta = 0.0
        for idx, c in enumerate(contributors):
            d_raw, clamped = _sample_centered_delta(rng, c, truncate_normal=truncate_normal)
            if clamped:
                clamp_count += 1
            d_scaled = c.sensitivity * d_raw
            row_delta += d_scaled
            # Welford update per contributor
            diff_c = d_scaled - c_mean[idx]
            c_mean[idx] += diff_c / t
            c_m2[idx] += diff_c * (d_scaled - c_mean[idx])

        deltas[t - 1] = row_delta
        diff_tot = row_delta - tot_mean
        tot_mean += diff_tot / t
        tot_m2 += diff_tot * (row_delta - tot_mean)

        val = nominal_mean + row_delta
        ok_lsl = True if lsl is None else (val >= lsl)
        ok_usl = True if usl is None else (val <= usl)
        if ok_lsl and ok_usl:
            in_spec += 1

    mc_mean = nominal_mean + tot_mean
    mc_var = tot_m2 / max(1, mc_trials - 1)
    mc_std = math.sqrt(max(0.0, mc_var))

    deltas.sort()
    mc_min = nominal_mean + deltas[0]
    mc_max = nominal_mean + deltas[-1]
    quantiles = {
        "P0.135": nominal_mean + _quantile(deltas, 0.00135),
        "P2.5": nominal_mean + _quantile(deltas, 0.025),
        "P50.0": nominal_mean + _quantile(deltas, 0.50),
        "P97.5": nominal_mean + _quantile(deltas, 0.975),
        "P99.865": nominal_mean + _quantile(deltas, 0.99865),
    }

    mc_contrib_vars = [m2 / max(1, mc_trials - 1) for m2 in c_m2]
    mc_contrib_var_sum = sum(mc_contrib_vars)

    breakdowns: list[ContributorBreakdown] = []
    for idx, c in enumerate(contributors):
        lin_share = (abs(c.sensitivity) * c.half_band / wc_half) if wc_half > 0.0 else 0.0
        rss_share = (rss_var_terms[idx] / rss_var_sum) if rss_var_sum > 0.0 else 0.0
        mc_share = (mc_contrib_vars[idx] / mc_contrib_var_sum) if mc_contrib_var_sum > 0.0 else 0.0
        breakdowns.append(
            ContributorBreakdown(
                name=c.name,
                sensitivity=c.sensitivity,
                mean_value=c.mean_value,
                half_band=c.half_band,
                wc_linear_share=lin_share,
                rss_variance_share=rss_share,
                mc_variance_share=mc_share,
                distribution=c.distribution,
                provenance=c.provenance,
            )
        )

    cp: float | None = None
    cpk: float | None = None
    yield_rate: float | None = None
    defect_ppm: float | None = None

    if lsl is not None or usl is not None:
        yield_rate = in_spec / mc_trials
        defect_ppm = (1.0 - yield_rate) * 1_000_000.0
        if mc_std > 0.0:
            if lsl is not None and usl is not None:
                cp = (usl - lsl) / (6.0 * mc_std)
                cpk = min((usl - mc_mean) / (3.0 * mc_std), (mc_mean - lsl) / (3.0 * mc_std))
            elif lsl is not None:
                cpk = (mc_mean - lsl) / (3.0 * mc_std)
            elif usl is not None:
                cpk = (usl - mc_mean) / (3.0 * mc_std)

        if lsl is not None and wc_min < lsl - zero_clearance_eps:
            findings.append(
                StackupFinding(
                    rule="wc-below-lsl",
                    severity="error" if (cpk is not None and cpk < 1.0) else "warning",
                    message=f"Worst-case min ({wc_min:.6f}) falls below LSL ({lsl:.6f}).",
                )
            )
        if usl is not None and wc_max > usl + zero_clearance_eps:
            findings.append(
                StackupFinding(
                    rule="wc-above-usl",
                    severity="error" if (cpk is not None and cpk < 1.0) else "warning",
                    message=f"Worst-case max ({wc_max:.6f}) exceeds USL ({usl:.6f}).",
                )
            )
        if cpk is not None and cpk < 1.0:
            findings.append(
                StackupFinding(
                    rule="low-cpk",
                    severity="error",
                    message=f"Process capability Cpk={cpk:.3f} < 1.0 (defect_ppm={defect_ppm:.1f}).",
                )
            )
        elif cpk is not None and cpk < 1.33:
            findings.append(
                StackupFinding(
                    rule="marginal-cpk",
                    severity="warning",
                    message=f"Process capability Cpk={cpk:.3f} < 1.33 (marginal statistical margin).",
                )
            )

    if require_positive_clearance:
        if wc_min < -zero_clearance_eps:
            findings.append(
                StackupFinding(
                    rule="worst-case-interference",
                    severity="error",
                    message=f"Worst-case minimum clearance is negative ({wc_min:.6f} mm < 0).",
                )
            )
        elif abs(wc_min) <= zero_clearance_eps:
            findings.append(
                StackupFinding(
                    rule="zero-clearance-risk",
                    severity="warning",
                    message=f"Worst-case minimum clearance is within ±{zero_clearance_eps} mm of zero ({wc_min:.6f} mm).",
                )
            )

    if clamp_count > 0:
        findings.append(
            StackupFinding(
                rule="truncation-fallback-clamped",
                severity="warning",
                message=f"Truncated normal rejection sampling fell back to clamping {clamp_count} time(s); check small n_sigma.",
            )
        )
    if not truncate_normal and (mc_min < wc_min - 1e-9 or mc_max > wc_max + 1e-9):
        findings.append(
            StackupFinding(
                rule="untruncated-exceeds-wc",
                severity="advisory",
                message="Untruncated normal tails exceeded worst-case envelope as expected.",
            )
        )

    err_count = sum(1 for f in findings if f.severity == "error")
    warn_count = sum(1 for f in findings if f.severity == "warning")
    passed = err_count == 0 and len(metric_errors) == 0 and len(budget.checked) >= 1
    exit_code = 1 if not passed else (2 if warn_count > 0 else 0)

    return StackupReport(
        gate_method_version=GATE_METHOD_VERSION,
        passed=passed,
        exit_code=exit_code,
        nominal_mean=nominal_mean,
        wc_min=wc_min,
        wc_max=wc_max,
        wc_half_band=wc_half,
        rss_min=rss_min,
        rss_max=rss_max,
        rss_half_band=rss_half,
        bender_k=bender_k,
        bender_min=bender_min,
        bender_max=bender_max,
        bender_half_band=bender_half,
        mc_trials=mc_trials,
        mc_seed=seed,
        mc_mean=mc_mean,
        mc_std=mc_std,
        mc_min=mc_min,
        mc_max=mc_max,
        mc_quantiles=quantiles,
        truncation_clamp_count=clamp_count,
        lsl=lsl,
        usl=usl,
        cp=cp,
        cpk=cpk,
        yield_rate=yield_rate,
        defect_ppm=defect_ppm,
        contributors=breakdowns,
        findings=findings,
        metric_errors=metric_errors,
        confidence_budget=budget,
    )


# ---------------------------------------------------------------------------
# YAML / Spec Perturbation Sensitivity Harness
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PerturbationTrial:
    fraction: float
    perturbed_value: float
    passed: bool
    error_count: int
    sample_error: str | None = None


@dataclass(frozen=True)
class ParameterSensitivity:
    param_path: str
    base_value: float
    classification: SensitivityClass
    trials: list[PerturbationTrial]


@dataclass
class PerturbationReport:
    gate_method_version: str
    spec_label: str
    baseline_passed: bool
    baseline_error_count: int
    passed: bool
    exit_code: int
    counts: dict[str, int]
    parameters: list[ParameterSensitivity]
    metric_errors: list[str] = field(default_factory=list)
    confidence_budget: ConfidenceBudget = field(default_factory=ConfidenceBudget)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _get_nested(data: dict[str, Any], path: str) -> Any:
    cur: Any = data
    for key in path.split("."):
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        else:
            raise KeyError(f"Parameter path {path!r} not found at segment {key!r}.")
    return cur


def _set_nested(data: dict[str, Any], path: str, value: Any) -> None:
    keys = path.split(".")
    cur: Any = data
    for key in keys[:-1]:
        cur = cur[key]
    cur[keys[-1]] = value


def _eval_validator(validator_fn: Callable[[dict[str, Any]], Any], spec: dict[str, Any]) -> tuple[bool, int, str | None]:
    """Normalize validator outputs (report object, list[str] errors, or bool)."""
    res = validator_fn(spec)
    if isinstance(res, bool):
        return res, (0 if res else 1), (None if res else "Validator returned False")
    if isinstance(res, list):
        errs = [str(x) for x in res]
        return len(errs) == 0, len(errs), (errs[0] if errs else None)
    if hasattr(res, "passed"):
        passed = bool(res.passed)
        errs_attr = getattr(res, "errors", None)
        if isinstance(errs_attr, list):
            return passed, len(errs_attr), (str(errs_attr[0]) if errs_attr else None)
        findings_attr = getattr(res, "findings", None)
        if isinstance(findings_attr, list):
            err_findings = [f for f in findings_attr if getattr(f, "severity", None) == "error"]
            sample = getattr(err_findings[0], "message", str(err_findings[0])) if err_findings else None
            return passed, len(err_findings), sample
        return passed, (0 if passed else 1), None
    raise TypeError(f"Unsupported validator return type: {type(res).__name__}")


def perturb_spec_sensitivity(
    base_spec: dict[str, Any],
    validator_fn: Callable[[dict[str, Any]], Any],
    param_paths: Sequence[str],
    *,
    spec_label: str = "<memory>",
    small_fraction: float = 0.05,
    large_fraction: float = 0.10,
    preserve_int: bool = True,
) -> PerturbationReport:
    """Perturb numeric spec parameters by ±small_fraction and ±large_fraction and classify sensitivity.

    Classification:
    - `baseline_invalid`: base spec itself fails validation.
    - `brittle`: fails at `±small_fraction` (default ±5%).
    - `coupling`: passes `±small_fraction` but fails at `±large_fraction` (default ±10%).
    - `robust`: passes all perturbations (`±5%` and `±10%`).
    """
    if not param_paths:
        raise ValueError("param_paths must be non-empty.")
    if not (0.0 < small_fraction < large_fraction < 1.0):
        raise ValueError("Require 0 < small_fraction < large_fraction < 1.")

    fractions = (-large_fraction, -small_fraction, small_fraction, large_fraction)
    metric_errors: list[str] = []
    parameters: list[ParameterSensitivity] = []

    budget = ConfidenceBudget(
        checked=[
            "baseline_spec_validation",
            f"small_perturbation_pm_{int(round(small_fraction * 100))}pct",
            f"large_perturbation_pm_{int(round(large_fraction * 100))}pct",
            "robust_coupling_brittle_classification",
        ],
        not_checked=[
            "multi_parameter_joint_interactions",
            "occt_brep_rebuild_under_perturbation",
        ],
        assumptions=[
            "One-at-a-time (OAT) perturbations around nominal spec values.",
            "Integer-typed parameters are rounded to nearest integer when preserve_int=True.",
        ],
    )

    try:
        base_passed, base_err_count, _ = _eval_validator(validator_fn, copy.deepcopy(base_spec))
    except Exception as exc:
        base_passed, base_err_count = False, 1
        metric_errors.append(f"baseline: {type(exc).__name__}: {exc}")

    counts = {"robust": 0, "coupling": 0, "brittle": 0, "baseline_invalid": 0}

    for ppath in param_paths:
        try:
            raw_val = _get_nested(base_spec, ppath)
            if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
                raise TypeError(f"Parameter {ppath!r} is not numeric: {raw_val!r}")
            is_int = isinstance(raw_val, int) and preserve_int
            base_num = float(raw_val)
        except Exception as exc:
            metric_errors.append(f"{ppath}: {type(exc).__name__}: {exc}")
            continue

        trials: list[PerturbationTrial] = []
        small_ok = True
        large_ok = True
        for frac in fractions:
            cand = copy.deepcopy(base_spec)
            new_val: float | int = base_num * (1.0 + frac)
            if is_int:
                new_val = max(1, int(round(new_val))) if base_num >= 1 else int(round(new_val))
            _set_nested(cand, ppath, new_val)
            try:
                ok, ecnt, sample = _eval_validator(validator_fn, cand)
            except Exception as exc:
                ok, ecnt, sample = False, 1, f"{type(exc).__name__}: {exc}"
            trials.append(
                PerturbationTrial(
                    fraction=frac,
                    perturbed_value=float(new_val),
                    passed=ok,
                    error_count=ecnt,
                    sample_error=sample,
                )
            )
            if abs(frac) <= small_fraction + 1e-12 and not ok:
                small_ok = False
            if abs(frac) > small_fraction + 1e-12 and not ok:
                large_ok = False

        if not base_passed:
            cls: SensitivityClass = "baseline_invalid"
        elif not small_ok:
            cls = "brittle"
        elif not large_ok:
            cls = "coupling"
        else:
            cls = "robust"

        counts[cls] += 1
        parameters.append(
            ParameterSensitivity(
                param_path=ppath,
                base_value=base_num,
                classification=cls,
                trials=trials,
            )
        )

    passed = base_passed and len(metric_errors) == 0 and len(parameters) > 0
    has_brittle = counts["brittle"] > 0
    exit_code = 1 if not passed else (2 if has_brittle else 0)

    return PerturbationReport(
        gate_method_version=GATE_METHOD_VERSION,
        spec_label=spec_label,
        baseline_passed=base_passed,
        baseline_error_count=base_err_count,
        passed=passed,
        exit_code=exit_code,
        counts=counts,
        parameters=parameters,
        metric_errors=metric_errors,
        confidence_budget=budget,
    )


def _build_cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tolerance_stackup",
        description="Zero-OCCT tolerance stackup (WC/RSS/Bender/MC) & YAML perturbation harness.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_stack = sub.add_parser("stackup", help="Run tolerance stackup from a JSON definition.")
    p_stack.add_argument("json_file", type=Path)
    p_stack.add_argument("--json", action="store_true", dest="as_json")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_cli().parse_args(argv)
    if args.command == "stackup":
        payload = json.loads(args.json_file.read_text(encoding="utf-8"))
        contribs = [ToleranceContributor(**c) for c in payload["contributors"]]
        report = analyze_stackup(
            contribs,
            lsl=payload.get("lsl"),
            usl=payload.get("usl"),
            bender_k=payload.get("bender_k", DEFAULT_BENDER_K),
            mc_trials=payload.get("mc_trials", 10_000),
            seed=payload.get("seed", 42),
            truncate_normal=payload.get("truncate_normal", True),
            require_positive_clearance=payload.get("require_positive_clearance", False),
        )
        if args.as_json:
            print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        else:
            status = "PASS" if report.passed else "FAIL"
            print(
                f"[{status}] mean={report.nominal_mean:.4f} | WC=[{report.wc_min:.4f}, {report.wc_max:.4f}] | "
                f"RSS=±{report.rss_half_band:.4f} | Bender({report.bender_k}x)=±{report.bender_half_band:.4f} | "
                f"MC_std={report.mc_std:.5f} | Cpk={report.cpk}"
            )
        return report.exit_code
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
