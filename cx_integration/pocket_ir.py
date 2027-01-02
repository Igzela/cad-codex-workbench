"""Add one local blind pocket to an M1 plate. Dimensions are in millimetres."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from .cad_ir import (
    BuildCache, BuildResult, FeatureOpNode, InputRef, OperationGraph, ParamNode,
    bind_plan, execute_plan,
)
from .core import Build123dOCPBackend
from .plate_ir import _fields, _number, _positive, _unique_fields, build_plate, plate_graph


def _rectangle(p, profile, holes):
    _fields(p, "kind", "side", "depth", "bounds")
    if not isinstance(p["bounds"], list) or len(p["bounds"]) != 4:
        raise ValueError("Expected bounds [xmin, ymin, xmax, ymax]")
    a, b, c, d = map(_number, p["bounds"])
    if a >= c or b >= d:
        raise ValueError("Reversed or empty rectangle")
    x_max, y_max = max(abs(a), abs(c)), max(abs(b), abs(d))
    if "diameter" in profile:
        inside = math.hypot(x_max, y_max) < profile["diameter"] / 2
    else:
        inside = x_max < profile["width"] / 2 and y_max < profile["height"] / 2
    if not inside:
        raise ValueError("Pocket must be strictly inside plate")
    for x, y, diameter in holes:
        if math.hypot(max(a - x, 0, x - c), max(b - y, 0, y - d)) <= diameter / 2:
            raise ValueError("Hole intersects rectangle")
    return {"bounds": (a, b, c, d)}


def _ring_tee(p, profile, holes):
    _fields(p, "kind", "side", "depth", "inner", "outer", "half_width", "branch")
    inner, outer, w = (_positive(p[k]) for k in ("inner", "outer", "half_width"))
    limit = (profile["diameter"] if "diameter" in profile
             else min(profile["width"], profile["height"])) / 2
    if not w * math.sqrt(2) < inner < outer < limit or p["branch"] not in ("+x", "-x"):
        raise ValueError("Invalid ring_tee dimensions or branch")
    sign = 1 if p["branch"] == "+x" else -1
    for x, y, diameter in holes:
        distance, radius = math.hypot(x, y), diameter / 2
        if distance - radius > outer:
            continue
        # A hole inside the ring must lie wholly in one uncut island.
        if (distance + radius >= inner or abs(x) <= w + radius
                or (sign * x > 0 and abs(y) <= w + radius)):
            raise ValueError("Hole intersects ring or tee")
    return {"inner": inner, "outer": outer, "half_width": w, "branch": p["branch"]}


def pocket_graph(job: dict) -> OperationGraph:
    _fields(job, "units", "frame", "profile", "thickness", "holes", "pocket")
    plate = plate_graph({k: v for k, v in job.items() if k != "pocket"})
    p = job["pocket"]
    if not isinstance(p, dict) or p.get("kind") not in ("rectangle", "ring_tee"):
        raise ValueError("Unknown pocket kind")
    validator = _rectangle if p["kind"] == "rectangle" else _ring_tee
    params = validator(p, job["profile"], job["holes"])
    depth = _positive(p["depth"])
    if depth >= job["thickness"] or p["side"] not in ("bottom", "top"):
        raise ValueError("Expected a blind pocket from top or bottom")
    op = FeatureOpNode(
        "pocket", "plate.blind_pocket", inputs=(InputRef("solid", role="stock"),),
        frame=plate.ops[-1].frame,
        param_bindings=(("depth", "depth"), ("thickness", "thickness")),
        literal_params=(("side", p["side"]), ("kind", p["kind"]), *params.items()),
    )
    return OperationGraph(
        "pocket", plate.params + (ParamNode("depth", "var", depth),),
        plate.ops + (op,), ("pocket",),
    )


def _local_tool(b, p):
    depth = p["depth"]
    z = 0 if p["side"] == "bottom" else p["thickness"] - depth

    def box(x, y, width, height):
        return b.Solid.make_box(width, height, depth, b.Plane(origin=(x, y, z)))

    if p["kind"] == "rectangle":
        x, y, u, v = p["bounds"]
        return box(x, y, u - x, v - y), (u - x) * (v - y)

    # Complement construction clips both overlapping bars to the outer disk.
    r, outer, w = p["inner"], p["outer"], p["half_width"]
    plane = b.Plane(origin=(0, 0, z))
    disk = b.Solid.make_cylinder(outer, depth, plane)
    core = b.Solid.make_cylinder(r, depth, plane)
    stem = box(-w, -outer, 2 * w, 2 * outer)
    arm = box(0 if p["branch"] == "+x" else -outer, -w, outer, 2 * w)
    islands = core.cut(stem, arm).solids()
    if len(islands) != 3:
        raise ValueError("Invalid tee island count")
    # Ring plus 1.5 circular strips less the common half-square.
    strip = 2 * (w * math.sqrt(r*r - w*w) + r*r * math.asin(w / r))
    area = math.pi * (outer**2 - r**2) + 1.5 * strip - 2 * w**2
    return disk.cut(*islands), area


def build_pocket(job: dict, cache: BuildCache | None = None) -> BuildResult:
    graph = pocket_graph(job)
    import OCP

    # M1 owns its executor. Materialize its prefix in the shared cache, then
    # let the full graph consume those exact nodes via their content keys.
    if cache is None:
        cache = BuildCache()
    stock = build_plate({k: v for k, v in job.items() if k != "pocket"}, cache)
    if not stock.ok:
        return stock
    backend = Build123dOCPBackend()
    plan = bind_plan(graph, backend.backend_id, f"{backend.backend_version}/OCP-{OCP.__version__}")

    def execute(op, args, upstreams):
        if op.op_kind != "plate.blind_pocket":
            raise ValueError("Plate cache prefix mismatch")
        (base,) = upstreams
        f = op.frame
        plane = backend.b3d.Plane(origin=f.origin, x_dir=f.x_axis, z_dir=f.z_axis)
        tool, area = _local_tool(backend.b3d, args)
        result = base.cut(plane.from_local_coords(tool))
        if len(result.solids()) != 1:
            raise ValueError("Expected exactly one solid")
        removed = base.volume - result.volume
        if removed <= 0 or not math.isclose(removed, area * args["depth"], rel_tol=1e-7):
            raise ValueError("Unexpected pocket volume")
        return result, backend.compute_metrics(result)

    result = execute_plan(graph, plan, backend, cache=cache, custom_executor=execute)
    # Count each prefix operation once, using the first pass's real outcome.
    result.cache_hits = stock.cache_hits + [k for k in result.cache_hits if k == "pocket"]
    result.rebuilt_nodes = stock.rebuilt_nodes + result.rebuilt_nodes
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() not in (".step", ".stp") or args.output.exists():
            raise ValueError("Expected a new .step or .stp output path")
        job = json.loads(args.job.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
        result = build_pocket(job)
        if not result.ok:
            raise ValueError(f"{result.failed_node}: {result.error}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as tmp:
            staged = Path(tmp) / "pocket.step"
            if not Build123dOCPBackend().b3d.export_step(result.outputs["pocket"], staged):
                raise ValueError("STEP export failed")
            args.output.hardlink_to(staged)
        print(json.dumps({"plan_digest": result.plan_digest, "output": str(args.output)}))
    except (ValueError, OverflowError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
