"""Run one YAML spec through its generator, then its validator.

    python scripts/run_loop.py specs/examples/housing_v1.yaml

The loader rejects an unknown family before a generator runs. A passing run
prints the checks, the tolerance, and the spec path. A failing run writes a
repair note under ``outputs/`` and does not edit the CAD. A retry requires
the spec or generator source to be newer than that note.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import uuid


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
    if source_fingerprint() != _LOADED_SOURCE_SHA:
        raise ValueError(
            "pipeline source changed after this Python process imported it; restart the command before generating CAD"
        )
    spec_sha = hashlib.sha256(spec_path.read_bytes()).hexdigest()
    source_sha = source_fingerprint()
    try:
        write_dxf, write_step = cad_outputs(spec)
    except ValueError as exc:
        destination.mkdir(parents=True, exist_ok=True)
        errors = [" ".join(str(exc).split())]
        _fail(note_path, spec_path, errors)
        _result(
            spec_path,
            destination,
            errors,
            expected_spec=spec_sha,
            expected_source=source_sha,
        )
        return errors

    destination.mkdir(parents=True, exist_ok=True)
    stem = spec_path.stem
    dxf_path = destination / f"{stem}.dxf"
    step_path = destination / f"{stem}.step"

    from autocad.scripts.generate_dxf import generate_dxf
    from autocad.validators.check_dxf import validate_dxf
    from cadquery.scripts.generate_step import generate_step
    from validators.step.check_step import validate_step

    # Keep the public filenames/CLI, but preserve previous CAD on a failed edit.
    # First-run failed geometry remains inspectable at the historical paths.
    with tempfile.TemporaryDirectory(prefix=f".{stem}-backup-", dir=destination) as tmp:
        backup = Path(tmp)
        previous = _artifacts(destination, stem)
        for path in previous:
            shutil.copy2(path, backup / path.name)
        _result(
            spec_path,
            destination,
            [],
            status="RUNNING",
            expected_spec=spec_sha,
            expected_source=source_sha,
        )
        errors: list[str] = []
        if write_dxf:
            errors.extend(_generate("DXF", lambda: generate_dxf(spec_path, dxf_path)))
        if write_step and not errors:
            errors.extend(
                _generate("STEP", lambda: generate_step(spec_path, step_path))
            )
        if not errors:
            if write_dxf:
                errors.extend(
                    _validate("DXF", lambda: validate_dxf(spec_path, dxf_path))
                )
            if write_step:
                errors.extend(
                    _validate("STEP", lambda: validate_step(spec_path, step_path))
                )
        if not errors and (
            hashlib.sha256(spec_path.read_bytes()).hexdigest() != spec_sha
            or source_fingerprint() != source_sha
        ):
            errors.append(
                "spec or pipeline source changed during generation/validation; results are not accepted"
            )
        if errors:
            candidate = None
            if previous:
                candidate = destination / f"{stem}-failed" / uuid.uuid4().hex[:12]
                candidate.mkdir(parents=True)
                for path in _artifacts(destination, stem):
                    shutil.move(path, candidate / path.name)
                for path in previous:
                    shutil.copy2(backup / path.name, path)
            _fail(note_path, spec_path, errors)
            _result(
                spec_path,
                destination,
                errors,
                candidate=candidate,
                expected_spec=spec_sha,
                expected_source=source_sha,
            )
            return errors

    if note_path.exists():
        note_path.unlink()
    _result(
        spec_path, destination, [], expected_spec=spec_sha, expected_source=source_sha
    )
    print("This is a geometry check, not a shop release.")
    return []


def source_fingerprint() -> str:
    """Bind results to the code which generated AND checked them, not mtimes."""
    source_root = Path(__file__).resolve().parents[1]
    paths = [
        source_root / "scripts/run_loop.py",
        source_root / "scripts/run_requirement.py",
    ]
    for directory in (
        "cadquery/scripts",
        "autocad/scripts",
        "autocad/validators",
        "validators",
    ):
        paths.extend((source_root / directory).rglob("*.py"))
    digest = hashlib.sha256()
    for path in sorted(set(paths)):
        if path.is_file():
            digest.update(str(path.relative_to(source_root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _artifacts(destination: Path, stem: str) -> list[Path]:
    return [
        p
        for p in sorted(destination.glob(f"{stem}.*"))
        if p.is_file()
        and p.suffix in {".step", ".dxf", ".pdf", ".stl", ".png", ".json", ".csv"}
        and p.name != f"{stem}.run.json"
    ]


def _result(
    spec_path,
    destination,
    errors,
    *,
    status=None,
    candidate=None,
    expected_spec=None,
    expected_source=None,
):
    record = dict(
        status=status or ("FAIL" if errors else "PASS"),
        utc=datetime.now(timezone.utc).isoformat(),
        spec_sha256=expected_spec or hashlib.sha256(spec_path.read_bytes()).hexdigest(),
        source_sha256=expected_source or source_fingerprint(),
        errors=errors,
        failed_candidate=str(candidate) if candidate else None,
        artifacts=[
            dict(
                path=p.name,
                sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                bytes=p.stat().st_size,
            )
            for p in _artifacts(destination, spec_path.stem)
        ],
        engineering_status="NOT APPROVED; geometry checks only",
    )
    (destination / f"{spec_path.stem}.run.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _validate(label, validate):
    try:
        errors = validate()
        if not isinstance(errors, list) or not all(isinstance(e, str) for e in errors):
            raise ValueError("validator must return a list of error strings")
        return errors
    except Exception as exc:
        return [f"{label} validator: {' '.join(str(exc).split())}"]


def _require_edit(spec_path: Path, note_path: Path) -> None:
    """Keep a failure until the spec or generator source is strictly newer."""
    if not note_path.exists():
        return
    source = spec_path if spec_path.is_absolute() else REPO_ROOT / spec_path
    note_time = note_path.stat().st_mtime_ns
    if source.stat().st_mtime_ns > note_time:
        return
    directories = (
        _GENERATOR_DIRS
        if _GENERATOR_DIRS is not None
        else (REPO_ROOT / "autocad/scripts", REPO_ROOT / "cadquery/scripts")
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


_LOADED_SOURCE_SHA = source_fingerprint()

if __name__ == "__main__":
    raise SystemExit(main())
