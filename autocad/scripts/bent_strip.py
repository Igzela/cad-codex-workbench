"""Develop a constant-width strip with parallel, signed bends."""
import argparse
import math
import tempfile
from pathlib import Path

import ezdxf
import yaml


def develop(*, unit, thickness, inside_radius, k_factor, width, outside_legs, flat_holes=(),
            bend_degrees=None, flat_slots=(), margin=0):
    if unit != "mm" or not isinstance(outside_legs, list) or len(outside_legs) < 2:
        raise ValueError("expected mm and two or more outside leg lengths")
    angles = [90] * (len(outside_legs)-1) if bend_degrees is None else bend_degrees
    if len(angles) != len(outside_legs)-1:
        raise ValueError("one signed rotation per bend required")
    values = [margin, *angles, *(v for slot in flat_slots for v in slot), thickness, inside_radius, k_factor, width, *outside_legs,
              *(v for hole in flat_holes for v in hole)]
    if any(type(v) not in (float, int) or not math.isfinite(v) for v in values):
        raise ValueError("finite numbers required")
    if min(width, thickness) <= 0 or inside_radius < 0 or not 0 <= k_factor <= 1:
        raise ValueError("invalid stock or K factor")
    if margin < 0 or any(not 0 < abs(a) < 180 for a in angles):
        raise ValueError("invalid margin or bend angle")
    neutral = inside_radius + k_factor * thickness
    if neutral <= 0:
        raise ValueError("zero bend allowance")
    radians = [math.radians(abs(a)) for a in angles]
    allowances = [a * neutral for a in radians]
    offsets = [(inside_radius + thickness) * math.tan(a/2) for a in radians]
    bends = []
    length = 0
    for i, leg in enumerate(outside_legs):
        length += leg
        straight = leg - (offsets[i-1] if i else 0) - (offsets[i] if i < len(angles) else 0)
        if straight <= 0:
            raise ValueError("no straight material between bend tangents")
        if i < len(angles):
            length -= offsets[i]
            bends.append(length + allowances[i]/2)
            length += allowances[i] - offsets[i]
    if not math.isfinite(length):
        raise ValueError("invalid flat length")
    # Model each horizontal obround as a closed interval swept by a disk.
    cuts = []
    for x, y, span, diameter in [*((x, y, d, d) for x, y, d in flat_holes), *flat_slots]:
        radius = diameter/2
        if span < diameter or radius <= 0:
            raise ValueError("invalid cut size")
        left, right = x-(span-diameter)/2, x+(span-diameter)/2
        if min(left, length-right, y, width-y) <= radius + margin:
            raise ValueError("edge breakout or insufficient margin")
        for b, ba in zip(bends, allowances):
            if max(left-b, b-right) <= radius + ba/2 + margin:
                raise ValueError("cut in bend zone")
        for lo, hi, v, r in cuts:
            if math.hypot(max(0, left-hi, lo-right), y-v) <= radius+r+margin:
                raise ValueError("cuts touch or overlap")
        cuts.append((left, right, y, radius))
    if any(span == d for _, _, span, d in flat_slots):
        raise ValueError("use flat_holes for round cuts")
    ba, setback = math.pi/2 * neutral, inside_radius+thickness
    return dict(ba_90=ba, ossb_90=setback, bd_90=2*setback-ba, length=length,
                angles=angles, allowances=allowances, offsets=offsets, slots=flat_slots,
                bends=bends, width=width, holes=flat_holes)


def generate(spec_path, output):
    from validators.bent_strip import validate
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    data = develop(**spec)
    doc = ezdxf.new("R2010", setup=True, units=ezdxf.units.MM)
    for layer in ("CUT_OUTER", "CUT_HOLES", "BEND_LINE", "ANNOTATION"):
        doc.layers.add(layer, linetype="DASHED" if layer == "BEND_LINE" else "CONTINUOUS")
    m = doc.modelspace()
    x, y = data["length"], data["width"]
    m.add_lwpolyline([(0, 0), (x, 0), (x, y), (0, y)], close=True,
                     dxfattribs={"layer": "CUT_OUTER"})
    for u, v, d in data["holes"]:
        m.add_circle((u, v), d/2, dxfattribs={"layer": "CUT_HOLES"})
    for u, v, span, d in data["slots"]:
        r, half = d/2, (span-d)/2
        m.add_lwpolyline([(u-half, v-r, 0), (u+half, v-r, 1),
                          (u+half, v+r, 0), (u-half, v+r, 1)],
                         format="xyb", close=True, dxfattribs={"layer": "CUT_HOLES"})
    for b, angle in zip(data["bends"], data["angles"]):
        m.add_line((b, 0), (b, y), dxfattribs={"layer": "BEND_LINE"})
        m.add_text(f"{angle:+g} deg", height=2, dxfattribs={"layer": "ANNOTATION"}).set_placement((b, y+2))
    if output.suffix.lower() != ".dxf":
        raise ValueError("expected .dxf output")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        trial = Path(tmp) / "trial.dxf"
        doc.saveas(trial)
        validate(trial, spec)
        output.hardlink_to(trial)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--output", type=Path, default=Path("outputs/strip.dxf"))
    args = parser.parse_args()
    print(generate(args.spec, args.output))
