"""Inspect serialized mm flat patterns against independent outside dimensions."""
import math

import ezdxf


def validate(path, spec):
    doc = ezdxf.readfile(path)
    if doc.audit().errors or doc.dxfversion != "AC1024" or doc.units != ezdxf.units.MM:
        raise ValueError("invalid R2010 millimetre drawing")
    m = doc.modelspace()
    legs = spec["outside_legs"]
    angles = spec.get("bend_degrees", [90]*(len(legs)-1))
    holes = spec.get("flat_holes", [])
    slots = spec.get("flat_slots", [])
    if len(m) != 1 + len(holes) + len(slots) + 2*len(angles):
        raise ValueError("extra or missing entities")

    def check(actual, expected):
        if len(actual) != len(expected) or any(
                not math.isclose(a, b, rel_tol=0, abs_tol=1e-7)
                for a, b in zip(actual, expected)):
            raise ValueError("flat pattern geometry mismatch")

    width = spec["width"]
    t, r = spec["thickness"], spec["inside_radius"]
    lines = m.query('LINE[layer=="BEND_LINE"]')
    if len(lines) != len(angles) or doc.layers.get("BEND_LINE").dxf.linetype != "DASHED":
        raise ValueError("invalid bend layer")
    half = []
    for angle in angles:
        theta = math.radians(abs(angle))/2
        half.append((r+t)*math.tan(theta) - (r+t*spec["k_factor"])*theta)
    outline, = m.query('LWPOLYLINE[layer=="CUT_OUTER"]')
    if not outline.closed or len(outline) != 4:
        raise ValueError("missing closed outline")
    length = sum(legs)-2*sum(half)
    for p, (x, y) in zip(outline, [(0, 0), (length, 0), (length, width), (0, width)]):
        check(p, (x, y, 0, 0, 0))
    for i, line in enumerate(lines):
        b = sum(legs[:i+1]) - 2*sum(half[:i]) - half[i]
        check(line.dxf.start, (b, 0, 0))
        check(line.dxf.end, (b, width, 0))
    labels = m.query('TEXT[layer=="ANNOTATION"]')
    if [a.dxf.text for a in labels] != [f"{a:+g} deg" for a in angles]:
        raise ValueError("bend direction mismatch")
    for circle, (x, y, d) in zip(m.query('CIRCLE[layer=="CUT_HOLES"]'), holes, strict=True):
        check(circle.dxf.center, (x, y, 0))
        check([circle.dxf.radius], [d/2])
    for slot, (x, y, span, d) in zip(m.query('LWPOLYLINE[layer=="CUT_HOLES"]'), slots, strict=True):
        if not slot.closed or len(slot) != 4:
            raise ValueError("invalid slot outline")
        for p, sx, sy, bulge in zip(slot, (-1, 1, 1, -1), (-1, -1, 1, 1), (0, 1, 0, 1)):
            check(p, (x+sx*(span-d)/2, y+sy*d/2, 0, 0, bulge))
