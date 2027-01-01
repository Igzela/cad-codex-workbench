"""First-angle STEP preview or isolated step-three-view-toolkit v3 job."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from validators.common.step_static_lint import lint_step_file
from validators.common.dxf_diff_lint import lint_dxf


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def preview(source, folder):
    """Project real solids in mm. Front above plan, left view on the right."""
    import ezdxf
    from build123d import Compound, import_step
    from ezdxf import bbox
    from ezdxf.math import Matrix44
    from cadquery.scripts.drawing_geometry import edge_document, project

    solids = list(import_step(str(source)).solids())
    if not solids:
        raise ValueError("STEP has no solids")
    part = Compound(children=solids)
    if not part.is_valid:
        raise ValueError("Invalid STEP body")
    size = part.bounding_box().size
    w, d, h = size.X, size.Y, size.Z
    gap = max(30, max(w, d, h) * 0.2)
    doc = ezdxf.new("R2010", setup=True, units=4)
    model = doc.modelspace()
    views = [
        ("FRONT", (0, -1, 0), (0, 0, 1), 0, 0, w, h),
        ("TOP", (0, 0, 1), (0, 1, 0), 0, -d-gap, w, d),
        ("LEFT", (-1, 0, 0), (0, 0, 1), w+gap, 0, d, h),
    ]
    for name, direction, up, x, y, width, height in views:
        visible, hidden = project(part, direction, up)
        visible_doc = edge_document(visible)
        frame = bbox.extents(visible_doc.modelspace())
        if not frame.has_data:
            raise ValueError(f"Empty {name} projection")
        shift = Matrix44.translate(x - frame.extmin.x, y - frame.extmin.y, 0)
        for suffix, edges in (("VISIBLE", visible), ("HIDDEN", hidden)):
            layer = name + "_" + suffix
            doc.layers.add(layer, color=7 if suffix == "VISIBLE" else 8,
                           linetype="Continuous" if suffix == "VISIBLE" else "DASHED")
            if not edges:
                continue
            projected = visible_doc if suffix == "VISIBLE" else edge_document(edges)
            for edge in projected.modelspace():
                copy = edge.copy()
                copy.transform(shift)
                model.add_foreign_entity(copy, copy=False)
                copy.dxf.layer = layer
                copy.dxf.linetype = "BYLAYER"
    for x, y, width, height, angle in [(0, 0, w, h, 0), (0, 0, w, h, 90), (w+gap, 0, d, h, 0)]:
        p2 = (x, y+height) if angle else (x+width, y)
        model.add_linear_dim(base=(x-gap/3, y+height+gap/3), p1=(x, y), p2=p2, angle=angle).render()
    drawing = folder / "preview.dxf"
    doc.saveas(drawing)
    check = ezdxf.readfile(drawing).modelspace()
    for name, _, _, x, y, width, height in views:
        box = bbox.extents([e for e in check if e.dxf.layer == name+"_VISIBLE"])
        if not box.has_data or max(abs(a-b) for a, b in zip(
            (box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y),
            (x, y, x+width, y+height)
        )) > 0.05:
            raise ValueError(f"{name} projection does not match STEP bounds")
    return [drawing], {"size_mm": [w, d, h], "solid_count": len(solids),
                       "draft_state": "overall_dimensions_only"}


def checked_pages(job, expected, mode):
    """Independently bind all published sheets to the original STEP bytes."""
    result = json.loads((job / "result.json").read_bytes())
    review = job / "review.json"
    report = json.loads(review.read_bytes())
    if (result["review_sha256"] != digest(review) or report["source_sha256"] != expected
            or report["mode"] != mode or report["manual_review_required"] is not True
            or report["status"] != "review_required" or report["gap_count"] != len(report["coverage_gaps"])):
        raise ValueError("Inconsistent source, mode or review record")
    manifest = report["files_sha256"]
    for name, sha in manifest.items():
        path = job / name
        if (not re.fullmatch(r"[a-z_0-9]+[.](json|pdf|png|dxf)", name)
                or path.resolve().parent != job or not path.stat().st_size or digest(path) != sha):
            raise ValueError(f"Invalid artifact: {name}")
    pages = [p for p in ("sheet", "supplement", "detail", "focus")
             if p == "sheet" or report.get(p) or p+".dxf" in manifest]
    if len(pages) != report["sheet_count"]:
        raise ValueError("Sheet count mismatch")
    for page in pages:
        dims = "dimensions.json" if page == "sheet" else page + "_dimensions.json"
        if not {dims, page+".dxf", page+".pdf", page+".png"} <= manifest.keys():
            raise ValueError(f"Incomplete drawing page: {page}")
    return [job / (p+".dxf") for p in pages], {key: report.get(key) for key in (
        "draft_state", "gap_count", "coverage_gaps", "warnings", "sheet_count",
        "total_dimension_count", "unsectioned_holes", "unplaced_count", "next_action")}


def toolkit_run(source, folder, python, toolkit, mode, assist):
    entry = toolkit.resolve() / "mcp" / "cad-three-view" / "project.py"
    if not entry.is_file() or not python.is_file():
        raise ValueError("Supply the toolkit root and its Python executable")
    # Keep virtualenv symlinks intact. Do not inherit Workbench's import path.
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}}
    env["PYTHONNOUSERSITE"] = "1"

    def call(*args):
        proc = subprocess.run([str(python.absolute()), "-X", "utf8", "-B", str(entry),
                               *args, "--workspace", str(folder)], cwd=folder, env=env,
                              capture_output=True, encoding="utf-8", timeout=660, check=False)
        if proc.returncode:
            raise ValueError(f"Toolkit failed ({proc.returncode}): {proc.stderr[-2000:]}")
        return json.loads(proc.stdout)

    sha = digest(source)
    data = call(source.name, "--auto", mode, *(["--assist"] if assist else []))
    name = data["job"]
    if not re.fullmatch(r"output/auto-[0-9a-f]{12}", name):
        raise ValueError("Unexpected job path")
    job = folder / name
    if job.resolve() != job or digest(source) != sha:
        raise ValueError("Unexpected job location or changed STEP")
    call(name, "--review")
    return checked_pages(job, sha, mode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--mode", choices=["preview", "quote", "professional"], default="preview")
    parser.add_argument("--toolkit", type=Path)
    parser.add_argument("--python", type=Path)
    parser.add_argument("--assist", action="store_true")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "three_view")
    args = parser.parse_args()
    if args.source.suffix.lower() not in {".step", ".stp"} or not args.source.is_file():
        parser.error("Expected an existing STEP/STP file")
    if args.mode == "preview" and (args.toolkit or args.python or args.assist):
        parser.error("Select quote or professional for toolkit options")
    if args.mode != "preview" and not (args.toolkit and args.python):
        parser.error("External modes require --toolkit and --python")
    args.out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=args.out.resolve()))
    record = {"mode": args.mode, "manual_review_required": True, "status": "failed",
              "input": str(args.source), "drawings": []}
    try:
        source = folder / "model.step"
        shutil.copyfile(args.source, source)
        record["source_sha256"] = digest(source)
        step = lint_step_file(source)
        (folder / "step_lint.json").write_text(json.dumps(step.to_dict(), indent=2), encoding="utf-8")
        if not step.passed:
            raise ValueError("STEP preflight failed; see step_lint.json")
        if args.mode == "preview":
            drawings, details = preview(source, folder)
        else:
            drawings, details = toolkit_run(source, folder, args.python, args.toolkit, args.mode, args.assist)
        record.update(details)
        for drawing in drawings:
            lint = lint_dxf(drawing)
            (folder / (drawing.stem + "_lint.json")).write_text(json.dumps(lint.to_dict(), indent=2), encoding="utf-8")
            record["drawings"].append({"dxf": drawing.relative_to(folder).as_posix(),
                                       "sha256": digest(drawing), "conforms": lint.conforms and lint.entity_count > 0})
        record["status"] = "review_required" if all(d["conforms"] for d in record["drawings"]) else "lint_failed"
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
    (folder / "workbench.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"folder": str(folder), **record}, ensure_ascii=False))
    return 0 if record["status"] == "review_required" else 1


if __name__ == "__main__":
    raise SystemExit(main())
