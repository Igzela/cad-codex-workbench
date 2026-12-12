import gzip
import hashlib
import json
from pathlib import Path

import pytest

from step_acceptance.verify import verify


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/step_backend"
REPLAYS = json.loads((FIXTURES / "manifest.json").read_text())


@pytest.mark.parametrize("case", REPLAYS, ids=[item["name"] for item in REPLAYS])
def test_frozen_foreign_step_with_current_verifier(tmp_path, case):
    step_bytes = gzip.decompress((FIXTURES / case["name"]).read_bytes())
    assert hashlib.sha256(step_bytes).hexdigest() == case["step_sha256"]
    artifact = tmp_path / "candidate.step"
    artifact.write_bytes(step_bytes)
    report = verify(ROOT / "examples/step_acceptance" / case["contract"], artifact)
    assert report["status"] == case["status"], report
    results = {row["id"]: row["status"] for row in report["checks"]}
    assert {check: results[check] for check in case["checks"]} == case["checks"]
