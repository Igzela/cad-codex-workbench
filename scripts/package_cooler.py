"""Package verified cooler results without overwriting earlier CAD snapshots."""

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.run_loop import source_fingerprint


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package(
    accepted: Path,
    destination: Path,
    bundles=(),
    names=("kerosene_cooler", "kerosene_cooler_small"),
):
    if destination.exists():
        raise ValueError(f"package destination already exists: {destination}")
    files = {}
    specs = {}
    for name in names:
        receipt_path = accepted / f"{name}.run.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        spec = accepted / f"{name}.yaml"
        if (
            receipt["status"] != "PASS"
            or receipt["source_sha256"] != source_fingerprint()
            or receipt["spec_sha256"] != sha(spec)
        ):
            raise ValueError(f"{name}: stale or failed geometry-validation receipt")
        specs[sha(spec)] = name
        files[f"{name}/{spec.name}"] = spec
        files[f"{name}/{receipt_path.name}"] = receipt_path
        artifacts = {item["path"]: item for item in receipt["artifacts"]}
        required = {
            name + suffix
            for suffix in (
                ".step",
                ".dxf",
                ".pdf",
                ".drawing.json",
                ".measurements.json",
                ".holes.csv",
            )
        }
        if not required.issubset(artifacts):
            raise ValueError(f"{name}: missing required CAD/drawing outputs")
        for item in receipt["artifacts"]:
            path = accepted / item["path"]
            if path.name != item["path"] or sha(path) != item["sha256"]:
                raise ValueError(f"{name}: artifact SHA mismatch: {item['path']}")
            files[f"{name}/{path.name}"] = path
    for bundle_path in bundles:
        bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
        name = specs.get(bundle["spec_sha256"])
        if (
            name is None
            or bundle.get("source_sha256") != source_fingerprint()
            or bundle.get("schema") != 2
        ):
            raise ValueError(
                "native bundle does not match this accepted spec/source revision"
            )
        validation = bundle_path.parent / "validation.json"
        if sha(validation) != bundle["validation_sha256"]:
            raise ValueError("native validation receipt SHA mismatch")
        validation_data = json.loads(validation.read_text(encoding="utf-8"))
        if (
            validation_data["status"] != "PASS"
            or validation_data["spec_sha256"] != bundle["spec_sha256"]
        ):
            raise ValueError(
                "native input was not issued from successful geometry validation"
            )
        prefix = f"{name}/solidworks-input/"
        files[prefix + "build.json"] = bundle_path
        files[prefix + "validation.json"] = validation
        for part in bundle["native_parts"]:
            reference = bundle_path.parent / part["reference_step"]
            if (
                reference.name != part["reference_step"]
                or sha(reference) != part["reference_sha256"]
            ):
                raise ValueError("native reference STEP SHA mismatch")
            files[prefix + reference.name] = reference
    destination.mkdir(parents=True)
    archive = destination / "cad-and-native-inputs.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zipped:
        for name, path in sorted(files.items()):
            zipped.write(path, name)
        zipped.writestr(
            "README.txt",
            "Verified Linux CAD/drawing data and optional validated native-build inputs.\nNo SLDPRT/SLDASM/SLDDRW: real Windows + SolidWorks 2024 remains untested here.\nGeometry checks are not engineering approval. See repository docs/cooler-v2-workflow.md.\n",
        )
    with zipfile.ZipFile(archive) as zipped:
        if zipped.testzip() is not None:
            raise ValueError("archive CRC verification failed")
    primary = names[0]
    for suffix in (".pdf", ".dxf", ".drawing.json", ".measurements.json", ".holes.csv"):
        shutil.copy2(accepted / (primary + suffix), destination / (primary + suffix))
    manifest = dict(
        scope="verified geometry/drawing data; no engineering release or real SW execution",
        source_sha256=source_fingerprint(),
        files=[
            dict(path=p.name, bytes=p.stat().st_size, sha256=sha(p))
            for p in sorted(destination.iterdir())
            if p.is_file()
        ],
        zip_entries=[
            dict(path=name, sha256=sha(path)) for name, path in sorted(files.items())
        ],
    )
    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("accepted", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--bundle", type=Path, action="append", default=[])
    args = parser.parse_args()
    try:
        print(package(args.accepted, args.destination, args.bundle))
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
