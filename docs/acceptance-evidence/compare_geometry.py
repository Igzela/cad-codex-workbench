"""Read-only evidence check: baseline directory, current output directory."""
import argparse
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from step_acceptance.regression import unresolved_cylinders, unresolved_extrema
from step_acceptance.verify import StepGeometry, bounds_mm


MAX_DIFFERENCE_MM3 = 0.5


def _key(solid):
    bounds = solid.bounding_box()
    return (bounds.min + bounds.max) * 0.5, bounds.size, solid.volume


def compare_file(base, current):
    report = {"file": base.name, "solids": None, "max_symmetric_difference_mm3": None, "errors": []}
    models = []
    for role, path in (("baseline", base), ("candidate", current)):
        try:
            model = StepGeometry(path.read_bytes())
            integrity = model.validity
        except Exception as exc:
            return {**report, "status": "EXECUTION_ERROR", "errors": [f"{role}: {exc}"]}
        if role == "baseline":
            report["solids"] = len(model.solids)
        if integrity["status"] != "PASS":
            return {**report, "status": integrity["status"], "errors": [f"{role}: {integrity['reason']}"]}
        models.append(model.solids)
    old, new = models
    if len(old) != len(new):
        return {**report, "status": "FAIL", "errors": ["solid count"]}

    try:
        remaining = [(*_key(solid), solid) for solid in new]
        worst = 0.0
        for ref in old:
            center, size, volume = _key(ref)
            # A closer center cannot rescue an impossible volume match.
            # Keep all candidates for diagnostics if none can meet the limit.
            distances = [
                (abs(v - volume) > MAX_DIFFERENCE_MM3, (c - center).length, (extent - size).length)
                for c, extent, v, _ in remaining
            ]
            closest = min(distances)
            tied = [i for i, key in enumerate(distances) if key == closest]
            # Volume difference bounds the symmetric difference from below.
            # Only a measured intersection can resolve equal-envelope ties.
            difference = math.inf
            for i in sorted(tied, key=lambda i: abs(remaining[i][2] - volume)):
                _, _, other_volume, other = remaining[i]
                if abs(volume - other_volume) >= difference:
                    break
                overlap = ref.intersect(other)
                common = 0 if overlap is None else (
                    overlap.volume if hasattr(overlap, "volume") else math.fsum(s.volume for s in overlap)
                )
                delta = volume + other_volume - 2 * common
                if not math.isfinite(delta) or common < 0 or common > min(volume, other_volume) + 1e-7:
                    return {**report, "status": "UNKNOWN", "errors": ["inconsistent intersection volume"]}
                if delta < difference:
                    nearest, difference = i, max(0, delta)
            other = remaining.pop(nearest)[-1]
            if difference == 0:
                changes = unresolved_extrema(bounds_mm(ref.wrapped), bounds_mm(other.wrapped))
                changes = changes or unresolved_cylinders(ref, other)
                if changes:
                    return {**report, "status": "UNKNOWN", "bounds_changes": changes,
                            "errors": ["zero symmetric difference with changed extrema"]}
            worst = max(worst, difference)
            if difference > MAX_DIFFERENCE_MM3:
                report["errors"].append(f"symmetric difference {difference} mm3")
    except Exception as exc:
        return {**report, "status": "EXECUTION_ERROR", "errors": [f"comparison: {exc}"]}
    return {**report, "status": "FAIL" if report["errors"] else "PASS",
            "max_symmetric_difference_mm3": worst}


def inventory(directory):
    return {path.name for path in directory.iterdir()
            if path.suffix.lower() in {".step", ".stp"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--exact-inventory", action="store_true",
                        help="Reject extra top-level STEP/STP names in the candidate directory")
    args = parser.parse_args()
    baseline, candidate = args.baseline, args.candidate
    # Native parser diagnostics must not corrupt the JSON array on stdout.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as output:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        reports = []
        try:
            expected = inventory(baseline)
            reports = [compare_file(baseline / name, candidate / name) for name in sorted(expected)]
            if args.exact_inventory:
                if not expected:
                    reports.append({"file": None, "status": "NOT_TESTED", "solids": None,
                                    "max_symmetric_difference_mm3": None,
                                    "errors": ["baseline: no STEP entries"]})
                for name in sorted(inventory(candidate) - expected):
                    reports.append({"file": name, "status": "FAIL", "solids": None,
                                    "max_symmetric_difference_mm3": None,
                                    "errors": ["candidate: unexpected STEP entry"]})
        except OSError as exc:
            reports.append({"file": exc.filename, "status": "EXECUTION_ERROR", "solids": None,
                            "max_symmetric_difference_mm3": None, "errors": [str(exc)]})
        print(json.dumps(reports, indent=2, allow_nan=False), file=output)
    return int(not reports or any(r["status"] != "PASS" for r in reports))


if __name__ == "__main__":
    raise SystemExit(main())
