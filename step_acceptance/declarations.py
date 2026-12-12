"""Check STEP exchange declarations that transfer can silently repair."""

from collections import defaultdict
import math

from OCP.StepGeom import StepGeom_CartesianPoint, StepGeom_Line, StepGeom_SurfaceCurve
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
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt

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
                edge_index, distance = residuals[edge]
                if distance > limit:
                    raise ValueError(
                        f"{location} straight edge at model index {edge_index} has endpoint distance "
                        f"{distance:.12g} exceeding length uncertainty {limit:.12g} in STEP coordinates"
                    )

    if all_loops_supported:
        unbalanced = sum(len(directions) != 2 or directions[0] == directions[1] for directions in uses.values())
        if unbalanced:
            raise ValueError(f"{location} has {unbalanced} edges without two opposing uses")


def _check_line(edge, index: int) -> float | None:
    """Validate parameter order and return the maximum 3D endpoint residual."""
    curve = edge.EdgeGeometry()
    if isinstance(curve, StepGeom_SurfaceCurve):
        curve = curve.Curve3d()
    if not isinstance(curve, StepGeom_Line):
        return
    start, end = edge.EdgeStart(), edge.EdgeEnd()
    if not all(isinstance(vertex, StepShape_VertexPoint) for vertex in (start, end)):
        return
    points = start.VertexGeometry(), end.VertexGeometry()
    if not all(isinstance(point, StepGeom_CartesianPoint) for point in points):
        return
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
    if (delta > 0) != edge.SameSense():
        raise ValueError(f"{location} has same_sense inconsistent with its endpoint order")

    if dimensions == 3:
        def position(point):
            return gp_Pnt(*(point.CoordinatesValue(i) for i in (1, 2, 3)))

        line = gp_Lin(position(curve.Pnt()), gp_Dir(*(direction.DirectionRatiosValue(i) for i in (1, 2, 3))))
        distances = [line.Distance(position(point)) for point in points]
        if not all(map(math.isfinite, distances)):
            raise ValueError(f"{location} has nonfinite endpoint distance")
        return max(distances)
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
            residual = _check_line(entity, index)
            if residual:
                residuals[entity] = (index, residual)
        elif isinstance(entity, StepShape_ClosedShell) and not isinstance(entity, StepShape_OrientedClosedShell):
            shells.append((entity, index))
    for shell, index in shells:
        _check_closed_shell(shell, index, limits.get(shell), residuals)
