"""Audit routed drawing leaders and circular balloons in sheet millimetres."""
from itertools import combinations
import math

from shapely.geometry import LineString, Point


def audit_leaders(balloons, leaders, *, clearance_mm=0.0):
    """Map unique annotation keys to (x,y,radius) and to leader polylines.

    The first vertex must touch its own circumference. Touching an unrelated
    leader or balloon counts as a conflict, even for zero clearance.
    """
    def point(xy):
        if len(xy) != 2 or any(type(v) not in (int, float) or not math.isfinite(v)
                               for v in xy):
            raise ValueError("finite sheet coordinates required")
        return Point(xy)

    if (not balloons or balloons.keys() != leaders.keys()
            or type(clearance_mm) not in (int, float)
            or not math.isfinite(clearance_mm) or clearance_mm < 0):
        raise ValueError("matching annotations and nonnegative clearance required")
    circles, paths, issues = {}, {}, []
    for key, (x, y, r) in balloons.items():
        if type(r) not in (int, float) or not math.isfinite(r) or r <= 0:
            raise ValueError("invalid radius")
        center = point((x, y))
        vertices = [point(p) for p in leaders[key]]
        if len(vertices) < 2:
            raise ValueError("missing leader segments")
        path = LineString(vertices)
        if not path.is_valid or not path.is_simple or path.is_closed:
            raise ValueError("invalid leader")
        if abs(vertices[0].distance(center)-r) > 1e-6 or path.distance(center) < r-1e-6:
            issues.append(("attachment", key))
        circles[key] = center, r
        paths[key] = path
    for a, b in combinations(circles, 2):
        pa, ra = circles[a]
        pb, rb = circles[b]
        if pa.distance(pb) <= ra + rb + clearance_mm:
            issues.append(("balloons", a, b))
        if paths[a].distance(paths[b]) <= clearance_mm:
            issues.append(("leaders", a, b))
        for owner, other in ((a, b), (b, a)):
            center, radius = circles[other]
            if paths[owner].distance(center) <= radius + clearance_mm:
                issues.append(("leader_balloon", owner, other))
    return issues
