"""Reproducible Linux acceptance, using the existing requirement/repair loop."""

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import subprocess
import sys
import time
import shutil
import uuid
from contextlib import redirect_stdout, redirect_stderr

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.run_requirement import run_requirement


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/acceptance")
    args = parser.parse_args()
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    old_reports = [
        folder / name
        for name in ("acceptance.json", "requirements.log", "pytest.log")
        if (folder / name).is_file()
    ]
    if old_reports:
        history = folder / "history" / uuid.uuid4().hex[:12]
        history.mkdir(parents=True)
        for path in old_reports:
            shutil.copy2(path, history / path.name)
    log = folder / "requirements.log"
    log.write_text("", encoding="utf-8")
    checks = []
    for req in sorted((ROOT / "requirements").rglob("*.yaml")):
        start = time.monotonic()
        with (
            log.open("a", encoding="utf-8") as handle,
            redirect_stdout(handle),
            redirect_stderr(handle),
        ):
            print(
                f"COMMAND: python scripts/run_requirement.py {req.relative_to(ROOT)}",
                flush=True,
            )
            try:
                errors = run_requirement(req, folder)
            except Exception as exc:
                errors = [str(exc)]
        checks.append(
            dict(
                requirement=str(req.relative_to(ROOT)),
                status="FAIL" if errors else "PASS",
                errors=errors,
                seconds=round(time.monotonic() - start, 3),
            )
        )
        print(checks[-1], flush=True)
    with (folder / "pytest.log").open("w") as handle:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=ROOT,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    tests = dict(
        command="python -m pytest -q",
        status="PASS" if result.returncode == 0 else "FAIL",
        log="pytest.log",
    )
    status = (
        "PASS"
        if result.returncode == 0 and all(c["status"] == "PASS" for c in checks)
        else "FAIL"
    )
    accepted_names = set()
    for check in checks:
        if check["status"] != "PASS":
            continue
        # Receipt filenames use the requirement's name, not necessarily its stem.
        import yaml

        name = yaml.safe_load(
            (ROOT / check["requirement"]).read_text(encoding="utf-8")
        )["name"]
        receipt = json.loads((folder / f"{name}.run.json").read_text(encoding="utf-8"))
        if receipt["status"] != "PASS":
            status = "FAIL"
            continue
        accepted_names.update(item["path"] for item in receipt["artifacts"])
        accepted_names.add(f"{name}.run.json")
        accepted_names.add(f"{name}.yaml")
    artifacts = [
        dict(
            path=p.name,
            bytes=p.stat().st_size,
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in (folder / name for name in sorted(accepted_names))
        if p.is_file()
    ]
    report = dict(
        status=status,
        utc=datetime.now(timezone.utc).isoformat(),
        python=sys.version,
        platform=platform.platform(),
        commit=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        versions={
            p: importlib.metadata.version(p)
            for p in (
                "build123d",
                "ezdxf",
                "pytest",
                "vtk",
                "pyyaml",
                "pypdf",
                "matplotlib",
            )
        },
        requirements=checks,
        pytest=tests,
        artifacts=artifacts,
        windows_solidworks=dict(
            status="SKIP",
            reason="Real Windows + SolidWorks 2024 unavailable; no COM mock used",
        ),
        scope="cross-platform generation, geometry and drawing-data checks; no engineering release",
    )
    (folder / "acceptance.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"{status}: {folder / 'acceptance.json'}; SolidWorks SKIP / 未实测")
    return int(status != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
