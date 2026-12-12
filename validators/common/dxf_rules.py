"""Shared rules for planar DXF profile checks."""

from __future__ import annotations

import math

from ezdxf.math import Z_AXIS
from ezdxf.upright import upright

FORBIDDEN_LAYERS = ("WALL", "PCB", "STANDOFFS")


def normalize_xy_profiles(entities, errors: list[str]) -> None:
    """Align planar DXF profile coordinates with WCS in the parsed document."""
    for entity in entities:
        kind = entity.dxftype()
        if kind not in {"ARC", "CIRCLE", "LWPOLYLINE"}:
            continue
        label = f"{kind} on {entity.dxf.layer}"
        extrusion = entity.dxf.extrusion
        if not all(math.isfinite(value) for value in extrusion) or extrusion.is_null:
            errors.append(f"{label}: invalid extrusion")
            continue
        direction = extrusion.normalize()
        if direction.isclose(-Z_AXIS):
            upright(entity)
        elif not direction.isclose(Z_AXIS):
            errors.append(f"{label}: profile must lie in the world XY plane")
            continue
        elevation = entity.dxf.elevation if kind == "LWPOLYLINE" else entity.dxf.center.z
        if not math.isfinite(elevation) or abs(elevation) > 1e-7:
            errors.append(f"{label}: profile must lie in the world XY plane at Z=0")


def check_plain_drawing(doc, errors: list[str]) -> None:
    """Millimetre units, and none of the enclosure layers."""
    insunits = int(doc.header.get("$INSUNITS", 0))
    if insunits != 4:
        errors.append(f"DXF $INSUNITS is {insunits}; expected 4 (millimetres)")
    names = {layer.dxf.name for layer in doc.layers}
    present = [name for name in FORBIDDEN_LAYERS if name in names]
    if present:
        errors.append(f"DXF contains enclosure layers {present}; expected only OUTLINE and HOLES")
    modelspace = doc.modelspace()
    normalize_xy_profiles(modelspace, errors)
    for entity in modelspace:
        layer = entity.dxf.layer
        if layer in FORBIDDEN_LAYERS:
            errors.append(f"{entity.dxftype()} on layer {layer}")
        elif layer not in {"OUTLINE", "HOLES"}:
            errors.append(f"{entity.dxftype()} on layer {layer}; expected OUTLINE or HOLES")
