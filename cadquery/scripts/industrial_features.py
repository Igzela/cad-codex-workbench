"""Optional mm features on an existing enclosure base, in its unchanged frame."""
import argparse
import math
from pathlib import Path
import tempfile

import yaml
from build123d import Box, Cylinder, Pos, export_step, extrude

from cadquery.scripts.enclosure import build_enclosure, _placed_profile
from cadquery.scripts.solids import single_solid
from validators.common.spec_loader import load_spec, part_family


def build(spec, features):
    if part_family(spec) != "enclosure" or features.get("unit") != "mm":
        raise ValueError("expected an enclosure and mm feature dimensions")
    allowed = {"unit", "ip_rating", "gasket_groove", "heatsink_fins",
               "panel_cutout", "terminal_cover", "wall_mount_brackets"}
    if set(features) - allowed:
        raise ValueError("unsupported feature")
    if "terminal_cover" in features and "panel_cutout" not in features:
        raise ValueError("terminal cover requires a panel opening")

    def read(key, fields):
        data = features[key]
        names = fields.split()
        if not isinstance(data, dict) or set(data) != set(names):
            raise ValueError(f"{key} requires {fields}")
        values = [data[name] for name in names]
        if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in values):
            raise ValueError(f"invalid {key} dimensions")
        return values

    e = spec["enclosure"]
    w, h, z, t, r = (e[k] for k in ("outer_width", "outer_height", "outer_depth",
                                   "wall_thickness", "corner_radius"))
    base = build_enclosure(spec)
    glands = spec["cable_gland_holes"]
    groove = 0
    if "gasket_groove" in features:
        width, groove = read("gasket_groove", "width depth")
        if width >= t or groove >= min(t, z-t) or any(
                hole["z"] + hole["diameter"]/2 >= z-groove for hole in glands):
            raise ValueError("groove breaks through a wall or port")

        def rim(inset):
            return _placed_profile(w-2*inset, h-2*inset, r-inset, w/2, h/2)

        ring = rim((t-width)/2) - rim((t+width)/2)
        base -= Pos(0, 0, z-groove) * extrude(ring, amount=groove+1)
    if "heatsink_fins" in features:
        n, pitch, thick, extension, length = read(
            "heatsink_fins", "count pitch thickness projection height")
        if (type(n) is not int or thick >= pitch or length >= z or
                (n-1)*pitch+thick >= w-2*r):
            raise ValueError("invalid rear fin array")
        for i in range(n):
            x = w/2 + (i-(n-1)/2)*pitch
            for hole in glands:
                if hole["side"] == "back" and abs(hole["center"][0]-x) <= (hole["diameter"]+thick)/2:
                    raise ValueError("fin blocks rear port")
            base += Pos(x, h+extension/2, z/2) * Box(thick, extension, length)
    if "panel_cutout" in features:
        x, level, width, height = read("panel_cutout", "center_x center_z width height")
        if (min(x, w-x) <= r+width/2 or level-height/2 <= t or
                level+height/2 >= z-groove):
            raise ValueError("panel opening breaks out")
        for hole in glands:
            if hole["side"] == "front" and abs(hole["center"][0]-x) <= (hole["diameter"]+width)/2:
                raise ValueError("front port conflicts with opening")
        base -= Pos(x, t/2, level) * Box(width, t, height)
        if "terminal_cover" in features:
            lip, reach, gauge = read("terminal_cover", "overhang projection thickness")
            if min(x, w-x) <= r+width/2+lip or level+height/2+gauge >= z-groove:
                raise ValueError("cover exceeds flat face")
            if any(hole["side"] == "front" and abs(hole["center"][0]-x) <=
                   (hole["diameter"]+width)/2+lip for hole in glands):
                raise ValueError("cover conflicts with front port")
            base += Pos(x, -reach/2, level+(height+gauge)/2) * Box(width+2*lip, reach, gauge)
    if "wall_mount_brackets" in features:
        width, span, thick, bore = read("wall_mount_brackets", "width span thickness bore")
        if bore >= min(span, width) or span >= h-2*r or thick > t:
            raise ValueError("invalid mount dimensions")
        for x in (-width/2, w+width/2):
            center = Pos(x, h/2, thick/2)
            base += center * Box(width, span, thick) - center * Cylinder(bore/2, thick+2)
    return single_solid(base, "industrial enclosure")


def generate(spec_path, features_path, output):
    from validators.industrial_features import inspect
    spec = load_spec(spec_path)
    options = yaml.safe_load(features_path.read_text(encoding="utf-8"))
    part = build(spec, options)
    if output.suffix.lower() not in (".step", ".stp"):
        raise ValueError("expected STEP output")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        trial = Path(tmp) / "trial.step"
        if not export_step(part, trial):
            raise RuntimeError("STEP write failed")
        report = inspect(spec, options, trial)
        if report["issues"]:
            raise ValueError(report["issues"])
        output.hardlink_to(trial)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("features", type=Path)
    parser.add_argument("--output", type=Path, default=Path("outputs/industrial.step"))
    args = parser.parse_args()
    print(generate(args.spec, args.features, args.output))
