"""Check STEP exchange declarations that transfer can silently repair."""

from collections import defaultdict
import math

from OCP.ElCLib import ElCLib
from OCP.StepGeom import (
    StepGeom_BSplineCurveWithKnots, StepGeom_CartesianPoint, StepGeom_Circle, StepGeom_CylindricalSurface,
    StepGeom_Line, StepGeom_Plane, StepGeom_SurfaceCurve,
)
from OCP.StepShape import (
    StepShape_BrepWithVoids,
    StepShape_ClosedShell,
    StepShape_EdgeCurve,
    StepShape_EdgeLoop,
    StepShape_FaceSurface,
    StepShape_ManifoldSolidBrep,
    StepShape_OrientedClosedShell,
    StepShape_OrientedFace,
    StepShape_ShapeRepresentation,
    StepShape_VertexLoop,
    StepShape_VertexPoint,
)
from OCP.StepToGeom import StepToGeom
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Lin, gp_Pln, gp_Pnt, gp_Vec

from step_acceptance.units import length_uncertainty, validate_unit_context


def _check_closed_shell(shell, index: int, limit, residuals, rings, coverage) -> None:
    location = f"STEP closed shell at model index {index}"
    faces = [shell.CfsFacesValue(slot) for slot in range(1, shell.NbCfsFaces() + 1)]
    if len(set(faces)) != len(faces):
        raise ValueError(f"{location} repeats a face reference")

    uses = defaultdict(list)
    ring_supports = []
    all_loops_supported = True
    for face_slot, face in enumerate(faces, 1):
        face_forward = True
        if isinstance(face, StepShape_OrientedFace):
            face_forward = face.Orientation()
            face = face.FaceElement()
        for bound_slot in range(1, face.NbBounds() + 1):
            boundary = face.BoundsValue(bound_slot)
            loop = boundary.Bound()
            if isinstance(loop, StepShape_VertexLoop):
                continue
            if not isinstance(loop, StepShape_EdgeLoop):
                all_loops_supported = False
                continue
            edges = [loop.EdgeListValue(slot) for slot in range(1, loop.NbEdgeList() + 1)]
            if not edges or any(
                left.EdgeEnd() != right.EdgeStart() for left, right in zip(edges, edges[1:] + edges[:1])
            ):
                raise ValueError(f"{location} has a disconnected edge loop at face {face_slot}, bound {bound_slot}")
            follows_face = face_forward == boundary.Orientation()
            for edge in edges:
                element = edge.EdgeElement()
                uses[element].append(edge.Orientation() == follows_face)
                if element in rings and isinstance(face, StepShape_FaceSurface):
                    ring_supports.append((*rings[element], face.FaceGeometry()))

    coverage["shell_edges"] += len(uses)
    if not uses:
        coverage["shells_without_edges"] += 1
    if not all_loops_supported:
        coverage["shells_with_unhandled_loops"] += 1
    if limit is None:
        coverage["shells_without_distance_limit"] += 1
        if uses:
            _record_unmeasured(coverage, next(iter(uses)), index, "missing_shell_distance_limit")
        coverage["ring_supports"]["not_tested"] += len(ring_supports)
    else:
        for edge in uses:
            if edge not in residuals:
                _record_unmeasured(coverage, edge, index, "unsupported_curve_or_vertices")
                continue
            edge_index, kind, distance = residuals[edge]
            # A topological edge can use only part of a spline. Missing
            # its natural endpoints is inconclusive for a trimmed edge.
            if kind == "spline" and distance > limit:
                _record_unmeasured(coverage, edge, index, "natural_spline_endpoints_do_not_match",
                                   edge_index=edge_index, max_endpoint_distance=distance,
                                   length_uncertainty=limit)
                continue
            coverage["endpoint_checks"][kind] += 1
            if distance > limit:
                raise ValueError(
                    f"{location} {kind} edge at model index {edge_index} has endpoint distance "
                    f"{distance:.12g} exceeding length uncertainty {limit:.12g} in STEP coordinates"
                )

        for edge_index, ring, support in ring_supports:
            method = _check_ring_support(ring, support, limit, edge_index)
            coverage["ring_supports"][method] += 1

    if all_loops_supported:
        unbalanced = sum(len(directions) != 2 or directions[0] == directions[1] for directions in uses.values())
        if unbalanced:
            raise ValueError(f"{location} has {unbalanced} edges without two opposing uses")


def _record_unmeasured(coverage, edge, shell_index, reason, **details):
    """Limit evidence to one example, in source coordinates before assembly placement."""
    if "first_unmeasured_edge" in coverage:
        return
    example = {"shell_index": shell_index, "reason": reason, **details}
    if isinstance(edge, StepShape_EdgeCurve):
        curve = edge.EdgeGeometry()
        if isinstance(curve, StepGeom_SurfaceCurve):
            curve = curve.Curve3d()
        example["curve_type"] = type(curve).__name__
        vertices = (edge.EdgeStart(), edge.EdgeEnd())
        if all(isinstance(v, StepShape_VertexPoint) for v in vertices):
            points = [v.VertexGeometry() for v in vertices]
            if all(isinstance(p, StepGeom_CartesianPoint) and p.NbCoordinates() == 3 for p in points):
                coords = [tuple(p.CoordinatesValue(i) for i in (1, 2, 3)) for p in points]
                if all(math.isfinite(x) for point in coords for x in point):
                    example["endpoints"] = coords
    coverage["first_unmeasured_edge"] = {"frame": "step_local", "units": "native", **example}


def _position(point):
    if point.NbCoordinates() != 3:
        raise ValueError("STEP 3D edge needs three-dimensional coordinates")
    return gp_Pnt(*(point.CoordinatesValue(i) for i in (1, 2, 3)))


def _circle(curve, index):
    placement = curve.Position().Axis2Placement3d()
    if placement is None:
        return None
    radius = curve.Radius()
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError(f"STEP circular edge at model index {index} needs a positive radius")
    return gp_Circ(_frame(placement, index), radius)


def _frame(placement, index):
    normal = gp_Dir(0, 0, 1)
    if placement.HasAxis():
        axis = placement.Axis()
        if axis.NbDirectionRatios() != 3:
            raise ValueError(f"STEP circular edge at model index {index} needs a 3D axis")
        normal = gp_Dir(*(axis.DirectionRatiosValue(i) for i in (1, 2, 3)))
    return gp_Ax2(_position(placement.Location()), normal)


def _check_ring_support(ring, support, limit, index):
    """Reject witnessed deviations on a closed circle, never extrapolate an arc."""
    if not isinstance(support, (StepGeom_Plane, StepGeom_CylindricalSurface)):
        return "not_tested"
    frame = _frame(support.Position(), index)
    sine = gp_Vec(frame.Direction()).CrossMagnitude(gp_Vec(ring.Axis().Direction()))
    radius = ring.Radius()
    method = "maximum"
    if isinstance(support, StepGeom_Plane):
        plane = gp_Pln(frame.Location(), frame.Direction())
        errors = [plane.Distance(ring.Location()) + radius * sine]
    else:
        axis = gp_Lin(frame.Location(), frame.Direction())
        if sine == 0:
            # Exact radial extrema include diagonal offsets between the axes.
            offset = axis.Distance(ring.Location())
            distances = [abs(offset - radius), offset + radius]
        else:
            # On an oblique cylinder these witnesses give only a lower bound.
            method = "sampled"
            distances = [axis.Distance(ElCLib.Value_s(i * math.pi / 2, ring)) for i in range(4)]
        errors = [abs(distance - support.Radius()) for distance in distances]
    if not all(map(math.isfinite, errors)) or max(errors) > limit:
        raise ValueError(
            f"STEP circular edge at model index {index} has {method} support distance "
            f"{max(errors):.12g} exceeding length uncertainty {limit:.12g} in STEP coordinates"
        )
    return method


def _edge_residual(edge, index: int, rings) -> tuple[str, float] | None:
    """Check straight-edge sense and measure both endpoints in native units."""
    curve = edge.EdgeGeometry()
    if isinstance(curve, StepGeom_SurfaceCurve):
        curve = curve.Curve3d()
    if not isinstance(curve, (StepGeom_Line, StepGeom_Circle, StepGeom_BSplineCurveWithKnots)):
        return
    start, end = edge.EdgeStart(), edge.EdgeEnd()
    if not all(isinstance(vertex, StepShape_VertexPoint) for vertex in (start, end)):
        return
    points = start.VertexGeometry(), end.VertexGeometry()
    if not all(isinstance(point, StepGeom_CartesianPoint) for point in points):
        return
    if isinstance(curve, StepGeom_BSplineCurveWithKnots):
        geometry = StepToGeom.MakeCurve_s(curve)
        if geometry is None:
            return None
        parameters = [geometry.FirstParameter(), geometry.LastParameter()]
        if not edge.SameSense():
            parameters.reverse()
        distances = [_position(p).Distance(geometry.Value(t)) for p, t in zip(points, parameters)]
        if not all(map(math.isfinite, distances)):
            return None
        return "spline", max(distances)
    if isinstance(curve, StepGeom_Circle):
        kind = "circular"
        geometry = _circle(curve, index)
        if geometry is not None and start == end:
            rings[edge] = (index, geometry)
    else:
        kind = "straight"
        geometry = _line(curve, points, edge.SameSense(), index)
    if geometry is None:
        return None
    distances = [geometry.Distance(_position(point)) for point in points]
    if not all(map(math.isfinite, distances)):
        raise ValueError(f"STEP {kind} edge at model index {index} has nonfinite endpoint distance")
    return kind, max(distances)


def _line(curve, points, same_sense, index):
    direction = curve.Dir().Orientation()
    location = f"STEP straight edge at model index {index}"
    dimensions = direction.NbDirectionRatios()
    if dimensions not in (2, 3) or any(point.NbCoordinates() != dimensions for point in points):
        raise ValueError(f"{location} has inconsistent coordinate and direction dimensions")
    delta = math.fsum(
        (points[1].CoordinatesValue(i) - points[0].CoordinatesValue(i)) * direction.DirectionRatiosValue(i)
        for i in range(1, dimensions + 1)
    )
    magnitude = curve.Dir().Magnitude()
    if not math.isfinite(magnitude) or magnitude <= 0 or not math.isfinite(delta) or delta == 0:
        raise ValueError(f"{location} has no usable line direction")
    if (delta > 0) != same_sense:
        raise ValueError(f"{location} has same_sense inconsistent with its endpoint order")

    if dimensions == 3:
        return gp_Lin(_position(curve.Pnt()), gp_Dir(*(direction.DirectionRatiosValue(i) for i in (1, 2, 3))))
    return None


def _record_shell_limits(representation, limit, limits):
    for slot in range(1, representation.NbItems() + 1):
        item = representation.ItemsValue(slot)
        if not isinstance(item, StepShape_ManifoldSolidBrep):
            continue
        shells = [item.Outer()]
        if isinstance(item, StepShape_BrepWithVoids):
            shells.extend(item.VoidsValue(i).ClosedShellElement() for i in range(1, item.NbVoids() + 1))
        for shell in shells:
            limits[shell] = min(limit, limits.get(shell, limit))


def validate_exchange_declarations(model) -> dict:
    checked_contexts = {}
    shells = []
    limits = {}
    residuals = {}
    rings = {}
    for index in range(1, model.NbEntities() + 1):
        entity = model.Value(index)
        if isinstance(entity, StepShape_ShapeRepresentation):
            context = entity.ContextOfItems()
            if context not in checked_contexts:
                validate_unit_context(context, index)
                checked_contexts[context] = length_uncertainty(context)
            if checked_contexts[context] is not None:
                _record_shell_limits(entity, checked_contexts[context], limits)
        elif isinstance(entity, StepShape_EdgeCurve):
            residual = _edge_residual(entity, index, rings)
            if residual is not None:
                residuals[entity] = (index, *residual)
        elif isinstance(entity, StepShape_ClosedShell) and not isinstance(entity, StepShape_OrientedClosedShell):
            shells.append((entity, index))
    coverage = {
        "closed_shells": len(shells), "shells_without_distance_limit": 0,
        "shells_with_unhandled_loops": 0, "shells_without_edges": 0, "shell_edges": 0,
        "endpoint_checks": {"straight": 0, "circular": 0, "spline": 0},
        "ring_supports": {"maximum": 0, "sampled": 0, "not_tested": 0},
    }
    for shell, index in shells:
        _check_closed_shell(shell, index, limits.get(shell), residuals, rings, coverage)
    checked = sum(coverage["endpoint_checks"].values())
    coverage["endpoint_checks"]["not_tested"] = coverage["shell_edges"] - checked
    return coverage
