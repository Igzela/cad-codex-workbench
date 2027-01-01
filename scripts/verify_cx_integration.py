#!/usr/bin/env python3
"""Unified CLI verifier for CX-INTEGRATION-V1.

Runs all 10 integrated modules, CASE 01..05 public regressions,
Benchmarks A/B/C, and 5 E2E workflows on the live FreeCAD/OCCT kernel
and writes a machine-readable JSON evidence report.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cx_integration.benchmarks import run_full_verification


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify CX-INTEGRATION-V1 modules, CASE 01-05, Benchmarks A/B/C, and 5 E2E workflows.")
    parser.add_argument(
        "--output-json",
        type=Path,
        default=None,
        help="Optional path to write full JSON verification report.",
    )
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=None,
        help="Optional directory to write generated STEP/DXF/STL verification artifacts.",
    )
    args = parser.parse_args()

    report = run_full_verification(artifact_dir=args.artifact_dir)

    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        def _clean_neg_zero(obj):
            if isinstance(obj, float):
                return 0.0 if obj == 0.0 else obj
            if isinstance(obj, dict):
                return {k: _clean_neg_zero(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_clean_neg_zero(v) for v in obj]
            return obj
        args.output_json.write_text(json.dumps(_clean_neg_zero(report), indent=2, sort_keys=True), encoding="utf-8")

    print(f"CX-INTEGRATION-V1 Overall Status: {report['overall_status']}")
    print(f"Kernels: {json.dumps(report['kernels'])}")
    for k, v in report["cases"].items():
        print(f"  {k}: {v['status']}")
    print(f"  Benchmark A (Parts): {report['benchmark_a_parts']['status']} ({report['benchmark_a_parts']['part_count']} parts)")
    print(f"  Benchmark B (Assemblies): {report['benchmark_b_assemblies']['status']} ({report['benchmark_b_assemblies']['assembly_count']} assemblies)")
    print(f"  Benchmark C (BEM800): {report['benchmark_c_bem800']['status']} (tubes={report['benchmark_c_bem800']['bem800_total_tubes']}, legacy_preserved={report['benchmark_c_bem800']['legacy_220_two_pass_preserved']})")
    for k, v in report["e2e_workflows"].items():
        print(f"  {k}: {v['status']}")
    print(f"Report SHA-256: {report['report_sha256']}")

    return 0 if report["overall_status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
