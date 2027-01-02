"""Cross the STEP boundary with disjoint staged packages and pinned design inputs."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from benchmarks.m1.check import frozen

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "benchmarks/m2a"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_frozen_pockets():
    frozen(BASE.parent / "m1")
    index = BASE / "SHA256SUMS"
    assert digest(index) == "a4b9621e7d133f102800159de8534c3ed50af72e16d0374d2c1cb6bb9c7b899b"
    for line in index.read_text().splitlines():
        expected, name = line.split("  ")
        assert digest(BASE / name) == expected
    for folder in ("contracts", "jobs"):
        for old, new in (("blank", "seat"), ("fixture", "jig")):
            before = json.loads((BASE.parent / "m1" / folder / f"{old}.json").read_text())
            after = json.loads((BASE / folder / f"{new}.json").read_text())
            del after["pocket"]
            if new == "jig":
                assert after["frame"]["origin"] == before["frame"]["origin"]
                del before["frame"], after["frame"]
            assert before == after


def run(folder, *args):
    return subprocess.run([sys.executable, "-E", "-s", "-B", *args], cwd=folder,
                          check=True, stdout=subprocess.PIPE, text=True).stdout


@pytest.mark.parametrize("case", ["seat", "jig"])
def test_pocket_exchange(tmp_path, case):
    build, audit = tmp_path / "build", tmp_path / "audit"
    (build / "cx_integration").mkdir(parents=True)
    for name in ("__init__", "core", "cad_ir", "plate_ir", "pocket_ir"):
        rel = f"cx_integration/{name}.py"
        shutil.copyfile(ROOT / rel, build / rel)
    shutil.copyfile(BASE / "jobs" / f"{case}.json", build / "job.json")
    run(build, "-m", "cx_integration.pocket_ir", "job.json", "part.step")
    for pkg in ("step_acceptance", "validators/common"):
        shutil.copytree(ROOT / pkg, audit / pkg, ignore=shutil.ignore_patterns("__pycache__"))
    step = audit / "part.step"
    shutil.copyfile(build / "part.step", step)
    contract = BASE / "contracts" / f"{case}.json"
    report = json.loads(run(audit, "-m", "step_acceptance.pocket", str(contract), str(step)))
    assert report["status"] == "PASS", report
    assert report["artifact_sha256"] == digest(step)
    assert report["contract_sha256"] == digest(contract)
    assert report["holes_measured"] == (416 if case == "seat" else 6)
    expected = 35979422.04184339 if case == "seat" else 750436.1071817179
    assert abs(report["volume_mm3"] - expected) <= 0.5
