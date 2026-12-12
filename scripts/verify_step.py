"""Verify an externally generated STEP against a versioned acceptance contract."""

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from step_acceptance.verify import verify


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path, help="acceptance contract YAML")
    parser.add_argument("artifact", type=Path, help="STEP file to re-import")
    args = parser.parse_args()

    # The native STEP reader can write diagnostics directly to stdout.
    stdout = sys.stdout.fileno()
    sys.stdout.flush()
    with os.fdopen(os.dup(stdout), "w", encoding="utf-8") as output:
        # Keep native stdout redirected through process exit so buffered C++
        # diagnostics cannot end up after the JSON document.
        os.dup2(sys.stderr.fileno(), stdout)
        report = verify(args.contract, args.artifact)
        print(json.dumps(report, separators=(",", ":"), allow_nan=False), file=output)
    return {"PASS": 0, "EXECUTION_ERROR": 2}.get(report["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
