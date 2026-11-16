"""The next edit starts from a written repair note and leaves the CAD alone."""

from pathlib import Path

import pytest

from scripts.next_edit import main
from scripts.run_loop import repair_note


REPO_ROOT = Path(__file__).resolve().parents[1]
BOARD = REPO_ROOT / "specs/benchmark/bc-03.yaml"
FAILED_WIDTH = "outline width: expected 85.0000 mm, measured 1.0000 mm, tolerance 0.0500 mm"
FAILED_HOLE = "hole diameter: expected 6.0000 mm, measured 8.0000 mm, tolerance 0.0500 mm"


def test_written_repair_note_names_the_spec_and_the_next_edit(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
):
    errors = [FAILED_WIDTH, FAILED_HOLE]
    note = tmp_path / "bc-03-repair.md"
    note.write_text(repair_note(BOARD, errors), encoding="utf-8")
    cad = tmp_path / "bc-03.dxf"
    cad.write_bytes(b"untouched dxf")
    spec_bytes = BOARD.read_bytes()
    note_bytes = note.read_bytes()
    cad_bytes = cad.read_bytes()

    assert main([str(note)]) == 0

    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == (
        "spec: specs/benchmark/bc-03.yaml\n"
        f"failed check: {FAILED_WIDTH}\n"
        f"failed check: {FAILED_HOLE}\n"
        "next edit: the spec or the generator\n"
    )
    assert BOARD.read_bytes() == spec_bytes
    assert note.read_bytes() == note_bytes
    assert cad.read_bytes() == cad_bytes


def test_missing_repair_note_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    missing = tmp_path / "bc-03-repair.md"

    assert main([str(missing)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"repair note is missing: {missing}" in captured.err
    assert not missing.exists()


@pytest.mark.parametrize(
    "text",
    [
        "# Repair note\n\nfailed check: outline width\nnext edit: the spec or the generator\n",
        "# Repair note\n\nspec:\nfailed check: outline width\n",
        "# Repair note\n\nspec:   \nfailed check: outline width\n",
    ],
)
def test_repair_note_without_a_spec_is_refused(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    text: str,
):
    note = tmp_path / "bc-03-repair.md"
    note.write_text(text, encoding="utf-8")
    spec_bytes = BOARD.read_bytes()

    assert main([str(note)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "repair note does not name a spec" in captured.err
    assert note.read_text(encoding="utf-8") == text
    assert BOARD.read_bytes() == spec_bytes
