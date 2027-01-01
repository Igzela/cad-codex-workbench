"""Module 01: cad_ir — Executable Parametric IR, Deterministic DAG & Incremental Cache.

Inherits CX02 operation_graph concepts with clean-room extensions:
- Dual DAG separation: ParamNode DAG + FeatureOpNode DAG
- Deterministic topological sort via stdlib graphlib + smallest-ready min-heap
- Full content-addressed SHA-256 cache key (ordered inputs for non-commutative Booleans)
- Target slicing (backward closure from requested leaf_ids)
- Transactional staging cache (failed builds never poison valid cache entries)
- Incremental vs Full rebuild equivalence verifier
- CASE 05 circular-plate topology invalidation benchmark builder
"""

from __future__ import annotations

from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
import heapq
import math
from typing import Any, Callable, Literal, Mapping, Sequence

from .core import (
    Frame3D,
    FreeCADOCCTBackend,
    GeometryMetrics,
    canonical_float,
    sha256_canonical,
)

SCHEMA_VERSION = "cx_cad_ir/1.0"
UnitSymbol = Literal["mm", "in", "deg", "rad", "count", "unitless"]
OpCategory = Literal[
    "param", "profile", "primitive", "feature", "boolean", "pattern", "detail", "select", "transform"
]


class CadIrError(ValueError):
    """Base error for cad_ir validation and execution."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message
        self.details = details or {}


class CadIrCycleError(CadIrError):
    pass


class CadIrParamError(CadIrError):
    pass


class CadIrExecutionError(CadIrError):
    pass


@dataclass(frozen=True)
class ParamNode:
    param_id: str
    kind: Literal["const", "var", "expr"]
    value: float | int | bool | str | None = None
    unit: UnitSymbol = "mm"
    expr_op: str | None = None
    deps: tuple[str, ...] = ()
    domain_min: float | None = None
    domain_max: float | None = None
    integer_only: bool = False
    version: str = "1.0"

    def to_dict(self) -> dict[str, Any]:
        return {
            "param_id": self.param_id,
            "kind": self.kind,
            "value": self.value,
            "unit": self.unit,
            "expr_op": self.expr_op,
            "deps": list(self.deps),
            "domain_min": self.domain_min,
            "domain_max": self.domain_max,
            "integer_only": self.integer_only,
            "version": self.version,
        }


@dataclass(frozen=True)
class InputRef:
    node_id: str
    output_slot: int = 0
    role: str = "input"

    def to_dict(self) -> dict[str, Any]:
        return {"node_id": self.node_id, "output_slot": self.output_slot, "role": self.role}


@dataclass(frozen=True)
class SelectorSpec:
    kind: Literal["EDGE", "FACE", "WIRE", "VERTEX", "SOLID"]
    strategy: Literal["geo_signature", "semantic_tag", "query"]
    predicate: tuple[tuple[str, Any], ...] = ()
    expected_cardinality: int | None = None
    signature_tol: float = 1e-4

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "strategy": self.strategy,
            "predicate": [[k, v] for k, v in sorted(self.predicate)],
            "expected_cardinality": self.expected_cardinality,
            "signature_tol": self.signature_tol,
        }


@dataclass(frozen=True)
class FeatureOpNode:
    node_id: str
    op_kind: str
    op_version: str = "1.0"
    category: OpCategory = "feature"
    inputs: tuple[InputRef, ...] = ()
    param_bindings: tuple[tuple[str, str], ...] = ()
    literal_params: tuple[tuple[str, Any], ...] = ()
    selectors: tuple[SelectorSpec, ...] = ()
    frame: Frame3D = field(default_factory=Frame3D)
    units: UnitSymbol = "mm"
    non_commutative: bool = False
    tags: tuple[str, ...] = ()
    input_order_index: int = 0


@dataclass(frozen=True)
class OperationGraph:
    graph_id: str
    params: tuple[ParamNode, ...]
    ops: tuple[FeatureOpNode, ...]
    leaf_ids: tuple[str, ...]
    schema_version: str = SCHEMA_VERSION
    units: UnitSymbol = "mm"
    metadata: tuple[tuple[str, Any], ...] = ()


@dataclass(frozen=True)
class BoundPlan:
    graph_id: str
    schema_version: str
    backend_id: str
    backend_version: str
    target_slice: tuple[str, ...]
    param_order: tuple[str, ...]
    resolved_params: tuple[tuple[str, float | int | bool | str], ...]
    op_order: tuple[str, ...]
    cache_keys: tuple[tuple[str, str], ...]
    plan_digest: str

    def param_dict(self) -> dict[str, float | int | bool | str]:
        return dict(self.resolved_params)

    def cache_key_dict(self) -> dict[str, str]:
        return dict(self.cache_keys)


@dataclass
class BuildResult:
    plan_digest: str
    outputs: dict[str, Any]
    metrics: dict[str, GeometryMetrics]
    cache_hits: list[str]
    rebuilt_nodes: list[str]
    failed_node: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.failed_node is None and self.error is None


def deterministic_topo_sort(
    node_ids: Sequence[str],
    deps_map: Mapping[str, Sequence[str]],
    input_order: Mapping[str, int],
) -> tuple[str, ...]:
    """Deterministic topological sort: stdlib graphlib cycle check + smallest-ready heap."""
    sorter: TopologicalSorter[str] = TopologicalSorter()
    for nid in node_ids:
        sorter.add(nid, *deps_map.get(nid, ()))
    try:
        sorter.prepare()
    except CycleError as exc:
        raise CadIrCycleError("CYCLE_DETECTED", f"Cyclic dependency: {exc.args[1]}", {"cycle": list(exc.args[1])}) from exc

    ready_heap: list[tuple[int, str]] = []
    for nid in sorter.get_ready():
        heapq.heappush(ready_heap, (input_order.get(nid, 0), nid))

    order: list[str] = []
    while ready_heap:
        _, nid = heapq.heappop(ready_heap)
        order.append(nid)
        sorter.done(nid)
        for nxt in sorter.get_ready():
            heapq.heappush(ready_heap, (input_order.get(nxt, 0), nxt))
    return tuple(order)


def _eval_expr(op: str, args: Sequence[float | int]) -> float:
    if op == "add":
        return float(sum(args))
    if op == "sub":
        return float(args[0]) - float(args[1])
    if op == "mul":
        acc = 1.0
        for a in args:
            acc *= float(a)
        return acc
    if op == "div":
        denom = float(args[1])
        if denom == 0.0:
            raise CadIrParamError("NON_FINITE_PARAM", "Division by zero in param expression")
        return float(args[0]) / denom
    if op == "neg":
        return -float(args[0])
    if op == "abs":
        return abs(float(args[0]))
    if op == "sqrt":
        x = float(args[0])
        if x < 0.0:
            raise CadIrParamError("NON_FINITE_PARAM", f"sqrt of negative value {x}")
        return math.sqrt(x)
    if op == "pow":
        return math.pow(float(args[0]), float(args[1]))
    if op == "sin":
        return math.sin(math.radians(float(args[0])))
    if op == "cos":
        return math.cos(math.radians(float(args[0])))
    raise CadIrParamError("UNKNOWN_EXPR_OP", f"Unsupported expression operator: {op}")


def eval_params(
    params: Sequence[ParamNode],
    overrides: Mapping[str, float | int | bool | str] | None = None,
) -> tuple[tuple[str, ...], dict[str, float | int | bool | str]]:
    """Evaluate ParamNode DAG in deterministic topological order with strict validation."""
    overrides = overrides or {}
    by_id: dict[str, ParamNode] = {}
    order_idx: dict[str, int] = {}
    for idx, p in enumerate(params):
        if p.param_id in by_id:
            raise CadIrParamError("DUPLICATE_PARAM", f"Duplicate param_id: {p.param_id}")
        by_id[p.param_id] = p
        order_idx[p.param_id] = idx

    for p in params:
        for d in p.deps:
            if d not in by_id:
                raise CadIrParamError("MISSING_PARAM_DEP", f"Param {p.param_id} depends on unknown {d}")

    topo = deterministic_topo_sort(
        list(by_id.keys()),
        {pid: p.deps for pid, p in by_id.items()},
        order_idx,
    )

    resolved: dict[str, float | int | bool | str] = {}
    for pid in topo:
        node = by_id[pid]
        if pid in overrides:
            if node.kind == "const":
                raise CadIrParamError("CONST_OVERRIDE", f"Cannot override const param {pid}")
            val: Any = overrides[pid]
        elif node.kind in ("const", "var"):
            val = node.value
        elif node.kind == "expr":
            if not node.expr_op:
                raise CadIrParamError("MISSING_EXPR_OP", f"Expr param {pid} missing expr_op")
            dep_vals = [resolved[d] for d in node.deps]
            val = _eval_expr(node.expr_op, dep_vals)  # type: ignore[arg-type]
        else:
            raise CadIrParamError("INVALID_PARAM_KIND", f"Unknown kind {node.kind}")

        if val is None:
            raise CadIrParamError("MISSING_VALUE", f"Param {pid} resolved to None")

        if isinstance(val, bool):
            if node.unit not in ("unitless",):
                raise CadIrParamError("BOOL_NUMERIC_ERROR", f"Boolean not allowed for {pid}")
        elif isinstance(val, (int, float)):
            try:
                val = canonical_float(val)
            except ValueError as exc:
                raise CadIrParamError("NON_FINITE_PARAM", f"Param {pid}: {exc}") from exc
            if node.unit == "in":
                val = canonical_float(float(val) * 25.4)
            if node.integer_only:
                if isinstance(val, float) and not val.is_integer():
                    raise CadIrParamError("INTEGER_VIOLATION", f"Param {pid} must be integer, got {val}")
                val = int(val)
            if node.domain_min is not None and float(val) < node.domain_min:
                raise CadIrParamError(
                    "DOMAIN_VIOLATION",
                    f"Param {pid}={val} < min {node.domain_min}",
                    {"param_id": pid, "value": val, "min": node.domain_min},
                )
            if node.domain_max is not None and float(val) > node.domain_max:
                raise CadIrParamError(
                    "DOMAIN_VIOLATION",
                    f"Param {pid}={val} > max {node.domain_max}",
                    {"param_id": pid, "value": val, "max": node.domain_max},
                )
        resolved[pid] = val

    return topo, resolved


def slice_targets(graph: OperationGraph, target_leaves: Sequence[str] | None = None) -> tuple[str, ...]:
    """Compute backward closure of op_ids reachable from target_leaves."""
    ops_by_id = {op.node_id: op for op in graph.ops}
    targets = tuple(target_leaves) if target_leaves is not None else graph.leaf_ids
    if not targets:
        raise CadIrError("EMPTY_TARGETS", "target_leaves cannot be empty")
    for t in targets:
        if t not in ops_by_id:
            raise CadIrError("UNKNOWN_TARGET", f"Unknown target leaf: {t}")

    visited: set[str] = set()
    stack = list(targets)
    while stack:
        nid = stack.pop()
        if nid in visited:
            continue
        visited.add(nid)
        for ref in ops_by_id[nid].inputs:
            if ref.node_id not in ops_by_id:
                raise CadIrError("MISSING_OP_DEP", f"Op {nid} references unknown op {ref.node_id}")
            stack.append(ref.node_id)
    return tuple(sorted(visited))


def bind_plan(
    graph: OperationGraph,
    backend_id: str = "freecad_occt",
    backend_version: str = "FreeCAD-0.20.2",
    overrides: Mapping[str, float | int | bool | str] | None = None,
    target_leaves: Sequence[str] | None = None,
) -> BoundPlan:
    """Validate graph, evaluate params, slice targets, topo-sort, and compute full cache keys."""
    if graph.schema_version != SCHEMA_VERSION:
        raise CadIrError("SCHEMA_MISMATCH", f"Expected {SCHEMA_VERSION}, got {graph.schema_version}")

    param_order, resolved_params = eval_params(graph.params, overrides=overrides)
    param_units = {p.param_id: ("mm" if p.unit == "in" else p.unit) for p in graph.params}

    ops_by_id: dict[str, FeatureOpNode] = {}
    for op in graph.ops:
        if op.node_id in ops_by_id:
            raise CadIrError("DUPLICATE_OP", f"Duplicate op node_id: {op.node_id}")
        ops_by_id[op.node_id] = op

    reachable = set(slice_targets(graph, target_leaves))
    targets = tuple(target_leaves) if target_leaves is not None else graph.leaf_ids

    deps_map = {nid: tuple(ref.node_id for ref in ops_by_id[nid].inputs) for nid in reachable}
    input_order = {nid: ops_by_id[nid].input_order_index for nid in reachable}
    op_order = deterministic_topo_sort(list(reachable), deps_map, input_order)

    cache_keys: dict[str, str] = {}
    for nid in op_order:
        op = ops_by_id[nid]
        bound_args: dict[str, Any] = {}
        for arg_name, pid in sorted(op.param_bindings):
            if pid not in resolved_params:
                raise CadIrParamError("UNBOUND_PARAM", f"Op {nid} binds unknown param {pid}")
            bound_args[arg_name] = {"value": resolved_params[pid], "unit": param_units[pid]}

        # ORDERED upstream inputs preserve non-commutative Boolean semantics!
        upstream_payload = [
            {"slot": ref.output_slot, "role": ref.role, "hash": cache_keys[ref.node_id]}
            for ref in op.inputs
        ]
        key_payload = {
            "schema_version": graph.schema_version,
            "op_kind": op.op_kind,
            "op_version": op.op_version,
            "non_commutative": op.non_commutative,
            "upstream_inputs": upstream_payload,
            "resolved_params": bound_args,
            "literal_params": {k: v for k, v in sorted(op.literal_params)},
            "selectors": [s.to_dict() for s in op.selectors],
            "frame": op.frame.to_dict(),
            "units": op.units,
            "backend_id": backend_id,
            "backend_version": backend_version,
        }
        cache_keys[nid] = sha256_canonical(key_payload)

    plan_payload = {
        "graph_id": graph.graph_id,
        "schema_version": graph.schema_version,
        "backend_id": backend_id,
        "backend_version": backend_version,
        "target_slice": list(targets),
        "param_order": list(param_order),
        "resolved_params": [[k, resolved_params[k]] for k in sorted(resolved_params)],
        "op_order": list(op_order),
        "cache_keys": [[nid, cache_keys[nid]] for nid in op_order],
    }
    return BoundPlan(
        graph_id=graph.graph_id,
        schema_version=graph.schema_version,
        backend_id=backend_id,
        backend_version=backend_version,
        target_slice=targets,
        param_order=param_order,
        resolved_params=tuple((k, resolved_params[k]) for k in sorted(resolved_params)),
        op_order=op_order,
        cache_keys=tuple((nid, cache_keys[nid]) for nid in op_order),
        plan_digest=sha256_canonical(plan_payload),
    )


class BuildCache:
    """Content-addressed cache with transactional staging to prevent failed-build poisoning."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[Any, GeometryMetrics]] = {}

    def get(self, key: str) -> tuple[Any, GeometryMetrics] | None:
        return self._store.get(key)

    def put_verified(self, key: str, shape: Any, metrics: GeometryMetrics) -> None:
        if not metrics.is_valid:
            raise CadIrExecutionError("CACHE_POISON_BLOCKED", "Refusing to cache invalid B-Rep shape")
        self._store[key] = (shape, metrics)

    def __len__(self) -> int:
        return len(self._store)

    def keys(self) -> set[str]:
        return set(self._store.keys())


def _execute_freecad_op(
    backend: FreeCADOCCTBackend,
    op: FeatureOpNode,
    args: Mapping[str, Any],
    upstreams: Sequence[Any],
) -> Any:
    kind = op.op_kind
    if kind == "cylinder":
        r = float(args["radius"])
        h = float(args["height"])
        ox, oy, oz = float(args.get("x", 0.0)), float(args.get("y", 0.0)), float(args.get("z", 0.0))
        if r <= 0.0 or h <= 0.0:
            raise CadIrExecutionError("INVALID_CYLINDER", f"radius={r}, height={h} must be > 0")
        return backend.make_cylinder(r, h, (ox, oy, oz), (0.0, 0.0, 1.0))

    if kind == "polar_pattern":
        tool = upstreams[0]
        count = int(args["count"])
        pcd = float(args["pcd"])
        phase_deg = float(args.get("phase_deg", 0.0))
        if count < 1 or pcd <= 0.0:
            raise CadIrExecutionError("INVALID_PATTERN", f"count={count}, pcd={pcd}")
        radius = pcd / 2.0
        instances = []
        for idx in range(count):
            ang = math.radians(phase_deg + idx * (360.0 / count))
            dx = radius * math.cos(ang)
            dy = radius * math.sin(ang)
            instances.append(backend.translate(tool, (dx, dy, 0.0)))
        return backend.make_compound(instances)

    if kind == "boolean_cut":
        base = upstreams[0]
        tools = list(upstreams[1:])
        return backend.cut(base, tools)

    if kind == "chamfer_top_outer":
        base = upstreams[0]
        dist = float(args["chamfer_dist"])
        if dist == 0.0:
            return base
        if dist < 0.0:
            raise CadIrExecutionError("INVALID_CHAMFER", f"chamfer_dist={dist} < 0")
        _, _, z_min, _, _, z_top = backend.shape_bbox(base)
        r_outer = float(args["outer_radius"])
        if dist >= (z_top - z_min) * 0.49:
            raise CadIrExecutionError(
                "CHAMFER_TOO_LARGE",
                f"chamfer_dist={dist} exceeds safe half-thickness {(z_top - z_min) * 0.49:.3f}",
            )
        circ_edges = backend.extract_circular_edges(base)
        matched = [
            e
            for e in circ_edges
            if abs(float(e["center"][2]) - z_top) <= 1e-3 and abs(float(e["radius"]) - r_outer) <= 1e-2
        ]
        if not matched:
            raise CadIrExecutionError("SELECTOR_ZERO_MATCH", "No top outer circular edge found for chamfer")
        return backend.chamfer_circular_edges(base, dist, z_top, r_outer)

    raise CadIrExecutionError("UNKNOWN_OP_KIND", f"Unsupported op_kind: {kind}")


def execute_plan(
    graph: OperationGraph,
    plan: BoundPlan,
    backend: FreeCADOCCTBackend,
    cache: BuildCache | None = None,
    custom_executor: Callable[[FeatureOpNode, dict[str, Any], list[Any]], tuple[Any, GeometryMetrics]] | None = None,
) -> BuildResult:
    """Execute a BoundPlan with staging cache commits (failed builds never poison cache)."""
    ops_by_id = {op.node_id: op for op in graph.ops}
    resolved_params = plan.param_dict()
    cache_keys = plan.cache_key_dict()

    node_shapes: dict[str, Any] = {}
    node_metrics: dict[str, GeometryMetrics] = {}
    pending_commits: list[tuple[str, Any, GeometryMetrics]] = []
    cache_hits: list[str] = []
    rebuilt_nodes: list[str] = []

    for nid in plan.op_order:
        ckey = cache_keys[nid]
        cached = cache.get(ckey) if cache is not None else None
        if cached is not None:
            shape, metrics = cached
            node_shapes[nid] = shape
            node_metrics[nid] = metrics
            cache_hits.append(nid)
            continue

        op = ops_by_id[nid]
        args: dict[str, Any] = dict(op.literal_params)
        for arg_name, pid in op.param_bindings:
            args[arg_name] = resolved_params[pid]
        upstreams = [node_shapes[ref.node_id] for ref in op.inputs]

        try:
            if custom_executor is not None:
                shape, metrics = custom_executor(op, args, upstreams)
            else:
                shape = _execute_freecad_op(backend, op, args, upstreams)
                metrics = backend.compute_metrics(shape)
            if not metrics.is_valid:
                raise CadIrExecutionError("INVALID_BREP", f"Node {nid} produced invalid B-Rep")
        except Exception as exc:
            # Commit ONLY previously verified upstream nodes? No: discard failed node,
            # commit already-verified upstream nodes that succeeded cleanly before failure!
            if cache is not None:
                for p_key, p_shape, p_metrics in pending_commits:
                    cache.put_verified(p_key, p_shape, p_metrics)
            return BuildResult(
                plan_digest=plan.plan_digest,
                outputs={},
                metrics=node_metrics,
                cache_hits=cache_hits,
                rebuilt_nodes=rebuilt_nodes,
                failed_node=nid,
                error=str(exc),
            )

        node_shapes[nid] = shape
        node_metrics[nid] = metrics
        rebuilt_nodes.append(nid)
        pending_commits.append((ckey, shape, metrics))

    if cache is not None:
        for p_key, p_shape, p_metrics in pending_commits:
            cache.put_verified(p_key, p_shape, p_metrics)

    outputs = {leaf: node_shapes[leaf] for leaf in plan.target_slice}
    return BuildResult(
        plan_digest=plan.plan_digest,
        outputs=outputs,
        metrics={leaf: node_metrics[leaf] for leaf in plan.target_slice},
        cache_hits=cache_hits,
        rebuilt_nodes=rebuilt_nodes,
    )


def verify_incremental_equivalence(
    inc: BuildResult,
    full: BuildResult,
    vol_rel_tol: float = 1e-6,
    pos_tol_mm: float = 1e-5,
    bbox_tol_mm: float = 1e-2,
) -> dict[str, Any]:
    """Verify incremental rebuild matches full rebuild on plan digest, topology, and geometry."""
    if not inc.ok or not full.ok:
        return {"equivalent": False, "reason": f"build_failed: inc={inc.error}, full={full.error}"}
    if inc.plan_digest != full.plan_digest:
        return {"equivalent": False, "reason": "plan_digest_mismatch"}
    if set(inc.metrics.keys()) != set(full.metrics.keys()):
        return {"equivalent": False, "reason": "output_leaf_set_mismatch"}

    diffs: dict[str, Any] = {}
    for leaf in sorted(full.metrics.keys()):
        m_i = inc.metrics[leaf]
        m_f = full.metrics[leaf]
        v_rel = abs(m_i.volume_mm3 - m_f.volume_mm3) / max(abs(m_f.volume_mm3), 1e-9)
        a_rel = abs(m_i.area_mm2 - m_f.area_mm2) / max(abs(m_f.area_mm2), 1e-9)
        com_d = math.dist(m_i.com_mm, m_f.com_mm)
        bbox_min_d = math.dist(m_i.bbox_min_mm, m_f.bbox_min_mm)
        bbox_max_d = math.dist(m_i.bbox_max_mm, m_f.bbox_max_mm)
        bbox_ok = bbox_min_d <= bbox_tol_mm and bbox_max_d <= bbox_tol_mm
        topo_eq = (
            m_i.solid_count == m_f.solid_count
            and m_i.face_count == m_f.face_count
            and m_i.edge_count == m_f.edge_count
            and m_i.is_valid == m_f.is_valid
        )
        ok = topo_eq and v_rel <= vol_rel_tol and a_rel <= vol_rel_tol and com_d <= pos_tol_mm and bbox_ok
        diffs[leaf] = {
            "ok": ok,
            "vol_rel_err": v_rel,
            "area_rel_err": a_rel,
            "com_err_mm": com_d,
            "bbox_min_err_mm": bbox_min_d,
            "bbox_max_err_mm": bbox_max_d,
            "bbox_ok": bbox_ok,
            "topo_equal": topo_eq,
        }
    return {"equivalent": all(d["ok"] for d in diffs.values()), "leaves": diffs}


def build_circular_plate_graph() -> OperationGraph:
    """CASE 05 canonical circular plate DAG (center hole, bolt pattern, phase, chamfer, thickness)."""
    params = (
        ParamNode("plate_od", "var", 165.0, "mm", domain_min=20.0, domain_max=2000.0),
        ParamNode("plate_r", "expr", expr_op="div", deps=("plate_od", "two"), unit="mm"),
        ParamNode("two", "const", 2.0, "unitless"),
        ParamNode("thickness", "var", 19.0, "mm", domain_min=2.0, domain_max=500.0),
        ParamNode("overhang", "const", 2.0, "mm"),
        ParamNode("cut_height", "expr", expr_op="add", deps=("thickness", "overhang"), unit="mm"),
        ParamNode("center_hole_d", "var", 61.5, "mm", domain_min=2.0, domain_max=1000.0),
        ParamNode("center_hole_r", "expr", expr_op="div", deps=("center_hole_d", "two"), unit="mm"),
        ParamNode("bolt_hole_d", "var", 18.0, "mm", domain_min=2.0, domain_max=200.0),
        ParamNode("bolt_hole_r", "expr", expr_op="div", deps=("bolt_hole_d", "two"), unit="mm"),
        ParamNode("bolt_pcd", "var", 125.0, "mm", domain_min=10.0, domain_max=1800.0),
        ParamNode("bolt_count", "var", 4, "count", domain_min=2, domain_max=64, integer_only=True),
        ParamNode("bolt_phase_deg", "var", 0.0, "deg", domain_min=-360.0, domain_max=360.0),
        ParamNode("chamfer_dist", "var", 1.5, "mm", domain_min=0.0, domain_max=20.0),
    )
    ops = (
        FeatureOpNode(
            "P0_plate_base",
            "cylinder",
            category="primitive",
            param_bindings=(("height", "thickness"), ("radius", "plate_r")),
            input_order_index=0,
        ),
        FeatureOpNode(
            "P1_center_hole",
            "cylinder",
            category="primitive",
            param_bindings=(("height", "cut_height"), ("radius", "center_hole_r")),
            literal_params=(("z", -1.0),),
            input_order_index=1,
        ),
        FeatureOpNode(
            "P2_bolt_tool",
            "cylinder",
            category="primitive",
            param_bindings=(("height", "cut_height"), ("radius", "bolt_hole_r")),
            literal_params=(("z", -1.0),),
            input_order_index=2,
        ),
        FeatureOpNode(
            "P3_bolt_pattern",
            "polar_pattern",
            category="pattern",
            inputs=(InputRef("P2_bolt_tool", role="tool"),),
            param_bindings=(
                ("count", "bolt_count"),
                ("pcd", "bolt_pcd"),
                ("phase_deg", "bolt_phase_deg"),
            ),
            input_order_index=3,
        ),
        FeatureOpNode(
            "P4_cut_center",
            "boolean_cut",
            category="boolean",
            inputs=(InputRef("P0_plate_base", role="base"), InputRef("P1_center_hole", role="tool")),
            non_commutative=True,
            input_order_index=4,
        ),
        FeatureOpNode(
            "P5_cut_bolts",
            "boolean_cut",
            category="boolean",
            inputs=(InputRef("P4_cut_center", role="base"), InputRef("P3_bolt_pattern", role="tool")),
            non_commutative=True,
            input_order_index=5,
        ),
        FeatureOpNode(
            "P6_chamfer_top",
            "chamfer_top_outer",
            category="detail",
            inputs=(InputRef("P5_cut_bolts", role="base"),),
            param_bindings=(("chamfer_dist", "chamfer_dist"), ("outer_radius", "plate_r")),
            selectors=(SelectorSpec("EDGE", "geo_signature", (("curve", "circle"), ("z", "top_outer")), 1),),
            input_order_index=6,
        ),
    )
    return OperationGraph(
        graph_id="case05_circular_plate",
        params=params,
        ops=ops,
        leaf_ids=("P6_chamfer_top",),
    )
