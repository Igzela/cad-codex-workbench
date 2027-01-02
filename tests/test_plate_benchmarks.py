"""Frozen M1 integration. Build in a staged module tree, verify in a fresh process."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from benchmarks.m1.check import ROOT, check, frozen

REPO = ROOT.parents[1]


def invoke(folder, *args):
    return subprocess.run([sys.executable, "-E", "-s", "-B", *args], cwd=folder,
                          check=True, capture_output=True, text=True).stdout


@pytest.mark.parametrize("case", ["blank", "fixture"])
def test_plate_exchange(tmp_path, case):
    frozen(ROOT)
    build = tmp_path / "build"
    audit = tmp_path / "audit"
    (build / "cx_integration").mkdir(parents=True)
    for module in ("__init__", "core", "cad_ir", "plate_ir"):
        name = f"cx_integration/{module}.py"
        shutil.copyfile(REPO / name, build / name)
    shutil.copyfile(ROOT / "jobs" / f"{case}.json", build / "job.json")
    invoke(build, "-m", "cx_integration.plate_ir", "job.json", "part.step")

    for package in ("step_acceptance", "validators/common"):
        shutil.copytree(REPO / package, audit / package, ignore=shutil.ignore_patterns("__pycache__"))
    artifact = audit / "part.step"
    shutil.copyfile(build / "part.step", artifact)
    contract = ROOT / "contracts" / f"{case}.json"
    report = audit / "result.json"
    report.write_text(invoke(audit, "-m", "step_acceptance.plate", str(contract), str(artifact)))
    check(ROOT, case, artifact, report)

    stale = json.loads(report.read_text())
    del stale["max_position_error_mm"]
    incomplete = audit / "incomplete.json"
    incomplete.write_text(json.dumps(stale))
    with pytest.raises(ValueError, match="missing measurement"):
        check(ROOT, case, artifact, incomplete)
    artifact.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="stale"):
        check(ROOT, case, artifact, report)


def test_no_contract_downgrade(tmp_path):
    shutil.copytree(ROOT, tmp_path / "case")
    root = tmp_path / "case"
    path = root / "contracts/blank.json"
    data = json.loads(path.read_text())
    data["holes"].pop()
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="changed M1 input"):
        frozen(root)
    (root / "SHA256SUMS").write_text("")
    with pytest.raises(ValueError, match="manifest"):
        frozen(root)
