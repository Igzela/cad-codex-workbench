"""Drawing rules shared by the non-enclosure DXF checkers."""

from __future__ import annotations

FORBIDDEN_LAYERS = ("WALL", "PCB", "STANDOFFS")


def check_plain_drawing(doc, errors: list[str]) -> None:
    """Millimetre units, and none of the enclosure layers."""
    insunits = int(doc.header.get("$INSUNITS", 0))
    if insunits != 4:
        errors.append(f"DXF $INSUNITS is {insunits}; expected 4 (millimetres)")
    names = {layer.dxf.name for layer in doc.layers}
    present = [name for name in FORBIDDEN_LAYERS if name in names]
    if present:
        errors.append(f"DXF contains enclosure layers {present}; expected only OUTLINE and HOLES")
    for entity in doc.modelspace():
        layer = entity.dxf.layer
        if layer in FORBIDDEN_LAYERS:
            errors.append(f"{entity.dxftype()} on layer {layer}")
        elif layer not in {"OUTLINE", "HOLES"}:
            errors.append(f"{entity.dxftype()} on layer {layer}; expected OUTLINE or HOLES")
