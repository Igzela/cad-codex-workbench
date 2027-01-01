"""First-angle STEP preview or isolated step-three-view-toolkit V4 job."""
from __future__ import annotations

import argparse
import os
import json
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from validators.common.step_static_lint import lint_step_file
from validators.common.dxf_diff_lint import lint_dxf


from scripts.cx_drawing import build_source, check_job, digest


def preview(source, folder, template=None):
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
    ox = oy = 0.0
    if template:
        # Keep all marks above the title strip of the unbound A3 at 1:1.
        if w + gap + d > 350 or h + gap + d > 150:
            raise ValueError("Part needs another view scale. Use the V4 MCP for a scale plan.")
        ox, oy = (420 - (w + gap + d))/2, 180 + (d + gap - h)/2
        doc = ezdxf.readfile(template)
        if "DASHED" not in doc.linetypes:
            doc.linetypes.add("DASHED", pattern=[6.0, 4.0, -2.0])
    else:
        doc = ezdxf.new("R2010", setup=True, units=4)
    model = doc.modelspace()
    views = [
        ("FRONT", (0, -1, 0), (0, 0, 1), 0, 0, w, h),
        ("TOP", (0, 0, 1), (0, 1, 0), 0, -d-gap, w, d),
        ("LEFT", (-1, 0, 0), (0, 0, 1), w+gap, 0, d, h),
    ]
    views = [(n, eye, up, x+ox, y+oy, a, b) for n, eye, up, x, y, a, b in views]
    from validators.common.dxf_diff_lint import _geoms_duplicate
    for name, direction, up, x, y, width, height in views:
        retained = []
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
                # Front and back box edges can have the same projection.
                # Keep visible linework first; never mutate the source shape.
                if any(_geoms_duplicate(edge, old, 1e-7) for old in retained):
                    continue
                retained.append(edge)
                copy = edge.copy()
                copy.transform(shift)
                model.add_foreign_entity(copy, copy=False)
                copy.dxf.layer = layer
                copy.dxf.linetype = "BYLAYER"
    for x, y, width, height, angle in [(0, 0, w, h, 0), (0, 0, w, h, 90), (w+gap, 0, d, h, 0)]:
        x, y = x + ox, y + oy
        p2 = (x, y+height) if angle else (x+width, y)
        model.add_linear_dim(dimstyle="Standard", override={"dimtxt": 2.5, "dimasz": 2.5, "dimdec": 2}, base=(x-gap/3, y+height+gap/3), p1=(x, y), p2=p2, angle=angle).render()
    drawing = template or folder / "preview.dxf"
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


def bind_part(session, name, sha):
    inventory = session.call("pro_strict_inventory", source=name)
    if inventory["source_sha256"] != sha or inventory["edition"] != "manufacturing-part":
        raise ValueError("Source or V4 edition mismatch")
    if len(inventory["occurrences"]) != 1:
        raise ValueError("V4 part drafting requires one occurrence. Select a part in MCP.")
    scope = inventory["occurrences"][0]["id"]
    contract = session.call("pro_source_contract", source=name, scope=scope,
                            drawing_purpose="manufacturing_part", purpose_basis="requested_use")
    if (contract["source_sha256"] != sha or contract["inventory_sha256"] != inventory["inventory_sha256"]
            or contract["drawing_purpose_plan"]["status"] != "DECLARED_PURPOSE_PLAN_ONLY"):
        raise ValueError("V4 purpose contract mismatch")
    return scope, inventory, contract


def v4(source, folder, toolkit):
    from scripts.three_view_v4 import Session

    name = source.relative_to(folder).as_posix()
    sha = digest(source)
    with Session(toolkit, folder) as session:
        scope, inventory, contract = bind_part(session, name, sha)
        visual = session.call("pro_source_visual_preview", source=name, scope=scope,
                              source_sha256=sha, inventory_sha256=inventory["inventory_sha256"])
        if (visual["source_sha256"] != sha or visual["inventory_sha256"] != inventory["inventory_sha256"]
                or visual["scope"] != scope or visual["actual_hlr_view_count"] < 1
                or visual["actual_source_solid_count"] != 1):
            raise ValueError("Expected a matching V4 single-solid visual inventory")
        # View choice belongs to the model after visual inspection. This
        # fixed-view draft cannot issue a receipt for a human or AI decision.
        for key, data in (("tools", session.tools), ("inventory", inventory),
                          ("contract", contract), ("visual_preview", visual)):
            (folder / f"{key}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        sheet = session.call("pro_fixed_sheet_template", paper="A3", variant="unbound", paper_scale=1.0)
        if sheet["status"] != "FIXED_SHEET_WORK_COPY_READY":
            raise ValueError(f"V4 sheet unavailable: {sheet.get('reason')}")
        path = (folder / sheet["native_dxf"]).resolve()
        if (not path.is_relative_to(folder) or path.suffix.lower() != ".dxf"
                or digest(path) != sheet["initial_native_sha256"] or digest(source) != sha
                or sheet["paper_mm"] != [420, 297] or sheet["paper_scale"] != 1):
            raise ValueError("Unexpected V4 sheet or source hash")
        drawings, info = preview(source, folder, path)
        info.update(edition="1.5.15", scope=scope, hlr_views=visual["actual_hlr_view_count"], template_issue=sheet["issue_id"],
                    tool_count=len(session.tools), inventory_sha256=inventory["inventory_sha256"])
        return drawings, info


def serve(folder, toolkit, record):
    """Give the client the real V4 server, including its session-bound receipts."""
    from scripts.three_view_v4 import command

    print(f"V4 workspace: {folder} (input/model.step)", file=sys.stderr, flush=True)
    # No interception of MCP output or synthesized model decisions.
    subprocess.run(command(toolkit, folder), cwd=folder, check=True)
    record["status"] = "session_closed"
    output = folder / "part-machining-output"
    for index, path in enumerate(sorted(output.rglob("*.dxf"))):
        if not path.resolve().is_relative_to(folder):
            raise ValueError("Drawing outside session workspace")
        lint = lint_dxf(path)
        (folder / f"session_lint_{index}.json").write_text(json.dumps(lint.to_dict(), indent=2), encoding="utf-8")
        record["drawings"].append({"dxf": path.relative_to(folder).as_posix(),
                                   "sha256": digest(path), "conforms": lint.conforms and lint.entity_count > 0})
    if any(not d["conforms"] for d in record["drawings"]):
        record["status"] = "lint_failed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--mode", choices=["preview", "v4", "mcp"], default="v4")
    parser.add_argument("--toolkit", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "three_view")
    parser.add_argument("--check", type=Path, help="Compare a prior workbench.json and its DXFs with the current source")
    args = parser.parse_args()
    if args.check:
        try:
            print(json.dumps(check_job(args.check, args.source)))
            return 0
        except Exception as exc:
            print(f"Cannot confirm current drawing: {exc}", file=sys.stderr)
            return 1
    is_job = args.source.suffix.lower() in {".yaml", ".yml"}
    if args.mode != "preview" and not args.toolkit and os.getenv("CAD_V4_HOME"):
        args.toolkit = Path(os.environ["CAD_V4_HOME"])
    if (not is_job and args.source.suffix.lower() not in {".step", ".stp"}) or not args.source.is_file():
        parser.error("Expected an existing STEP/STP file or CX job YAML")
    if args.mode != "preview" and not args.toolkit:
        parser.error("V4 requires --toolkit pointing to an installed 1.5.15 edition")
    if args.mode == "preview" and args.toolkit:
        parser.error("Use --mode v4 with a toolkit")
    args.out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=args.out.resolve()))
    record = {"mode": args.mode, "manual_review_required": True, "status": "failed", "production_approval": False,
              "input": str(args.source), "drawings": []}
    try:
        source = folder / "input" / "model.step"
        source.parent.mkdir()
        staged = source.with_name("design.yaml") if is_job else source
        shutil.copyfile(args.source, staged)
        original = digest(staged)
        if is_job:
            brief = build_source(staged, source)
            path = folder / "drawing_brief.json"
            path.write_text(json.dumps(brief, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
            record.update(part_id=brief["part_id"], spec_sha256=original, brief_sha256=digest(path))
            if args.mode == "mcp":
                print(f"Review design evidence in {path}", file=sys.stderr, flush=True)
        record["source_sha256"] = digest(source)
        step = lint_step_file(source)
        (folder / "step_lint.json").write_text(json.dumps(step.to_dict(), indent=2), encoding="utf-8")
        if not step.passed:
            raise ValueError("STEP preflight failed; see step_lint.json")
        if args.mode == "mcp":
            serve(folder, args.toolkit, record)
            drawings, details = [], {}
        elif args.mode == "preview":
            drawings, details = preview(source, folder)
        else:
            drawings, details = v4(source, folder, args.toolkit)
        if (digest(args.source) != original or digest(staged) != original
                or digest(source) != record["source_sha256"]
                or (is_job and digest(path) != record["brief_sha256"])):
            raise ValueError("Design or staged evidence changed during drafting")
        record.update(details)
        for drawing in drawings:
            lint = lint_dxf(drawing)
            (folder / (drawing.stem + "_lint.json")).write_text(json.dumps(lint.to_dict(), indent=2), encoding="utf-8")
            record["drawings"].append({"dxf": drawing.relative_to(folder).as_posix(),
                                       "sha256": digest(drawing), "errors": [e.message for e in lint.findings if e.severity=="error"][:5],
                                       "metric_errors": lint.metric_errors, "conforms": lint.conforms and lint.entity_count > 0})
        if drawings:
            record["status"] = "review_required" if all(d["conforms"] for d in record["drawings"]) else "lint_failed"
    except Exception as exc:
        record["status"] = "failed"
        record["error"] = f"{type(exc).__name__}: {exc}"
    (folder / "workbench.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"folder": str(folder), **record}, ensure_ascii=False), file=sys.stderr if args.mode == "mcp" else sys.stdout)
    return 0 if record["status"] in {"review_required", "session_closed"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
