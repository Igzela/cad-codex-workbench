"""Check STEP exchange declarations that transfer can silently repair."""

from collections import defaultdict
import math

from OCP.StepGeom import StepGeom_CartesianPoint, StepGeom_Circle, StepGeom_Line, StepGeom_SurfaceCurve
from OCP.StepShape import (
    StepShape_BrepWithVoids,
    StepShape_ClosedShell,
    StepShape_EdgeCurve,
    StepShape_EdgeLoop,
    StepShape_ManifoldSolidBrep,
    StepShape_OrientedClosedShell,
    StepShape_OrientedFace,
    StepShape_ShapeRepresentation,
    StepShape_VertexLoop,
    StepShape_VertexPoint,
)
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Lin, gp_Pnt

from step_acceptance.units import length_uncertainty, validate_unit_context


def _check_closed_shell(shell, index: int, limit, residuals) -> None:
    location = f"STEP closed shell at model index {index}"
    faces = [shell.CfsFacesValue(slot) for slot in range(1, shell.NbCfsFaces() + 1)]
    if len(set(faces)) != len(faces):
        raise ValueError(f"{location} repeats a face reference")

    uses = defaultdict(list)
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
                uses[edge.EdgeElement()].append(edge.Orientation() == follows_face)

    if limit is not None:
        for edge in uses:
            if edge in residuals:
                edge_index, kind, distance = residuals[edge]
                if distance > limit:
                    raise ValueError(
                        f"{location} {kind} edge at model index {edge_index} has endpoint distance "
                        f"{distance:.12g} exceeding length uncertainty {limit:.12g} in STEP coordinates"
                    )

    if all_loops_supported:
        unbalanced = sum(len(directions) != 2 or directions[0] == directions[1] for directions in uses.values())
        if unbalanced:
            raise ValueError(f"{location} has {unbalanced} edges without two opposing uses")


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
    normal = gp_Dir(0, 0, 1)
    if placement.HasAxis():
        axis = placement.Axis()
        if axis.NbDirectionRatios() != 3:
            raise ValueError(f"STEP circular edge at model index {index} needs a 3D axis")
        normal = gp_Dir(*(axis.DirectionRatiosValue(i) for i in (1, 2, 3)))
    return gp_Circ(gp_Ax2(_position(placement.Location()), normal), radius)


def _edge_residual(edge, index: int) -> tuple[str, float] | None:
    """Check straight-edge sense and measure both endpoints in native units."""
    curve = edge.EdgeGeometry()
    if isinstance(curve, StepGeom_SurfaceCurve):
        curve = curve.Curve3d()
    if not isinstance(curve, (StepGeom_Line, StepGeom_Circle)):
        return
    start, end = edge.EdgeStart(), edge.EdgeEnd()
    if not all(isinstance(vertex, StepShape_VertexPoint) for vertex in (start, end)):
        return
    points = start.VertexGeometry(), end.VertexGeometry()
    if not all(isinstance(point, StepGeom_CartesianPoint) for point in points):
        return
    if isinstance(curve, StepGeom_Circle):
        kind = "circular"
        geometry = _circle(curve, index)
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


def validate_exchange_declarations(model) -> None:
    checked_contexts = {}
    shells = []
    limits = {}
    residuals = {}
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
            residual = _edge_residual(entity, index)
            if residual and residual[1]:
                residuals[entity] = (index, *residual)
        elif isinstance(entity, StepShape_ClosedShell) and not isinstance(entity, StepShape_OrientedClosedShell):
            shells.append((entity, index))
    for shell, index in shells:
        _check_closed_shell(shell, index, limits.get(shell), residuals)
