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
    log = folder / "requirements.log"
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
    artifacts = [
        dict(
            path=p.name,
            bytes=p.stat().st_size,
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in sorted(folder.iterdir())
        if p.is_file() and p.suffix in (".step", ".dxf", ".pdf", ".yaml")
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
    )
    (folder / "acceptance.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"{status}: {folder / 'acceptance.json'}; SolidWorks SKIP / 未实测")
    return int(status != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
