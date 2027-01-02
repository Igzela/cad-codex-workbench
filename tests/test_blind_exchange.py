"""Cross the STEP boundary with disjoint staged packages and pinned design inputs."""
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from benchmarks.m1.check import frozen

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "benchmarks/m2b"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_frozen_blind():
    frozen(BASE.parent / "m1")
    index = BASE / "SHA256SUMS"
    assert digest(index) == "fb4fcd055550089e0d366bdb76c4209c4d8267a913ac8a887d1851ebcbe94cab"
    for line in index.read_text().splitlines():
        expected, name = line.split("  ")
        assert digest(BASE / name) == expected
    for folder in ("contracts", "jobs"):
        for name in ("seat.json", "jig.json"):
            before = json.loads((BASE.parent / "m2a" / folder / name).read_text())
            after = json.loads((BASE / folder / name).read_text())
            del after["blind"]
            assert before == after

    reference = json.loads((BASE / "reference.json").read_text())
    bank = json.loads((BASE / "contracts/seat.json").read_text())["blind"]
    assert len(reference["floors_xyz_d_normal"]) == len(bank["holes"]) == 6
    for x, y, diameter in bank["holes"]:
        nominal = (x, y, 75 - bank["depth"], diameter, 0, 0, 1)
        assert sum(math.dist(nominal, p) < 1e-6 for p in reference["floors_xyz_d_normal"]) == 1


def run(folder, *args):
    return subprocess.run([sys.executable, "-E", "-s", "-B", *args], cwd=folder,
                          check=True, stdout=subprocess.PIPE, text=True).stdout


@pytest.mark.parametrize("case", ["seat", "jig"])
def test_blind_exchange(tmp_path, case):
    build, audit = tmp_path / "build", tmp_path / "audit"
    (build / "cx_integration").mkdir(parents=True)
    for name in ("__init__", "core", "cad_ir", "plate_ir", "pocket_ir", "blind_ir"):
        rel = f"cx_integration/{name}.py"
        shutil.copyfile(ROOT / rel, build / rel)
    shutil.copyfile(BASE / "jobs" / f"{case}.json", build / "job.json")
    run(build, "-m", "cx_integration.blind_ir", "job.json", "part.step")
    for pkg in ("step_acceptance", "validators/common"):
        shutil.copytree(ROOT / pkg, audit / pkg, ignore=shutil.ignore_patterns("__pycache__"))
    step = audit / "part.step"
    shutil.copyfile(build / "part.step", step)
    contract = BASE / "contracts" / f"{case}.json"
    report = json.loads(run(audit, "-m", "step_acceptance.blind", str(contract), str(step)))
    assert report["status"] == "PASS", report
    assert report["artifact_sha256"] == digest(step)
    assert report["contract_sha256"] == digest(contract)
    assert report["holes_measured"] == (416 if case == "seat" else 6)
    assert report["blind_count"] == (6 if case == "seat" else 3)
    expected = (json.loads((BASE / "reference.json").read_text())["volume_mm3"]
                if case == "seat" else 750436.1071817179 - 350 * math.pi)
    assert abs(report["volume_mm3"] - expected) <= 0.5
