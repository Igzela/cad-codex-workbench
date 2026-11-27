"""Write machine-readable CLI reports while routing native diagnostics."""

import json
import os
import sys


def write_report(evaluate, *args) -> int:
    stdout = sys.stdout.fileno()
    sys.stdout.flush()
    with os.fdopen(os.dup(stdout), "w", encoding="utf-8") as output:
        # Keep native stdout redirected through process exit, including buffers.
        os.dup2(sys.stderr.fileno(), stdout)
        report = evaluate(*args)
        print(json.dumps(report, separators=(",", ":"), allow_nan=False), file=output)
    return {"PASS": 0, "EXECUTION_ERROR": 2}.get(report["status"], 1)
