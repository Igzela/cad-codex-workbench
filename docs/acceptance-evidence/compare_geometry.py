"""Read-only evidence check: baseline directory, current output directory."""
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from step_acceptance.verify import StepGeometry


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

    # Keep center distance primary. Extents and volume disambiguate concentric parts.
    try:
        remaining = [(*_key(solid), solid) for solid in new]
        worst = 0.0
        for ref in old:
            center, size, volume = _key(ref)
            distances = [((c - center).length, (extent - size).length) for c, extent, _, _ in remaining]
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
            remaining.pop(nearest)
            worst = max(worst, difference)
            if difference > 0.5:
                report["errors"].append(f"symmetric difference {difference} mm3")
    except Exception as exc:
        return {**report, "status": "EXECUTION_ERROR", "errors": [f"comparison: {exc}"]}
    return {**report, "status": "FAIL" if report["errors"] else "PASS",
            "max_symmetric_difference_mm3": worst}


def main():
    baseline, candidate = map(Path, sys.argv[1:])
    # Native parser diagnostics must not corrupt the JSON array on stdout.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as output:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        reports = [compare_file(base, candidate / base.name) for base in sorted(baseline.glob("*.step"))]
        print(json.dumps(reports, indent=2, allow_nan=False), file=output)
    return int(not reports or any(r["status"] != "PASS" for r in reports))


if __name__ == "__main__":
    raise SystemExit(main())
