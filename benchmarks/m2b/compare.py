"""Independent, fixed-world comparison of the two single-solid STEP files."""
import json
import math
from pathlib import Path
import sys

from step_acceptance.blind import verify
from step_acceptance.verify import StepGeometry


def compare(contract, reference, candidate):
    reports = [verify(contract, file) for file in (reference, candidate)]
    if any(r["status"] != "PASS" for r in reports):
        raise ValueError(reports)
    a, b = [StepGeometry(file.read_bytes()).solids[0] for file in (reference, candidate)]
    common = a.intersect(b)
    overlap = math.fsum(s.volume for s in common.solids()) if hasattr(common, "solids") else math.fsum(
        s.volume for s in common)
    delta = math.fsum([a.volume, b.volume, -2 * overlap])
    if not (0 < overlap <= min(a.volume, b.volume) + 1e-7 and -2e-7 <= delta <= 0.5):
        raise ValueError(f"Invalid common or excessive symmetric difference: {overlap}, {delta}")
    return {"status": "PASS", "symmetric_difference_mm3": max(delta, 0),
            "intersection_mm3": overlap, "reference": reports[0], "candidate": reports[1]}


if __name__ == "__main__":
    print(json.dumps(compare(*map(Path, sys.argv[1:])), indent=2, allow_nan=False))
