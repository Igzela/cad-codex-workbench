"""Build a single CX drawing source, then verify the exported STEP independently."""
from dataclasses import asdict
import hashlib
import json
import math

import yaml

from cx_integration import feature_library as features
from cx_integration.core import Build123dOCPBackend

PARTS = {
    "flange": (features.BoltedFlangeSpec, features.build_bolted_flange),
    "shaft": (features.SteppedShaftSpec, features.build_stepped_shaft),
    "tube": (features.CylindricalTubeSpec, features.build_cylindrical_tube),
    "tubesheet": (features.TubesheetHoleFieldSpec, features.build_tubesheet),
    "pillow_block": (features.PillowBlockSpec, features.build_pillow_block),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        data = super().construct_mapping(node, deep)
        if len(data) != len(node.value):
            raise ValueError("Duplicate YAML key or merged field")
        return data


def numeric(value):
    if isinstance(value, list):
        return tuple(numeric(item) for item in value)
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected finite numeric CX parameters")
    return value


def build_source(spec_path, target):
    data = yaml.load(spec_path.read_bytes(), Loader=UniqueLoader)
    required = {"part_id", "kind", "units", "parameters"}
    if not isinstance(data, dict) or not required <= data.keys() or data.keys() - required - {"drawing"}:
        raise ValueError("Expected a single CX part job, not an assembly or acceptance spec")
    if data["units"] != "mm" or data["kind"] not in PARTS:
        raise ValueError("Expected mm and a supported CX part kind")
    if not isinstance(data["part_id"], str) or not data["part_id"].strip():
        raise ValueError("Missing part identity")
    notes = data.get("drawing", {})
    if (not isinstance(notes, dict) or notes.keys() - {"material", "datums", "tolerances", "requirements"}
            or any(not isinstance(v, str) or not v.strip() for v in notes.values())):
        raise ValueError("Drawing fields must be nonempty text")
    cls, build = PARTS[data["kind"]]
    params = {k: numeric(v) for k, v in data["parameters"].items()}
    spec = cls(**params)
    spec.validate()
    backend = Build123dOCPBackend()
    shape, before = build(backend, spec)
    backend.export_step(shape, target)
    after = backend.compute_metrics(backend.import_step(target))
    if (not after.is_valid or after.solid_count != 1 or after.volume_mm3 <= 0
            or not math.isclose(before.volume_mm3, after.volume_mm3, rel_tol=1e-6)
            or any(abs(x-y) > 0.001 for x, y in zip(
                before.bbox_min_mm + before.bbox_max_mm, after.bbox_min_mm + after.bbox_max_mm))):
        raise ValueError("CX STEP round trip failed")
    return {"part_id": data["part_id"], "kind": data["kind"], "units": "mm",
            "parameters": asdict(spec), "drawing": notes,
            "step_readback": after.to_dict(), "source_sha256": digest(target),
            "spec_sha256": digest(spec_path), "requires_engineering_review": True}


def check_job(report, current):
    record = json.loads(report.read_bytes())
    root = report.resolve().parent
    if record["status"] not in ("review_required", "session_closed") or not record["drawings"]:
        raise ValueError("No drawing with completed lint")
    files = [("input/model.step", record["source_sha256"])]
    if "spec_sha256" in record:
        files.extend([("input/design.yaml", record["spec_sha256"]),
                      ("drawing_brief.json", record["brief_sha256"])])
    if digest(current) != record.get("spec_sha256", record["source_sha256"]):
        raise ValueError("Design changed; regenerate this drawing job")
    for drawing in record["drawings"]:
        if not drawing["conforms"]:
            raise ValueError("Failed DXF checks")
        files.append((drawing["dxf"], drawing["sha256"]))
    for name, expected in files:
        path = (root / name).resolve()
        if not path.is_relative_to(root) or digest(path) != expected:
            raise ValueError(f"Changed job artifact: {name}")
    return {"hashes_match": True, "production_approval": False, "manual_review_required": True}
