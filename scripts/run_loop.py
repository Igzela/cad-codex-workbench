"""Run one YAML spec through its generator, then its validator.

    python scripts/run_loop.py specs/examples/housing_v1.yaml

The loader rejects an unknown family before a generator runs. A passing run
prints the checks, the tolerance, and the spec path. A failing run writes a
repair note under ``outputs/`` and does not edit the CAD. A retry requires
the spec or generator source to be newer than that note.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from validators.common.spec_loader import load_spec, part_family


OUTPUT_DIR = REPO_ROOT / "outputs"
_GENERATOR_DIRS: tuple[Path, ...] | None = None

# Families that already have a generator. Rectangular plates are split below:
# a missing thickness is DXF only.
_DXF_FAMILIES = frozenset(
    {
        "enclosure",
        "kerosene_cooler",
        "circular_plate",
        "rectangular_plate",
        "inside_corner_bracket",
        "shaft_in_pillow_blocks",
    }
)
_STEP_FAMILIES = frozenset(
    {
        "enclosure",
        "kerosene_cooler",
        "circular_plate",
        "rectangular_plate",
        "coaxial_shaft",
        "inside_corner_bracket",
        "assembly",
        "shaft_in_pillow_blocks",
    }
)


def cad_outputs(spec: dict) -> tuple[bool, bool]:
    """Return ``(write_dxf, write_step)`` for a spec the loader has accepted."""
    family = part_family(spec)
    write_dxf = family in _DXF_FAMILIES
    write_step = family in _STEP_FAMILIES
    if family == "rectangular_plate":
        from cadquery.scripts.rectangular_plate import has_thickness

        write_step = has_thickness(spec)
    if not write_dxf and not write_step:
        raise ValueError(f"part family {family!r} has no CAD output")
    return write_dxf, write_step


def run_loop(spec_path: str | Path, output_dir: Path | None = None) -> list[str]:
    """Generate, then validate. Returns the failed checks.

    After the repair gate, ``load_spec`` rejects an unknown family before
    a generator or a CAD kernel is imported.
    """
    spec_path = Path(spec_path)
    if not spec_path.is_absolute():
        spec_path = REPO_ROOT / spec_path
    destination = output_dir or OUTPUT_DIR
    note_path = destination / f"{spec_path.stem}-repair.md"
    _require_edit(spec_path, note_path)
    spec = load_spec(spec_path)
    try:
        write_dxf, write_step = cad_outputs(spec)
    except ValueError as exc:
        destination.mkdir(parents=True, exist_ok=True)
        errors = [" ".join(str(exc).split())]
        _fail(note_path, spec_path, errors)
        return errors

    destination.mkdir(parents=True, exist_ok=True)
    stem = spec_path.stem
    dxf_path = destination / f"{stem}.dxf"
    step_path = destination / f"{stem}.step"

    from autocad.scripts.generate_dxf import generate_dxf
    from autocad.validators.check_dxf import validate_dxf
    from cadquery.scripts.generate_step import generate_step
    from validators.step.check_step import validate_step

    errors: list[str] = []
    if write_dxf:
        errors.extend(_generate("DXF", lambda: generate_dxf(spec_path, dxf_path)))
    if write_step and not errors:
        errors.extend(_generate("STEP", lambda: generate_step(spec_path, step_path)))
    if errors:
        _fail(note_path, spec_path, errors)
        return errors

    if write_dxf:
        errors.extend(validate_dxf(spec_path, dxf_path))
    if write_step:
        errors.extend(validate_step(spec_path, step_path))
    if errors:
        _fail(note_path, spec_path, errors)
        return errors

    if note_path.exists():
        note_path.unlink()
    print("This is a geometry check, not a shop release.")
    return []


def _require_edit(spec_path: Path, note_path: Path) -> None:
    """Keep a failure until the spec or generator source is strictly newer."""
    if not note_path.exists():
        return
    source = spec_path if spec_path.is_absolute() else REPO_ROOT / spec_path
    note_time = note_path.stat().st_mtime_ns
    if source.stat().st_mtime_ns > note_time:
        return
    directories = _GENERATOR_DIRS if _GENERATOR_DIRS is not None else (
        REPO_ROOT / "autocad/scripts", REPO_ROOT / "cadquery/scripts"
    )
    for directory in directories:
        if any(
            path.stat().st_mtime_ns > note_time
            for path in directory.rglob("*.py")
            if path.name != "render_png.py"
        ):
            return
    raise ValueError(
        f"rerun refused: repair note {_display(note_path)} has no newer spec or generator. "
        f"First run python scripts/next_edit.py {_display(note_path)}, "
        "then edit the spec or the generator before rerunning."
    )


def repair_note(spec_path: str | Path, errors: list[str]) -> str:
    """Short note: the spec, each failed check, and the next edit."""
    lines = ["# Repair note", "", f"spec: {_display(Path(spec_path))}"]
    for error in errors:
        lines.append(f"failed check: {error}")
    lines.append("next edit: the spec or the generator")
    lines.append("")
    return "\n".join(lines)


def _generate(label: str, generate) -> list[str]:
    try:
        generate()
    except Exception as exc:  # noqa: BLE001 - the note is the failure record
        message = " ".join(str(exc).split())
        return [f"{label} generator: {message}"]
    return []


def _fail(note_path: Path, spec_path: Path, errors: list[str]) -> None:
    note_path.write_text(repair_note(spec_path, errors), encoding="utf-8")
    print(f"spec: {_display(spec_path)}")
    print("result: fail")
    for error in errors:
        print(f"failed check: {error}")
    print(f"repair note: {_display(note_path)}")
    print("next edit: the spec or the generator")


def _display(path: Path) -> str:
    candidate = path if path.is_absolute() else REPO_ROOT / path
    try:
        return str(candidate.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run one YAML spec through its generator, then its validator."
    )
    parser.add_argument("spec", help="Path to a YAML spec")
    args = parser.parse_args(argv)
    try:
        errors = run_loop(args.spec)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
