"""Verify an externally generated STEP against a versioned acceptance contract."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from step_acceptance.cli import write_report
from step_acceptance.verify import verify


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path, help="acceptance contract YAML")
    parser.add_argument("artifact", type=Path, help="STEP file to re-import")
    args = parser.parse_args()

    return write_report(verify, args.contract, args.artifact)


if __name__ == "__main__":
    raise SystemExit(main())
