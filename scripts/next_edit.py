"""Read a repair note and print the allowed next edit.

    python scripts/next_edit.py outputs/bc-03-repair.md

A failed loop writes ``outputs/<spec>-repair.md``. This command reads that
note. It prints the spec path, each failed check, and the allowed next edit.
That edit is the spec or the generator.

The command refuses a missing note and a note that does not name a spec. It
does not edit the CAD or the spec. After someone changes the spec or the
generator, run ``python scripts/run_requirement.py`` or
``python scripts/run_loop.py`` again. That run clears the failure.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


_SPEC_PREFIX = "spec:"
_CHECK_PREFIX = "failed check:"
ALLOWED_NEXT_EDIT = "the spec or the generator"


def parse_repair_note(text: str) -> tuple[str, list[str]]:
    """Return the spec path and the failed checks named in a repair note."""
    spec = ""
    checks: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(_SPEC_PREFIX) and not spec:
            spec = line[len(_SPEC_PREFIX) :].strip()
        elif line.startswith(_CHECK_PREFIX):
            check = line[len(_CHECK_PREFIX) :].strip()
            if check:
                checks.append(check)
    if not spec:
        raise ValueError("repair note does not name a spec")
    return spec, checks


def read_repair_note(note_path: str | Path) -> tuple[str, list[str]]:
    """Read a repair note. Raise if it is missing or does not name a spec."""
    path = Path(note_path)
    if not path.is_file():
        raise FileNotFoundError(f"repair note is missing: {path}")
    return parse_repair_note(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read a repair note and print the spec path, the failed checks, "
            "and the allowed next edit."
        )
    )
    parser.add_argument("note", help="Path to outputs/<spec>-repair.md")
    args = parser.parse_args(argv)
    try:
        spec, checks = read_repair_note(args.note)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"spec: {spec}")
    for check in checks:
        print(f"failed check: {check}")
    print(f"next edit: {ALLOWED_NEXT_EDIT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
