import hashlib
import json
from pathlib import Path
import subprocess
import sys

from build123d import export_step

from examples.step_acceptance.build123d_models import clevis


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "examples/step_acceptance/clevis.yaml"


def _grade(tmp_path, baseline, assisted, *, digest=None, declaration="PASS"):
    reviewed = digest or hashlib.sha256(CONTRACT.read_bytes()).hexdigest()
    completed = subprocess.run([
        sys.executable, str(ROOT / "scripts/grade_step_pair.py"), str(CONTRACT),
        "--contract-sha256", reviewed, "--pair-id", "clevis-a",
        "--baseline", *map(str, baseline), "--baseline-declaration", declaration,
        "--assisted", *map(str, assisted),
    ], cwd=tmp_path, capture_output=True, text=True)
    return completed.returncode, json.loads(completed.stdout)


def test_pair_keeps_first_and_final_defect_evidence_and_missing_attempt(tmp_path):
    nominal = tmp_path / "accepted.step"
    wrong = tmp_path / "wrong-position.step"
    assert export_step(clevis("nominal"), nominal)
    assert export_step(clevis("wrong-position"), wrong)
    code, report = _grade(tmp_path, [nominal, wrong], [tmp_path / "missing.step", nominal])
    assert code == 0 and report["status"] == "GRADED"
    assert report["pair_id"] == "clevis-a"
    baseline, assisted = report["baseline"], report["assisted"]
    assert baseline["first_pass"] and not baseline["final_pass"]
    assert baseline["repair_exports"] == 1
    assert baseline["declared_pass_without_independent_pass"]
    assert baseline["previous_passes_now_nonpassing"] == {"base_mount": "FAIL"}
    assert not assisted["first_pass"] and assisted["final_pass"]
    assert assisted["declared_pass_without_independent_pass"] is None
    assert assisted["attempts"][0]["status"] == "EXECUTION_ERROR"
    assert assisted["attempts"][0]["required_checks"]["base_mount"] == "NOT_TESTED"


def test_corrupt_model_does_not_break_json_or_count_as_pass(tmp_path):
    corrupt = tmp_path / "bad.step"
    corrupt.write_bytes(b"INVALID STEP")
    code, report = _grade(tmp_path, [corrupt], [tmp_path / "unavailable.step"])
    assert code == 0 and report["status"] == "GRADED"
    assert not report["baseline"]["first_pass"]
    assert not report["assisted"]["final_pass"]
    assert report["baseline"]["attempts"][0]["artifact"]["sha256"] == hashlib.sha256(b"INVALID STEP").hexdigest()


def test_contract_lock_and_capture_paths_are_enforced(tmp_path):
    first = tmp_path / "first.step"
    for baseline, digest, detail in [
        ([first], "0" * 64, "contract SHA-256"),
        ([first, first], None, "distinct saved path"),
    ]:
        code, report = _grade(tmp_path, baseline, [first], digest=digest)
        assert code == 2 and report["status"] == "EXECUTION_ERROR"
        assert detail in report["detail"]
        assert "baseline" not in report


def test_repaired_intermediate_damage_is_retained_across_missing_attempts(tmp_path):
    snapshots = []
    for number, variant in enumerate(("wrong-position", "nominal", None, "wrong-position",
                                      "wrong-position", "nominal", "wrong-position", "nominal"), 1):
        path = tmp_path / f"attempt-{number}.step"
        snapshots.append(path)
        if variant:
            assert export_step(clevis(variant), path)
    code, report = _grade(tmp_path, snapshots, [tmp_path / "absent.step"])
    assert code == 0
    arm = report["baseline"]
    assert arm["final_pass"] and not arm["first_pass"]
    assert arm["previous_passes_now_nonpassing"] == {}
    assert arm["attempts"][2]["status"] == "EXECUTION_ERROR"
    assert arm["measured_regressions"] == [
        {"check": "base_mount", "passed_at": 2, "failed_at": 4},
        {"check": "base_mount", "passed_at": 6, "failed_at": 7},
    ]
    assert report["assisted"]["measured_regressions"] == []
