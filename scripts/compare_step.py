"""Grade STEP material changes in the world frame after a repair."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from step_acceptance.cli import write_report
from step_acceptance.regression import compare_steps


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="reviewed reference STEP")
    parser.add_argument("candidate", type=Path, help="STEP to compare against the reference")
    parser.add_argument("--volume-tolerance-mm3", type=float, required=True, help="maximum graded volume change")
    parser.add_argument(
        "--allowed-box", nargs=6, type=float,
        metavar=("XMIN", "YMIN", "ZMIN", "XMAX", "YMAX", "ZMAX"),
        help="optional world-frame mm bounds in which material changes are permitted",
    )
    args = parser.parse_args()
    allowed_box = tuple(args.allowed_box) if args.allowed_box is not None else None
    return write_report(compare_steps, args.reference, args.candidate, args.volume_tolerance_mm3, allowed_box)


if __name__ == "__main__":
    raise SystemExit(main())
