"""Module 05: agent_coordination — Snapshot Isolation, Ownership & Write-Skew Coupling Gate.

Inherits CX06 agent_handoff with clean-room extensions:
- Immutable versioned SpecSnapshot (canonical SHA-256 + monotonic revision + parent_hash)
- Disjoint OwnershipMap + read_only_shared parameter guard
- 7-gate Preflight Merge Validator rejecting stale base hash, duplicate/missing/unknown worker,
  out-of-scope writes, read-only mutations, overlapping writes, and Write-Skew coupled violations
- Atomic rollback on preflight or downstream geometry/STEP failure
- Separate append-only handoff_audit.jsonl preserving rejected proposals & diagnostics
- Built-in CASE 04 BEM four-pass coupling gate (pitch 32->32.3 + edge_web 10->14 => 94 < 98)
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from typing import Any, Callable, Literal, Mapping, Sequence

from .core import canonical_float, canonical_json, sha256_canonical


@dataclass(frozen=True)
class SpecSnapshot:
    snapshot_id: str
    revision: int
    parent_hash: str | None
    params: Mapping[str, Any]
    spec_hash: str
    created_at_utc: str
    author_plan_id: str | None = None

    @classmethod
    def create(
        cls,
        params: Mapping[str, Any],
        revision: int = 0,
        parent_hash: str | None = None,
        author_plan_id: str | None = None,
    ) -> "SpecSnapshot":
        frozen_params = copy.deepcopy(dict(params))
        payload = {"revision": revision, "parent_hash": parent_hash, "params": frozen_params}
        digest = sha256_canonical(payload)
        return cls(
            snapshot_id=f"snap-{revision:04d}-{digest[:8]}",
            revision=revision,
            parent_hash=parent_hash,
            params=frozen_params,
            spec_hash=digest,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
            author_plan_id=author_plan_id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "revision": self.revision,
            "parent_hash": self.parent_hash,
            "params": dict(self.params),
            "spec_hash": self.spec_hash,
            "created_at_utc": self.created_at_utc,
            "author_plan_id": self.author_plan_id,
        }


@dataclass(frozen=True)
class OwnershipMap:
    assignments: Mapping[str, frozenset[str]]
    read_only_shared: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        seen: dict[str, str] = {}
        for worker, keys in self.assignments.items():
            if not worker:
                raise ValueError("[INVALID_OWNERSHIP_MAP] Empty worker_id")
            overlap_ro = set(keys) & set(self.read_only_shared)
            if overlap_ro:
                raise ValueError(
                    f"[INVALID_OWNERSHIP_MAP] Worker {worker} overlaps read_only_shared: {sorted(overlap_ro)}"
                )
            for k in keys:
                if k in seen:
                    raise ValueError(
                        f"[INVALID_OWNERSHIP_MAP] Param {k} assigned to both {seen[k]} and {worker}"
                    )
                seen[k] = worker


@dataclass(frozen=True)
class CoordinationPlan:
    plan_id: str
    base_snapshot_hash: str
    base_revision: int
    ownership: OwnershipMap
    expected_workers: frozenset[str]
    allow_partial_batch: bool = False


@dataclass(frozen=True)
class WorkerPatchProposal:
    proposal_id: str
    plan_id: str
    worker_id: str
    base_snapshot_hash: str
    base_revision: int
    writes: Mapping[str, Any]
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "plan_id": self.plan_id,
            "worker_id": self.worker_id,
            "base_snapshot_hash": self.base_snapshot_hash,
            "base_revision": self.base_revision,
            "writes": dict(self.writes),
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class ValidationDiagnostic:
    code: str
    severity: Literal["ERROR", "WARN"]
    worker_id: str | None
    param_keys: tuple[str, ...]
    expected: str | None
    actual: str | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "worker_id": self.worker_id,
            "param_keys": list(self.param_keys),
            "expected": self.expected,
            "actual": self.actual,
            "message": self.message,
        }


@dataclass(frozen=True)
class MergeDecision:
    state: Literal["COMMITTED", "MERGE_REJECTED", "ROLLED_BACK"]
    head_snapshot: SpecSnapshot
    diagnostics: tuple[ValidationDiagnostic, ...]
    individual_checks: dict[str, Any] = field(default_factory=dict)
    merged_check: dict[str, Any] = field(default_factory=dict)


CouplingGateFn = Callable[[Mapping[str, Any]], tuple[bool, dict[str, Any]]]
DownstreamValidatorFn = Callable[[SpecSnapshot], tuple[bool, str]]


class CoordinationCoordinator:
    """Snapshot-isolated multi-agent coordinator with atomic rollback & separate audit log."""

    def __init__(
        self,
        initial_params: Mapping[str, Any],
        state_dir: Path | None = None,
    ) -> None:
        self.head = SpecSnapshot.create(initial_params, revision=0, parent_hash=None)
        self.history: list[SpecSnapshot] = [self.head]
        self.audit_log: list[dict[str, Any]] = []
        self.state_dir = state_dir
        if self.state_dir is not None:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self._persist_head(self.head)

    def _persist_head(self, snap: SpecSnapshot) -> None:
        if self.state_dir is None:
            return
        snap_path = self.state_dir / f"snap_{snap.revision:04d}_{snap.spec_hash[:8]}.json"
        tmp_path = self.state_dir / f".tmp_{snap.revision:04d}.json"
        tmp_path.write_text(canonical_json(snap.to_dict()) + "\n", encoding="utf-8")
        os.replace(tmp_path, snap_path)
        head_tmp = self.state_dir / ".head.tmp.json"
        head_tmp.write_text(canonical_json({"head_hash": snap.spec_hash, "revision": snap.revision}) + "\n", encoding="utf-8")
        os.replace(head_tmp, self.state_dir / "head.json")

    def _append_audit(self, event: dict[str, Any]) -> None:
        rec = {
            "seq": len(self.audit_log) + 1,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            **event,
        }
        self.audit_log.append(rec)
        if self.state_dir is not None:
            with (self.state_dir / "handoff_audit.jsonl").open("a", encoding="utf-8") as f:
                f.write(canonical_json(rec) + "\n")

    def create_plan(
        self,
        plan_id: str,
        ownership: OwnershipMap,
        expected_workers: Sequence[str] | None = None,
        allow_partial_batch: bool = False,
    ) -> CoordinationPlan:
        workers = frozenset(expected_workers) if expected_workers is not None else frozenset(ownership.assignments.keys())
        plan = CoordinationPlan(
            plan_id=plan_id,
            base_snapshot_hash=self.head.spec_hash,
            base_revision=self.head.revision,
            ownership=ownership,
            expected_workers=workers,
            allow_partial_batch=allow_partial_batch,
        )
        self._append_audit(
            {
                "event_type": "PLAN_CREATED",
                "plan_id": plan_id,
                "base_snapshot_hash": self.head.spec_hash,
                "base_revision": self.head.revision,
                "expected_workers": sorted(workers),
            }
        )
        return plan

    def merge_proposals(
        self,
        plan: CoordinationPlan,
        proposals: Sequence[WorkerPatchProposal],
        coupling_gate: CouplingGateFn | None = None,
        downstream_validator: DownstreamValidatorFn | None = None,
    ) -> MergeDecision:
        diags: list[ValidationDiagnostic] = []

        # Gate 1: Base snapshot freshness (OCC)
        if plan.base_snapshot_hash != self.head.spec_hash:
            diags.append(
                ValidationDiagnostic(
                    code="STALE_BASE_HASH",
                    severity="ERROR",
                    worker_id=None,
                    param_keys=(),
                    expected=self.head.spec_hash,
                    actual=plan.base_snapshot_hash,
                    message="Plan base hash is stale relative to current head",
                )
            )
        for prop in proposals:
            if prop.base_snapshot_hash != self.head.spec_hash or prop.base_revision != self.head.revision:
                diags.append(
                    ValidationDiagnostic(
                        code="STALE_BASE_HASH",
                        severity="ERROR",
                        worker_id=prop.worker_id,
                        param_keys=tuple(sorted(prop.writes.keys())),
                        expected=self.head.spec_hash,
                        actual=prop.base_snapshot_hash,
                        message=f"Worker {prop.worker_id} submitted against stale snapshot",
                    )
                )

        # Gate 2: Worker completeness & uniqueness
        seen_workers: set[str] = set()
        for prop in proposals:
            if prop.worker_id not in plan.expected_workers:
                diags.append(
                    ValidationDiagnostic(
                        code="UNKNOWN_WORKER",
                        severity="ERROR",
                        worker_id=prop.worker_id,
                        param_keys=tuple(sorted(prop.writes.keys())),
                        expected=str(sorted(plan.expected_workers)),
                        actual=prop.worker_id,
                        message=f"Unregistered worker {prop.worker_id}",
                    )
                )
            if prop.worker_id in seen_workers:
                diags.append(
                    ValidationDiagnostic(
                        code="DUPLICATE_WORKER_PROPOSAL",
                        severity="ERROR",
                        worker_id=prop.worker_id,
                        param_keys=tuple(sorted(prop.writes.keys())),
                        expected="1 proposal per worker",
                        actual=">=2 proposals",
                        message=f"Duplicate proposal from {prop.worker_id}",
                    )
                )
            seen_workers.add(prop.worker_id)

        if not plan.allow_partial_batch:
            missing = sorted(plan.expected_workers - seen_workers)
            if missing:
                diags.append(
                    ValidationDiagnostic(
                        code="MISSING_WORKER_PROPOSAL",
                        severity="ERROR",
                        worker_id=None,
                        param_keys=(),
                        expected=str(sorted(plan.expected_workers)),
                        actual=str(sorted(seen_workers)),
                        message=f"Missing proposals from workers: {missing}",
                    )
                )

        # Gate 3 & 4 & 5: Ownership, read-only guard, overlapping write conflict, finite value check
        key_writers: dict[str, list[str]] = {}
        for prop in proposals:
            owned = plan.ownership.assignments.get(prop.worker_id, frozenset())
            for k, v in prop.writes.items():
                key_writers.setdefault(k, []).append(prop.worker_id)
                if k in plan.ownership.read_only_shared:
                    diags.append(
                        ValidationDiagnostic(
                            code="READ_ONLY_PARAM_WRITE",
                            severity="ERROR",
                            worker_id=prop.worker_id,
                            param_keys=(k,),
                            expected="read-only",
                            actual=str(v),
                            message=f"Worker {prop.worker_id} attempted to mutate read-only param {k}",
                        )
                    )
                elif k not in owned:
                    diags.append(
                        ValidationDiagnostic(
                            code="OUT_OF_SCOPE_WRITE",
                            severity="ERROR",
                            worker_id=prop.worker_id,
                            param_keys=(k,),
                            expected=str(sorted(owned)),
                            actual=k,
                            message=f"Worker {prop.worker_id} wrote unowned param {k}",
                        )
                    )
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if not math.isfinite(float(v)):
                        diags.append(
                            ValidationDiagnostic(
                                code="INVALID_PARAM_VALUE",
                                severity="ERROR",
                                worker_id=prop.worker_id,
                                param_keys=(k,),
                                expected="finite number",
                                actual=repr(v),
                                message=f"Non-finite value for {k}",
                            )
                        )
        for k, writers in sorted(key_writers.items()):
            if len(writers) > 1:
                diags.append(
                    ValidationDiagnostic(
                        code="OVERLAPPING_WRITE_CONFLICT",
                        severity="ERROR",
                        worker_id=None,
                        param_keys=(k,),
                        expected="single writer",
                        actual=str(writers),
                        message=f"Multiple workers wrote {k}: {writers}",
                    )
                )

        if any(d.severity == "ERROR" for d in diags):
            self._append_audit(
                {
                    "event_type": "PREFLIGHT_REJECT",
                    "plan_id": plan.plan_id,
                    "base_snapshot_hash": self.head.spec_hash,
                    "proposals": [p.to_dict() for p in proposals],
                    "diagnostics": [d.to_dict() for d in diags],
                    "head_hash_after": self.head.spec_hash,
                }
            )
            return MergeDecision("MERGE_REJECTED", self.head, tuple(diags))

        # Gate 6 & 7: Individual feasibility + Coupled geometric constraint gate (Write-Skew guard!)
        individual_checks: dict[str, Any] = {}
        merged_params = dict(self.head.params)
        for prop in proposals:
            merged_params.update(prop.writes)
            if coupling_gate is not None:
                single_params = dict(self.head.params)
                single_params.update(prop.writes)
                ok_i, info_i = coupling_gate(single_params)
                individual_checks[prop.worker_id] = {"feasible": ok_i, **info_i}

        merged_check: dict[str, Any] = {}
        if coupling_gate is not None:
            ok_m, info_m = coupling_gate(merged_params)
            merged_check = {"feasible": ok_m, **info_m}
            if not ok_m:
                all_keys = tuple(sorted({k for p in proposals for k in p.writes.keys()}))
                diags.append(
                    ValidationDiagnostic(
                        code="COUPLED_CONSTRAINT_VIOLATION",
                        severity="ERROR",
                        worker_id=None,
                        param_keys=all_keys,
                        expected=str(info_m.get("expected", "feasible")),
                        actual=str(info_m.get("actual", "infeasible")),
                        message=f"Coupled geometric constraint failed on merged candidate: {info_m}",
                    )
                )
                self._append_audit(
                    {
                        "event_type": "PREFLIGHT_REJECT",
                        "plan_id": plan.plan_id,
                        "base_snapshot_hash": self.head.spec_hash,
                        "proposals": [p.to_dict() for p in proposals],
                        "individual_checks": individual_checks,
                        "merged_check": merged_check,
                        "diagnostics": [d.to_dict() for d in diags],
                        "head_hash_after": self.head.spec_hash,
                    }
                )
                return MergeDecision("MERGE_REJECTED", self.head, tuple(diags), individual_checks, merged_check)

        # Stage candidate snapshot
        candidate = SpecSnapshot.create(
            merged_params,
            revision=self.head.revision + 1,
            parent_hash=self.head.spec_hash,
            author_plan_id=plan.plan_id,
        )

        # Downstream geometry / STEP validation -> atomic rollback on failure
        if downstream_validator is not None:
            ok_down, msg_down = downstream_validator(candidate)
            if not ok_down:
                diags.append(
                    ValidationDiagnostic(
                        code="DOWNSTREAM_VALIDATION_FAILED",
                        severity="ERROR",
                        worker_id=None,
                        param_keys=tuple(sorted({k for p in proposals for k in p.writes.keys()})),
                        expected="valid geometry/STEP",
                        actual=msg_down,
                        message=f"Downstream validation failed; rolled back atomically: {msg_down}",
                    )
                )
                self._append_audit(
                    {
                        "event_type": "ROLLBACK_COMPLETE",
                        "plan_id": plan.plan_id,
                        "base_snapshot_hash": self.head.spec_hash,
                        "candidate_snapshot_hash": candidate.spec_hash,
                        "proposals": [p.to_dict() for p in proposals],
                        "diagnostics": [d.to_dict() for d in diags],
                        "head_hash_after": self.head.spec_hash,
                    }
                )
                return MergeDecision("ROLLED_BACK", self.head, tuple(diags), individual_checks, merged_check)

        # Atomic commit
        self.head = candidate
        self.history.append(candidate)
        self._persist_head(candidate)
        self._append_audit(
            {
                "event_type": "COMMIT_COMPLETE",
                "plan_id": plan.plan_id,
                "base_snapshot_hash": candidate.parent_hash,
                "candidate_snapshot_hash": candidate.spec_hash,
                "proposals": [p.to_dict() for p in proposals],
                "individual_checks": individual_checks,
                "merged_check": merged_check,
                "head_hash_after": self.head.spec_hash,
            }
        )
        return MergeDecision("COMMITTED", self.head, tuple(diags), individual_checks, merged_check)


def bem_four_pass_coupling_gate(params: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    """Real CASE 04 coupling gate using experiments.bem_four_pass.layout exact lattice math."""
    from experiments.bem_four_pass.layout import check, cut_height

    p = dict(params)
    check(p)
    u = p["pitch"] / 2.0
    lane = (p["lane_width"] + p["sheet_hole"]) / 2.0 + p["lane_web"]
    radius = min(
        (p["tube_envelope"] - p["od"]) / 2.0,
        (p["sheet_od"] - p["sheet_hole"]) / 2.0 - p["edge_web"],
        (p["baffle_od"] - p["baffle_hole"]) / 2.0 - p["edge_web"],
    )
    bound = math.ceil(radius / u)
    candidates = 0
    for j in range(1, bound + 1):
        y = j * u * math.sqrt(3.0)
        if y < lane or abs(y - cut_height(p)) < p["baffle_hole"] / 2.0 + p["cut_web"]:
            continue
        for i in range(1 if j % 2 else 2, bound + 1, 2):
            q = i * i + 3 * j * j
            if i * u >= lane and math.sqrt(q) * u <= radius:
                candidates += 1
    needed = p["tubes"] // 4
    feasible = candidates >= needed
    return feasible, {
        "available_per_quadrant": candidates,
        "required_per_quadrant": needed,
        "expected": f">= {needed}",
        "actual": candidates,
    }


def run_parallel_workers(
    plan: CoordinationPlan,
    snapshot: SpecSnapshot,
    worker_fns: Mapping[str, Callable[[SpecSnapshot], Mapping[str, Any]]],
) -> list[WorkerPatchProposal]:
    """Execute multiple workers concurrently via ThreadPoolExecutor against immutable snapshot."""
    def _run_one(wid: str, fn: Callable[[SpecSnapshot], Mapping[str, Any]]) -> WorkerPatchProposal:
        writes = dict(fn(snapshot))
        return WorkerPatchProposal(
            proposal_id=f"{plan.plan_id}_{wid}",
            plan_id=plan.plan_id,
            worker_id=wid,
            base_snapshot_hash=snapshot.spec_hash,
            base_revision=snapshot.revision,
            writes=writes,
            rationale=f"parallel worker {wid}",
        )

    with ThreadPoolExecutor(max_workers=max(1, len(worker_fns))) as pool:
        futs = [pool.submit(_run_one, wid, worker_fns[wid]) for wid in sorted(worker_fns.keys())]
        return [f.result() for f in futs]
