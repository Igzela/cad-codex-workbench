"""Module 06b: agent_repair — Localized, Bounded, Non-Regressing Parametric Repair.

Inherits CX07 local_repair with clean-room extensions:
- Tier 1 single-parameter repair (CX07) + Tier 2 bounded coupled multi-parameter repair
- Nearest-to-original L1 selection with deterministic tie-break to SMALLER numeric value
- Monotonic non-regression (no previously passing invariant may regress)
- Mandatory post-repair geometry/STEP re-verification
- Hard guardrails: NEVER relax tolerances, NEVER accept SKIP/NOT_RUN as PASS, NEVER drop tube count,
  NEVER mutate frozen Mode B tubesheet parameters
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Any, Callable, Literal, Mapping, Sequence

from .design_intent import DesignIntentTree


@dataclass(frozen=True)
class ValidationOutcome:
    passed_invariants: frozenset[str]
    failed_invariants: frozenset[str]
    affected_params: tuple[str, ...]
    status: Literal["PASS", "FAIL", "SKIP", "NOT_RUN"] = "PASS"
    reason: str = ""

    def strictly_passed(self) -> bool:
        return self.status == "PASS" and len(self.failed_invariants) == 0


@dataclass(frozen=True)
class CandidateEvaluation:
    candidate_id: str
    params_patch: dict[str, float]
    arity: int
    l1_distance: float
    status: Literal["REJECTED", "SELECTED"]
    rejection_reason: str | None
    step_recheck_status: Literal["PASS", "FAIL", "NOT_RUN"] = "NOT_RUN"


@dataclass(frozen=True)
class RepairAuditRecord:
    original_params: dict[str, Any]
    intent_hash_before: str
    intent_hash_after: str
    mode: str
    localized_params: tuple[str, ...]
    candidates_evaluated: tuple[CandidateEvaluation, ...]
    selected_fix: dict[str, float] | None
    repaired_params: dict[str, Any]
    final_status: Literal[
        "NO_REPAIR_NEEDED",
        "REPAIRED",
        "REPAIRED_PARAMS_ONLY_UNVERIFIED",
        "GEOMETRY_RECHECK_REQUIRED",
        "BLOCKED_BY_FROZEN_INVARIANT",
        "UNSOLVABLE_WITHIN_BOUNDS",
        "VERIFICATION_FAILED",
    ]


def _hard_invariant_satisfied(inv: Any, val: Any, orig_val: Any) -> bool:
    """Evaluate HardInvariant operators strictly without relaxing tolerances."""
    op = inv.operator
    if op == "==":
        return bool(val == inv.expected)
    if op == "!=":
        return bool(val != inv.expected)
    if op == ">=":
        return float(val) >= float(inv.expected) - float(inv.tolerance)
    if op == "<=":
        return float(val) <= float(inv.expected) + float(inv.tolerance)
    if op == ">":
        return float(val) > float(inv.expected) - float(inv.tolerance)
    if op == "<":
        return float(val) < float(inv.expected) + float(inv.tolerance)
    if op == "frozen":
        return bool(val == orig_val)
    raise ValueError(f"Unsupported HardInvariant operator: {op!r}")


ValidatorFn = Callable[[Mapping[str, Any]], ValidationOutcome]
StepRecheckFn = Callable[[Mapping[str, Any]], tuple[Literal["PASS", "FAIL", "SKIP", "NOT_RUN"], str]]


def run_bounded_repair(
    intent: DesignIntentTree,
    original_params: Mapping[str, Any],
    validator_fn: ValidatorFn,
    step_recheck_fn: StepRecheckFn | None = None,
    max_arity: int = 2,
    max_candidates: int = 200,
    require_step_recheck: bool = True,
) -> RepairAuditRecord:
    """Run deterministic, localized, bounded repair preserving full audit trail."""
    h0 = intent.intent_hash()
    orig = dict(original_params)
    base = validator_fn(orig)

    if base.strictly_passed():
        if step_recheck_fn is None:
            return RepairAuditRecord(
                original_params=orig,
                intent_hash_before=h0,
                intent_hash_after=intent.intent_hash(),
                mode=intent.mode.value,
                localized_params=(),
                candidates_evaluated=(),
                selected_fix=None,
                repaired_params=orig,
                final_status="NO_REPAIR_NEEDED",
            )
        st, _ = step_recheck_fn(orig)
        if st == "PASS":
            return RepairAuditRecord(
                original_params=orig,
                intent_hash_before=h0,
                intent_hash_after=intent.intent_hash(),
                mode=intent.mode.value,
                localized_params=(),
                candidates_evaluated=(),
                selected_fix=None,
                repaired_params=orig,
                final_status="NO_REPAIR_NEEDED",
            )

    satisfied_0 = base.passed_invariants
    raw_affected = tuple(base.affected_params) if base.affected_params else tuple(intent.editable_bounds.keys())
    editable_set = intent.editable_params_for_mode()
    frozen_set = intent.frozen_params_for_mode()

    localized = tuple(p for p in raw_affected if p in editable_set)
    if not localized:
        blocked = any(p in frozen_set for p in raw_affected)
        return RepairAuditRecord(
            original_params=orig,
            intent_hash_before=h0,
            intent_hash_after=intent.intent_hash(),
            mode=intent.mode.value,
            localized_params=(),
            candidates_evaluated=(),
            selected_fix=None,
            repaired_params=orig,
            final_status="BLOCKED_BY_FROZEN_INVARIANT" if blocked else "UNSOLVABLE_WITHIN_BOUNDS",
        )

    # Build Tier 1 (single-param) and Tier 2 (coupled pairs) candidate patches
    tier_patches: list[list[dict[str, float]]] = []
    tier1: list[dict[str, float]] = []
    for p in localized:
        for val in intent.editable_bounds[p].candidates:
            tier1.append({p: float(val)})
    tier_patches.append(tier1)

    if max_arity >= 2 and len(localized) >= 2:
        tier2: list[dict[str, float]] = []
        groups: dict[str, list[str]] = {}
        for p in localized:
            g = intent.editable_bounds[p].coupled_group
            if g:
                groups.setdefault(g, []).append(p)
        for grp_params in groups.values():
            if len(grp_params) >= 2:
                p1, p2 = grp_params[0], grp_params[1]
                for v1, v2 in product(intent.editable_bounds[p1].candidates, intent.editable_bounds[p2].candidates):
                    tier2.append({p1: float(v1), p2: float(v2)})
        if tier2:
            tier_patches.append(tier2)

    evaluated: list[CandidateEvaluation] = []
    eval_count = 0

    for patches in tier_patches:
        # Sort by (arity, L1 distance from original, smaller numeric values on tie)
        def _sort_key(patch: dict[str, float]) -> tuple[Any, ...]:
            l1 = sum(abs(patch[k] - float(orig[k])) for k in patch)
            vals = tuple(patch[k] for k in sorted(patch.keys()))
            return (len(patch), round(l1, 9), vals)

        for patch in sorted(patches, key=_sort_key):
            if eval_count >= max_candidates:
                break
            eval_count += 1
            cid = f"cand_{eval_count:03d}"
            l1 = sum(abs(patch[k] - float(orig[k])) for k in patch)
            trial = dict(orig)
            trial.update(patch)

            # Enforce ALL HardInvariant operators on trial parameters
            hard_violation = None
            for inv in intent.invariants:
                if inv.field_name in trial:
                    if not _hard_invariant_satisfied(inv, trial[inv.field_name], orig.get(inv.field_name)):
                        hard_violation = f"HARD_INVARIANT_VIOLATED:{inv.invariant_id}"
                        break
            if hard_violation is not None:
                evaluated.append(CandidateEvaluation(cid, patch, len(patch), l1, "REJECTED", hard_violation))
                continue

            outcome = validator_fn(trial)
            if outcome.status != "PASS":
                evaluated.append(
                    CandidateEvaluation(
                        cid,
                        patch,
                        len(patch),
                        l1,
                        "REJECTED",
                        outcome.reason or f"VALIDATOR_{outcome.status}",
                    )
                )
                continue

            regressed = satisfied_0 - outcome.passed_invariants
            if regressed:
                evaluated.append(
                    CandidateEvaluation(
                        cid,
                        patch,
                        len(patch),
                        l1,
                        "REJECTED",
                        f"REGRESSION_ON:{sorted(regressed)}",
                    )
                )
                continue

            if outcome.failed_invariants:
                evaluated.append(
                    CandidateEvaluation(
                        cid,
                        patch,
                        len(patch),
                        l1,
                        "REJECTED",
                        f"FAILED_INVARIANTS:{sorted(outcome.failed_invariants)}",
                    )
                )
                continue

            # Mandatory post-repair STEP/geometry re-check (strict PASS only!)
            step_st: Literal["PASS", "FAIL", "NOT_RUN"] = "NOT_RUN"
            if step_recheck_fn is None:
                if require_step_recheck:
                    evaluated.append(
                        CandidateEvaluation(
                            cid,
                            patch,
                            len(patch),
                            l1,
                            "REJECTED",
                            "GEOMETRY_RECHECK_REQUIRED:step_recheck_fn is None",
                            step_recheck_status="NOT_RUN",
                        )
                    )
                    return RepairAuditRecord(
                        original_params=orig,
                        intent_hash_before=h0,
                        intent_hash_after=intent.intent_hash(),
                        mode=intent.mode.value,
                        localized_params=localized,
                        candidates_evaluated=tuple(evaluated),
                        selected_fix=None,
                        repaired_params=orig,
                        final_status="GEOMETRY_RECHECK_REQUIRED",
                    )
            else:
                try:
                    raw_st, msg = step_recheck_fn(trial)
                except Exception as exc:
                    evaluated.append(
                        CandidateEvaluation(
                            cid,
                            patch,
                            len(patch),
                            l1,
                            "REJECTED",
                            f"STEP_RECHECK_EXCEPTION:{type(exc).__name__}:{exc}",
                            step_recheck_status="FAIL",
                        )
                    )
                    return RepairAuditRecord(
                        original_params=orig,
                        intent_hash_before=h0,
                        intent_hash_after=intent.intent_hash(),
                        mode=intent.mode.value,
                        localized_params=localized,
                        candidates_evaluated=tuple(evaluated),
                        selected_fix=None,
                        repaired_params=orig,
                        final_status="VERIFICATION_FAILED",
                    )
                if raw_st != "PASS":
                    evaluated.append(
                        CandidateEvaluation(
                            cid,
                            patch,
                            len(patch),
                            l1,
                            "REJECTED",
                            f"STEP_RECHECK_{raw_st}:{msg}",
                            step_recheck_status="FAIL" if raw_st == "FAIL" else "NOT_RUN",
                        )
                    )
                    continue
                step_st = "PASS"

            # Verify intent hash was never tampered with
            h1 = intent.intent_hash()
            if h1 != h0:
                return RepairAuditRecord(
                    original_params=orig,
                    intent_hash_before=h0,
                    intent_hash_after=h1,
                    mode=intent.mode.value,
                    localized_params=localized,
                    candidates_evaluated=tuple(evaluated),
                    selected_fix=None,
                    repaired_params=orig,
                    final_status="VERIFICATION_FAILED",
                )

            final_st = "REPAIRED" if step_st == "PASS" else "REPAIRED_PARAMS_ONLY_UNVERIFIED"
            evaluated.append(CandidateEvaluation(cid, patch, len(patch), l1, "SELECTED", None, step_st))
            return RepairAuditRecord(
                original_params=orig,
                intent_hash_before=h0,
                intent_hash_after=h1,
                mode=intent.mode.value,
                localized_params=localized,
                candidates_evaluated=tuple(evaluated),
                selected_fix=patch,
                repaired_params=trial,
                final_status=final_st,
            )

    return RepairAuditRecord(
        original_params=orig,
        intent_hash_before=h0,
        intent_hash_after=intent.intent_hash(),
        mode=intent.mode.value,
        localized_params=localized,
        candidates_evaluated=tuple(evaluated),
        selected_fix=None,
        repaired_params=orig,
        final_status="UNSOLVABLE_WITHIN_BOUNDS",
    )
