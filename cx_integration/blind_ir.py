"""Add a single bank of flat-bottom blind bores to a pocketed plate."""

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
from .plate_ir import _fields, _holes, _positive, _unique_fields
from .pocket_ir import _rectangle, _ring_tee, build_pocket, pocket_graph


def blind_graph(job: dict) -> OperationGraph:
    """Check cylindrical envelopes in the plate frame before any cache lookup."""
    _fields(job, "units", "frame", "profile", "thickness", "holes", "pocket", "blind")
    stock = pocket_graph({k: v for k, v in job.items() if k != "blind"})
    bank = job["blind"]
    _fields(bank, "side", "depth", "holes")
    side, depth = bank["side"], _positive(bank["depth"])
    if side not in ("top", "bottom") or depth >= job["thickness"]:
        raise ValueError("Expected a non-through depth from top or bottom")

    profile = job["profile"]
    holes = _holes(bank["holes"], profile)
    if not holes:
        raise ValueError("Expected at least one blind bore")
    # Through holes span every possible blind depth. Check the combined set
    # without changing the through-hole list or its upstream cache key.
    _holes(job["holes"] + bank["holes"], profile)
    pocket = job["pocket"]
    if side == pocket["side"] or depth + pocket["depth"] >= job["thickness"]:
        # Axial intervals touch or overlap, so footprints must be disjoint.
        check = _rectangle if pocket["kind"] == "rectangle" else _ring_tee
        check(pocket, profile, holes)

    op = FeatureOpNode(
        "blind", "plate.blind_bores", inputs=(InputRef("pocket", role="stock"),),
        frame=stock.ops[-1].frame,
        param_bindings=(("depth", "blind_depth"), ("thickness", "thickness")),
        literal_params=(("side", side), ("holes", holes)),
    )
    return OperationGraph(
        "blind", stock.params + (ParamNode("blind_depth", "var", depth),),
        stock.ops + (op,), ("blind",),
    )


def build_blind(job: dict, cache: BuildCache | None = None) -> BuildResult:
    graph = blind_graph(job)
    import OCP

    if cache is None:
        cache = BuildCache()
    stock = build_pocket({k: v for k, v in job.items() if k != "blind"}, cache)
    if not stock.ok:
        return stock
    backend = Build123dOCPBackend()
    b = backend.b3d
    plan = bind_plan(graph, backend.backend_id, f"{backend.backend_version}/OCP-{OCP.__version__}")

    def execute(op, args, upstreams):
        if op.op_kind != "plate.blind_bores":
            raise ValueError("Pocket cache prefix mismatch")
        (base,) = upstreams
        f = op.frame
        plane = b.Plane(origin=f.origin, x_dir=f.x_axis, z_dir=f.z_axis)
        depth = args["depth"]
        z = 0 if args["side"] == "bottom" else args["thickness"] - depth
        tools = [
            plane.from_local_coords(b.Solid.make_cylinder(d / 2, depth, b.Plane(origin=(x, y, z))))
            for x, y, d in args["holes"]
        ]
        result = base.cut(*tools)
        if len(result.solids()) != 1:
            raise ValueError("Expected exactly one solid")
        removed = base.volume - result.volume
        expected = math.pi * depth * math.fsum((d / 2)**2 for _, _, d in args["holes"])
        if removed <= 0 or not math.isclose(removed, expected, rel_tol=1e-7):
            raise ValueError("Unexpected blind bore volume")
        return result, backend.compute_metrics(result)

    result = execute_plan(graph, plan, backend, cache=cache, custom_executor=execute)
    # Report prefix hits only on their first visit, as in the pocket executor.
    result.cache_hits = stock.cache_hits + [k for k in result.cache_hits if k == "blind"]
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
        result = build_blind(job)
        if not result.ok:
            raise ValueError(f"{result.failed_node}: {result.error}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as tmp:
            staged = Path(tmp) / "blind.step"
            if not Build123dOCPBackend().b3d.export_step(result.outputs["blind"], staged):
                raise ValueError("STEP export failed")
            args.output.hardlink_to(staged)
        print(json.dumps({"plan_digest": result.plan_digest, "output": str(args.output)}))
    except (ValueError, OverflowError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
