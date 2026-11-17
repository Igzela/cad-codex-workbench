"""Post-COM acceptance: actually parse SW STEP, PDF and DXF exports.

Requires a real successful SW log. Does not simulate or issue native CAD.
"""

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from validators.kerosene_cooler import measure_cooler, validate_pdf
from cadquery.scripts.kerosene_cooler import build_components
from validators.common.spec_loader import load_spec


def validate(spec_path: Path, bundle_path: Path, folder: Path) -> list[str]:
    import ezdxf
    from build123d import Compound, import_step

    errors = []
    data = json.loads(bundle_path.read_text(encoding="utf-8"))
    result = json.loads((folder / "solidworks-result.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(spec_path.read_bytes()).hexdigest()
    if (
        result.get("status") not in ("PASS", "API_PASS")
        or result.get("spec_sha256") != digest
        or data["spec_sha256"] != digest
    ):
        return ["Missing successful native result tied to the current spec SHA"]
    if data.get("schema") == 2:
        receipt = (bundle_path.parent / "validation.json").read_bytes()
        check = json.loads(receipt)
        if (
            hashlib.sha256(receipt).hexdigest() != data.get("validation_sha256")
            or check.get("status") != "PASS"
            or check.get("spec_sha256") != digest
        ):
            return ["Stale or corrupted geometry-validation receipt"]
    for d in data["native_parts"]:
        name = d["key"]
        try:
            reference_path = bundle_path.parent / d["reference_step"]
            if (
                hashlib.sha256(reference_path.read_bytes()).hexdigest()
                != d["reference_sha256"]
            ):
                errors.append(name + ": reference STEP SHA mismatch")
                continue
            reference = import_step(bundle_path.parent / d["reference_step"])
            native = import_step(folder / (name + "-native.step"))
            if len(native.solids()) != 1 or not native.is_valid:
                errors.append(f"{name}: invalid native export")
            for a, b in zip(
                list(native.bounding_box().min) + list(native.bounding_box().max),
                d["bbox_mm"],
            ):
                if abs(a - b) > 0.02:
                    errors.append(f"{name}: exported bbox mismatch")
            tol = max(0.5, reference.volume * 1e-7)
            intersection = reference.intersect(native)
            common = (
                0
                if intersection is None
                else (
                    intersection.volume
                    if hasattr(intersection, "volume")
                    else sum(s.volume for s in intersection)
                )
            )
            if reference.volume + native.volume - 2 * common > tol:
                errors.append(
                    f"{name}: native STEP differs geometrically from validated reference"
                )
        except Exception as exc:
            errors.append(f"{name}: native STEP read/measure error: {exc}")
    try:
        imported = list(import_step(folder / "cooler-native.step").solids())
        expected = build_components(load_spec(spec_path))
        canonical = []
        if len(imported) != len(expected):
            errors.append("native assembly solid count mismatch")
        else:
            # SW product names vary by locale/version; match measured envelopes,
            # then run the SAME hole/axis/volume/pose/interference checks.
            for ref in expected:
                rb = ref.bounding_box()
                rc = (rb.min + rb.max) * 0.5
                closest = min(
                    imported,
                    key=lambda b: (
                        (
                            ((b.bounding_box().min + b.bounding_box().max) * 0.5) - rc
                        ).length
                    ),
                )
                imported.remove(closest)
                body = deepcopy(closest)
                body.label = ref.label
                canonical.append(body)
            report = measure_cooler(
                spec_path,
                folder / "cooler-native.step",
                shape=Compound(children=canonical),
            )
            errors.extend(report["errors"])
            (folder / "native-measurements.json").write_text(
                json.dumps(report, indent=2, ensure_ascii=False) + "\n"
            )
    except Exception as exc:
        errors.append(f"native assembly STEP read/measure error: {exc}")
    errors.extend(validate_pdf(folder / "cooler.pdf"))
    for name in ("01-assembly", "02-bundle", "03-parts"):
        try:
            doc = ezdxf.readfile(folder / (name + ".dxf"))
            if doc.audit().has_errors:
                errors.append(name + ": DXF audit errors")
            if not any(
                e.dxftype() in ("LINE", "CIRCLE", "ARC", "LWPOLYLINE", "INSERT")
                for e in doc.modelspace()
            ):
                errors.append(name + ": empty DXF geometry")
            # DWG is proprietary: this is a header check only, not a full parser.
            header = (folder / (name + ".dwg")).read_bytes()[:6]
            if not header.startswith(b"AC10"):
                errors.append(name + ": invalid DWG header")
        except Exception as exc:
            errors.append(f"{name}: exported drawing parse failure: {exc}")
    return errors


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec", type=Path)
    p.add_argument("bundle", type=Path)
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    try:
        errors = validate(args.spec, args.bundle, args.folder)
    except Exception as exc:
        errors = [str(exc)]
    print(
        json.dumps(
            {"status": "FAIL" if errors else "PASS", "errors": errors},
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.folder.is_dir() and args.spec.is_file():
        (args.folder / "native-acceptance.json").write_text(
            json.dumps(
                {
                    "status": "FAIL" if errors else "PASS",
                    "errors": errors,
                    "spec_sha256": hashlib.sha256(args.spec.read_bytes()).hexdigest(),
                    "scope": "real SW API result plus re-parsed exported geometry and drawing files",
                    "engineering_status": "NOT APPROVED",
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
