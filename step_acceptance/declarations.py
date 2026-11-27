"""Check STEP exchange declarations that transfer can silently repair."""

from collections import defaultdict

from OCP.StepShape import (
    StepShape_ClosedShell,
    StepShape_EdgeLoop,
    StepShape_OrientedClosedShell,
    StepShape_OrientedFace,
    StepShape_ShapeRepresentation,
    StepShape_VertexLoop,
)

from step_acceptance.units import validate_unit_context


def _check_closed_shell(shell, index: int) -> None:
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

    if all_loops_supported:
        unbalanced = sum(len(directions) != 2 or directions[0] == directions[1] for directions in uses.values())
        if unbalanced:
            raise ValueError(f"{location} has {unbalanced} edges without two opposing uses")


def validate_exchange_declarations(model) -> None:
    checked_contexts = set()
    for index in range(1, model.NbEntities() + 1):
        entity = model.Value(index)
        if isinstance(entity, StepShape_ShapeRepresentation):
            context = entity.ContextOfItems()
            if context not in checked_contexts:
                validate_unit_context(context, index)
                checked_contexts.add(context)
        elif isinstance(entity, StepShape_ClosedShell) and not isinstance(entity, StepShape_OrientedClosedShell):
            _check_closed_shell(entity, index)
