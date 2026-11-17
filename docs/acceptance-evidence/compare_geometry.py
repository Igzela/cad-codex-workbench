"""Read-only evidence check: baseline directory, current output directory."""
import json
from pathlib import Path
import sys

from build123d import import_step

reports = []
for base in sorted(Path(sys.argv[1]).glob("*.step")):
    current = Path(sys.argv[2]) / base.name
    old = list(import_step(base).solids())
    new = list(import_step(current).solids())
    errors = []
    worst = 0.0
    if len(old) != len(new):
        errors.append("solid count")
    else:
        for ref in old:
            bounds = ref.bounding_box()
            center = (bounds.min + bounds.max) * 0.5
            other = min(new, key=lambda s: (((s.bounding_box().min + s.bounding_box().max) * 0.5) - center).length)
            new.remove(other)
            overlap = ref.intersect(other)
            common = 0 if overlap is None else (overlap.volume if hasattr(overlap, "volume") else sum(s.volume for s in overlap))
            difference = max(0, ref.volume + other.volume - 2 * common)
            worst = max(worst, difference)
            if difference > 0.5:
                errors.append(f"symmetric difference {difference} mm3")
    reports.append(dict(file=base.name, status="FAIL" if errors else "PASS", solids=len(old), max_symmetric_difference_mm3=worst, errors=errors))
print(json.dumps(reports, indent=2))
raise SystemExit(int(not reports or any(r["status"] != "PASS" for r in reports)))
