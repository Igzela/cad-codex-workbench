"""Shared solid checks. Does not import a CAD kernel."""

from __future__ import annotations


def single_solid(part, label: str):
    """Return the one valid solid a builder is supposed to produce."""
    solids = list(part.solids())
    if len(solids) != 1:
        raise RuntimeError(f"{label} builder produced {len(solids)} solids; expected 1")
    solid = solids[0]
    if not solid.is_valid:
        raise RuntimeError(f"{label} solid is not valid")
    return solid
