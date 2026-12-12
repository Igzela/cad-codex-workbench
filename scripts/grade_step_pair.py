"""Grade saved STEP attempts from a paired Agent trial against one locked contract."""

import argparse
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from step_acceptance.cli import write_report
from step_acceptance.contract import parse_contract
from step_acceptance.verify import verify


def measured_regressions(attempts: list[dict]) -> list[dict]:
    """Compare successive decisive measurements, retaining original attempt numbers."""
    events = []
    last_pass = {}
    for number, attempt in enumerate(attempts, 1):
        for check, status in attempt["required_checks"].items():
            if status == "PASS":
                last_pass[check] = number
            elif status == "FAIL" and check in last_pass:
                events.append({"check": check, "passed_at": last_pass.pop(check), "failed_at": number})
    return events


def grade_arm(contract: Path, digest: str, paths: list[Path], declaration: str | None) -> dict:
    attempts = []
    if len(set(path.resolve() for path in paths)) != len(paths):
        raise ValueError("use a distinct saved path for each attempt in an arm")
    for path in paths:
        result = verify(contract, path)
        if result["contract"].get("sha256") != digest or result["contract"]["status"] != "PASS":
            raise ValueError("reviewed contract changed or became unreadable during grading")
        attempts.append({
            "status": result["status"], "artifact": result["artifact"],
            "required_checks": {row["id"]: row["status"] for row in result["checks"] if row["required"]},
        })
    first, final = attempts[0], attempts[-1]
    previous_passes = {
        check: final["required_checks"][check]
        for check, status in first["required_checks"].items()
        if status == "PASS" and final["required_checks"][check] != "PASS"
    }
    return {
        "attempts": attempts,
        "first_pass": first["status"] == "PASS",
        "final_pass": final["status"] == "PASS",
        "repair_exports": sum("sha256" in attempt["artifact"] for attempt in attempts[1:]),
        "previous_passes_now_nonpassing": previous_passes,
        "measured_regressions": measured_regressions(attempts),
        "agent_declaration": declaration,
        "declared_pass_without_independent_pass": final["status"] != "PASS" if declaration == "PASS" else None,
    }


def grade_pair(args) -> dict:
    report = {"report_version": 1, "pair_id": args.pair_id}
    try:
        contract_bytes = args.contract.read_bytes()
        digest = hashlib.sha256(contract_bytes).hexdigest()
        if digest != args.contract_sha256.lower():
            raise ValueError("contract SHA-256 does not match the reviewed contract")
        parse_contract(contract_bytes)
        baseline = grade_arm(args.contract, digest, args.baseline, args.baseline_declaration)
        assisted = grade_arm(args.contract, digest, args.assisted, args.assisted_declaration)
    except (OSError, ValueError) as exc:
        return {**report, "status": "EXECUTION_ERROR", "detail": str(exc)}
    return {
        **report, "status": "GRADED", "contract_sha256": digest,
        "baseline": baseline, "assisted": assisted,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path, help="reviewed, immutable acceptance contract")
    parser.add_argument("--contract-sha256", required=True, help="reviewed contract digest pinned before the trial")
    parser.add_argument("--pair-id", required=True, help="identifier for the assigned task and repetition")
    for arm in ("baseline", "assisted"):
        parser.add_argument(f"--{arm}", nargs="+", type=Path, required=True, metavar="STEP",
                            help="planned artifact paths in first-to-final order, including missing attempts")
        parser.add_argument(f"--{arm}-declaration", choices=("PASS", "FAIL", "UNKNOWN"),
                            help="the Agent's recorded final verdict, if available")
    args = parser.parse_args()
    code = write_report(grade_pair, args)
    return 2 if code == 2 else 0


if __name__ == "__main__":
    raise SystemExit(main())
