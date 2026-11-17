"""Validate the ordinary loop, then issue a content-addressed native build input.

No YAML parser or second parameter system in the Windows program: it consumes
these checked dimensions, placements and measured reference bodies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_loop import run_loop, source_fingerprint
from validators.common.spec_loader import load_spec, part_family
from cadquery.scripts.kerosene_cooler import (
    parameters,
    tube_positions,
    build_components,
    bolt_positions,
    model_version,
)


def prepare(spec_path: Path, output: Path) -> Path:
    spec_path = spec_path.resolve()
    spec = load_spec(spec_path)
    if part_family(spec) != "kerosene_cooler":
        raise ValueError("native entry currently supports kerosene_cooler")
    if run_loop(spec_path, output):
        raise ValueError("native input refused: CAD validation failed")
    from build123d import export_step, Location, Axis

    p = parameters(spec)
    positions = tube_positions(p)
    parts = build_components(spec)
    digest = hashlib.sha256(spec_path.read_bytes()).hexdigest()
    receipt_path = output / f"{spec_path.stem}.run.json"
    receipt = json.loads(receipt_path.read_text())
    if (
        receipt["status"] != "PASS"
        or receipt["spec_sha256"] != digest
        or receipt["source_sha256"] != source_fingerprint()
    ):
        raise ValueError("native input refused: missing/stale validation receipt")
    build_digest = hashlib.sha256(
        (digest + source_fingerprint()).encode()
        + Path(__file__).read_bytes()
        + (ROOT / "solidworks/csharp/Program.cs").read_bytes()
    ).hexdigest()
    folder = output / (spec_path.stem + "-sw-input") / build_digest[:12]
    folder.mkdir(parents=True, exist_ok=True)
    t = p["tube_sheet_thickness"]
    L = p["tube_length"]
    active = L - 2 * t
    ch = p["channel_length"]
    ro = p["shell_id"] / 2 + p["shell_wall"]
    fr = p["flange_od"] / 2
    ft = p["flange_thickness"]
    br = p["shell_id"] / 2 - p["baffle_clearance"]
    cut = round(0.55 * br / p["tube_pitch"]) * p["tube_pitch"]
    defs = {}
    instances = []

    def definition(key, kind, **kwargs):
        defs[key] = dict(key=key, kind=kind, **kwargs)

    definition(
        "tube",
        "ring",
        radius=p["tube_od"] / 2,
        bore=p["tube_od"] / 2 - p["tube_wall"],
        length=L,
    )
    definition(
        "shell",
        "ring",
        radius=ro,
        bore=p["shell_id"] / 2,
        length=active,
        radial_ports=[
            dict(axis="X", z=0.15 * active, sign=1),
            dict(axis="X", z=0.85 * active, sign=1),
        ],
    )
    definition(
        "tube_sheet",
        "plate",
        radius=fr,
        bore=0,
        length=t,
        holes=positions,
        hole_radius=(p["tube_od"] + p["hole_clearance"]) / 2,
    )
    definition(
        "baffle",
        "plate",
        radius=br,
        bore=0,
        length=p["baffle_thickness"],
        holes=positions,
        hole_radius=(p["tube_od"] + p["hole_clearance"]) / 2,
        cut_y=cut,
    )
    definition(
        "channel_front",
        "ring",
        radius=ro,
        bore=p["shell_id"] / 2,
        length=ch,
        radial_ports=[
            dict(axis="Y", z=ch / 2, sign=-1),
            dict(axis="Y", z=ch / 2, sign=1),
        ],
    )
    definition("channel_rear", "ring", radius=ro, bore=p["shell_id"] / 2, length=ch)
    definition("head", "plate", radius=ro, bore=0, length=p["cover_thickness"])
    definition("flange", "ring", radius=fr, bore=ro, length=ft)
    if bolt_positions(p):
        for key in ("flange", "tube_sheet"):
            defs[key]["bolt_holes"] = bolt_positions(p)
            defs[key]["bolt_hole_radius"] = p["flange_bolt_hole"] / 2
    definition(
        "divider",
        "rectangle",
        width=2
        * math.sqrt((p["shell_id"] / 2) ** 2 - (p["divider_thickness"] / 2) ** 2),
        height=p["divider_thickness"],
        length=ch,
    )
    byname = {s.label: s for s in parts}

    def place(name, key, x=0, y=0, z=0, angle=0):
        body = byname[name]
        instances.append(
            dict(
                name=name,
                key=key,
                x=x,
                y=y,
                z=z,
                angle=angle,
                volume_mm3=body.volume,
                bbox_mm=list(body.bounding_box().min) + list(body.bounding_box().max),
            )
        )
        if "reference_step" not in defs[key]:
            local = body.moved(Location((-x, -y, -z))).rotate(Axis.Z, -angle)
            target = folder / (key + ".step")
            export_step(local, target, timestamp="2026-11-17T00:00:00")
            defs[key]["reference_step"] = target.name
            defs[key]["volume_mm3"] = body.volume
            defs[key]["bbox_mm"] = list(local.bounding_box().min) + list(
                local.bounding_box().max
            )

    place("shell", "shell", z=t)
    for i, (x, y) in enumerate(positions):
        place(f"tube_{i:03}", "tube", x, y)
    place("tube_sheet_front", "tube_sheet")
    place("tube_sheet_rear", "tube_sheet", z=L - t)
    for i in range(p["baffle_count"]):
        place(
            f"baffle_{i:02}",
            "baffle",
            z=t
            + active * (i + 1) / (p["baffle_count"] + 1)
            - p["baffle_thickness"] / 2,
            angle=180 * (i % 2),
        )
    place("channel_front", "channel_front", z=-ch)
    place("channel_rear", "channel_rear", z=L)
    place("flat_head_front", "head", z=-ch - p["cover_thickness"])
    place("flat_head_rear", "head", z=L + ch)
    place("pass_divider", "divider", z=-ch)
    for i, z in enumerate((t, L - t - ft, -ft, L)):
        place(f"main_flange_{i}", "flange", z=z)
    for name in byname:
        if "nozzle" in name or "saddle" in name:
            definition(name, "imported_auxiliary")
            place(name, name)
    for d in defs.values():
        d["reference_sha256"] = hashlib.sha256(
            (folder / d["reference_step"]).read_bytes()
        ).hexdigest()
    bundle = dict(
        schema=2,
        model_version=model_version(p),
        build_sha256=build_digest,
        source_sha256=source_fingerprint(),
        spec_sha256=digest,
        unit="mm",
        status="geometry validated; SolidWorks 未实测",
        parameters=p,
        native_parts=list(defs.values()),
        instances=instances,
    )
    path = folder / "build.json"
    (folder / "validation.json").write_bytes(receipt_path.read_bytes())
    bundle["validation_sha256"] = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
    path.write_text(
        json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs")
    args = parser.parse_args()
    try:
        print(prepare(args.spec, args.output))
    except (ValueError, OSError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
