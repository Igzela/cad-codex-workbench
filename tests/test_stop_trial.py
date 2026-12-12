"""Cross-check the same acceptance contract against three independent authors."""
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "examples/step_acceptance/stop_trial"
FIXTURES = ROOT / "tests/fixtures/stop_trial"


def test_alignment_stop_replay(tmp_path):
    models = tmp_path / "models"
    reports = tmp_path / "reports"
    for line in (FIXTURES / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        step = gzip.decompress((FIXTURES / (name + ".gz")).read_bytes())
        assert hashlib.sha256(step).hexdigest() == digest, name
        target = models / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(step)

    subprocess.run([sys.executable, str(TRIAL / "replay.py"), str(models), str(reports)],
                   cwd=tmp_path, check=True)
    outputs = list(reports.glob("*.json"))
    assert len(outputs) == 9
    for report in outputs:
        rows = json.loads(report.read_text())["acceptance"]["checks"]
        assert {row["id"] for row in rows} == {
            "body", "validity", "endpoints", "stock", "material", "center",
            "pitch", "fastener", "locating",
        }
