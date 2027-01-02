"""Check pinned M1 inputs and a locally trusted verifier report for staleness.

This checks provenance only. Always remeasure externally supplied STEP files.
"""
import argparse
import hashlib
import json
from pathlib import Path

PIN = "e6cccbe4cf27407c37b81eca077cad7677add811a3cd6911ca2eaba428f37fdf"
ROOT = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frozen(root):
    index = root / "SHA256SUMS"
    if digest(index) != PIN:
        raise ValueError("changed M1 manifest")
    for line in index.read_text().splitlines():
        expected, name = line.split("  ")
        if digest(root / name) != expected:
            raise ValueError(f"changed M1 input: {name}")


def check(root, case, artifact, report):
    frozen(root)
    result = json.loads(report.read_text())
    contract = root / "contracts" / f"{case}.json"
    if result["contract_sha256"] != digest(contract) or result["artifact_sha256"] != digest(artifact):
        raise ValueError("stale contract or artifact")
    if result["status"] != "PASS" or result["integrity"]["status"] != "PASS":
        raise ValueError("failed verification")
    if result["holes_measured"] != len(json.loads(contract.read_text())["holes"]):
        raise ValueError("incomplete hole inventory")
    for key in ("volume_mm3", "expected_volume_mm3", "thickness_mm",
                "max_position_error_mm", "max_diameter_error_mm"):
        if key not in result:
            raise ValueError(f"missing measurement: {key}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["blank", "fixture"])
    parser.add_argument("artifact", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    check(ROOT, args.case, args.artifact, args.report)
    print("CURRENT")
