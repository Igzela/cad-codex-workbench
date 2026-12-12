"""Collect compact evidence from externally authored stop plate STEP files."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from step_acceptance.regression import compare_steps
from step_acceptance.verify import verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    contract = HERE / "stop.yaml"
    digest = (HERE / "contract.sha256").read_text().split()[0]
    if hashlib.sha256(contract.read_bytes()).hexdigest() != digest:
        raise ValueError("reviewed contract digest changed")
    args.output.mkdir(parents=True, exist_ok=False)
    checks = []
    reference = args.models / "build123d" / "nominal.step"
    for backend in ("build123d", "cadquery", "freecad"):
        for variant in ("nominal", "shift", "reverse"):
            path = args.models / backend / (variant + ".step")
            result = verify(contract, path)
            if result["contract"].get("sha256") != digest:
                raise ValueError("contract changed during replay")
            observed = {r["id"]: r["status"] for r in result["checks"] if r["status"] != "PASS"}
            expected = {
                "nominal": {},
                "shift": {"pitch": "FAIL"},
                "reverse": {"center": "FAIL", "locating": "FAIL", "pitch": "NOT_TESTED"},
            }[variant]
            ok = (len(result["checks"]) == 9 and observed == expected
                  and result["status"] == ("PASS" if variant == "nominal" else "FAIL"))
            rows = {r["id"]: r for r in result["checks"]}
            if variant == "reverse":
                ok = ok and rows["locating"].get("failed_dimensions") == ["opening_side"]
            elif variant == "shift":
                ok = ok and abs(rows["pitch"]["actual_mm"] - 36.15) < 1e-6
            evidence = {"acceptance": result}
            if backend != "build123d" or variant != "nominal":
                delta = compare_steps(reference, path, 0.001)
                evidence["comparison"] = delta
                ok = ok and delta["status"] == ("PASS" if variant == "nominal" else "FAIL")
            name = f"{backend}-{variant}"
            (args.output / (name + ".json")).write_text(json.dumps(evidence, indent=2, allow_nan=False))
            checks.append(ok)
            print(name, result["status"], observed, "as expected" if ok else "REVIEW")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
