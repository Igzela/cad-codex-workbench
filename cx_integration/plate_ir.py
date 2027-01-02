"""Compile a millimetre plate job into a local perforated face and a placed prism.

Run with python -m cx_integration.plate_ir JOB.json OUT.step.
The origin is the centre of the bottom profile. Local Y is Z cross X.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .cad_ir import (
    BuildCache, BuildResult, FeatureOpNode, InputRef, OperationGraph, ParamNode,
    bind_plan, execute_plan,
)
from .core import Build123dOCPBackend, Frame3D


def _fields(obj, *names):
    if not isinstance(obj, dict) or set(obj) != set(names):
        raise ValueError(f"Expected exactly these fields: {names}")


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return float(value)


def _positive(value):
    value = _number(value)
    if value <= 0:
        raise ValueError("Dimensions must be positive")
    return value


def _triple(values):
    if not isinstance(values, list) or len(values) != 3:
        raise ValueError("Expected an array of three numbers")
    return tuple(map(_number, values))


def _frame(data):
    _fields(data, "origin", "x", "z")
    x, z = _triple(data["x"]), _triple(data["z"])
    if (abs(math.hypot(*x) - 1) > 1e-9 or abs(math.hypot(*z) - 1) > 1e-9
            or abs(sum(a * b for a, b in zip(x, z))) > 1e-9):
        raise ValueError("Frame x and z must be orthonormal")
    y = (z[1]*x[2] - z[2]*x[1], z[2]*x[0] - z[0]*x[2], z[0]*x[1] - z[1]*x[0])
    return Frame3D(_triple(data["origin"]), x, y, z, name="plate")


def _holes(rows, profile):
    if not isinstance(rows, list):
        raise ValueError("holes must be an array")
    holes = sorted(map(_triple, rows))
    max_radius = max((d / 2 for _, _, d in holes), default=0)
    # Sweep in local X. Tangencies create zero-width material and are rejected.
    active = []
    for x, y, d in holes:
        r = _positive(d) / 2
        if "diameter" in profile:
            clearance = profile["diameter"] / 2 - math.hypot(x, y)
        else:
            clearance = min(profile["width"] / 2 - abs(x), profile["height"] / 2 - abs(y))
        if r >= clearance:
            raise ValueError(f"Hole touches or crosses profile at {(x, y)}")
        active = [(u, v, s) for u, v, s in active if u + s >= x - max_radius]
        if any(math.hypot(x - u, y - v) <= r + s for u, v, s in active):
            raise ValueError(f"Holes touch or overlap at {(x, y)}")
        active.append((x, y, r))
    return tuple(holes)


def plate_graph(job: dict[str, Any]) -> OperationGraph:
    """Validate the closed job schema before looking up any cache entry."""
    _fields(job, "units", "frame", "profile", "thickness", "holes")
    if job["units"] != "mm":
        raise ValueError("Only mm is supported")
    frame = _frame(job["frame"])
    profile = job["profile"]
    if isinstance(profile, dict) and "diameter" in profile:
        _fields(profile, "diameter")
    else:
        _fields(profile, "width", "height")
    dims = {k: _positive(v) for k, v in sorted(profile.items())}
    holes = _holes(job["holes"], dims)
    params = tuple(ParamNode(k, "var", v) for k, v in dims.items())
    face = FeatureOpNode(
        "profile", "plate.perforated_face", category="profile",
        param_bindings=tuple((k, k) for k in dims), literal_params=(("holes", holes),),
    )
    solid = FeatureOpNode(
        "solid", "plate.placed_extrusion", inputs=(InputRef("profile", role="face"),),
        param_bindings=(("thickness", "thickness"),), frame=frame,
    )
    return OperationGraph(
        "plate", params + (ParamNode("thickness", "var", _positive(job["thickness"])),),
        (face, solid), ("solid",),
    )


def build_plate(job: dict[str, Any], cache: BuildCache | None = None) -> BuildResult:
    graph = plate_graph(job)
    import OCP

    backend = Build123dOCPBackend()
    b = backend.b3d
    plan = bind_plan(graph, backend.backend_id, f"{backend.backend_version}/OCP-{OCP.__version__}")

    def execute(op, args, upstreams):
        if op.op_kind == "plate.perforated_face":
            if "diameter" in args:
                outer = b.Wire.make_circle(args["diameter"] / 2)
            else:
                outer = b.Wire.make_rect(args["width"], args["height"])
            inner = [
                b.Wire.make_circle(d / 2, b.Plane(origin=(x, y, 0)))
                for x, y, d in args["holes"]
            ]
            shape = b.Face(outer, inner)
            if len(shape.inner_wires()) != len(inner):
                raise ValueError("Incomplete profile")
        elif op.op_kind == "plate.placed_extrusion":
            (face,) = upstreams
            f = op.frame
            local = b.Solid.extrude(face, (0, 0, args["thickness"]))
            shape = b.Plane(origin=f.origin, x_dir=f.x_axis, z_dir=f.z_axis).from_local_coords(local)
            if not math.isclose(shape.volume, face.area * args["thickness"], rel_tol=1e-8):
                raise ValueError("Invalid extruded volume")
        else:
            raise ValueError(f"Unsupported plate operation {op.op_kind}")
        return shape, backend.compute_metrics(shape)

    return execute_plan(graph, plan, backend, cache=cache, custom_executor=execute)


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate field {key}")
        result[key] = value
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
        result = build_plate(job)
        if not result.ok:
            raise ValueError(f"{result.failed_node}: {result.error}")
        backend = Build123dOCPBackend()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Publish only the completed artifact and never replace an existing file.
        with TemporaryDirectory(dir=args.output.parent) as tmp:
            staged = Path(tmp) / "plate.step"
            if not backend.b3d.export_step(result.outputs["solid"], staged):
                raise ValueError("STEP export failed")
            args.output.hardlink_to(staged)
        print(json.dumps({"plan_digest": result.plan_digest, "output": str(args.output)}))
    except (ValueError, OverflowError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
