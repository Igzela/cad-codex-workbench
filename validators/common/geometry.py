"""Vector helpers for checkers. No CAD kernel."""

from __future__ import annotations

import math


Vec3 = tuple[float, float, float]


def dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(a: Vec3, factor: float) -> Vec3:
    return (a[0] * factor, a[1] * factor, a[2] * factor)


def norm(a: Vec3) -> float:
    return math.sqrt(dot(a, a))


def unit(a: Vec3) -> Vec3:
    length = norm(a)
    if length == 0.0:
        raise ValueError("cannot normalize a zero vector")
    return scale(a, 1.0 / length)


def nearest_axis_point(position: Vec3, direction: Vec3) -> Vec3:
    """Point on the line closest to the origin."""
    direction = unit(direction)
    return add(position, scale(direction, -dot(position, direction)))


def line_distance(origin_a: Vec3, direction_a: Vec3, origin_b: Vec3, direction_b: Vec3) -> float:
    """Shortest distance between two lines."""
    direction_a = unit(direction_a)
    direction_b = unit(direction_b)
    crossed = cross(direction_a, direction_b)
    denom = norm(crossed)
    between = sub(origin_b, origin_a)
    if denom < 1e-8:
        return norm(cross(between, direction_b))
    return abs(dot(between, crossed)) / denom


def closest_point_on_first(
    origin_a: Vec3, direction_a: Vec3, origin_b: Vec3, direction_b: Vec3
) -> Vec3:
    """Point on line A nearest to line B."""
    direction_a = unit(direction_a)
    direction_b = unit(direction_b)
    between = sub(origin_a, origin_b)
    cosine = dot(direction_a, direction_b)
    denom = 1.0 - cosine * cosine
    if abs(denom) < 1e-10:
        return origin_a
    step = (cosine * dot(direction_b, between) - dot(direction_a, between)) / denom
    return add(origin_a, scale(direction_a, step))


def polyline_area(points: list[tuple[float, float, float]]) -> float:
    """Signed area of a closed polyline, including circular-bulge segments.

    ``points`` are ``(x, y, bulge)`` in order. The bulge on a vertex belongs
    to the segment that starts there, matching an ezdxf LWPOLYLINE.
    """
    count = len(points)
    if count < 3:
        raise ValueError("a closed polyline needs at least 3 vertices")
    twice = 0.0
    segments = 0.0
    for index in range(count):
        x1, y1, bulge = points[index]
        x2, y2, _next = points[(index + 1) % count]
        twice += x1 * y2 - x2 * y1
        if abs(bulge) <= 1e-12:
            continue
        chord = math.hypot(x2 - x1, y2 - y1)
        theta = 4.0 * math.atan(bulge)
        radius = chord * (1.0 + bulge * bulge) / (4.0 * abs(bulge))
        segments += 0.5 * radius * radius * (theta - math.sin(theta))
    return twice / 2.0 + segments


def bulge_radius(start: tuple[float, float], end: tuple[float, float], bulge: float) -> float:
    chord = math.hypot(end[0] - start[0], end[1] - start[1])
    return chord * (1.0 + bulge * bulge) / (4.0 * abs(bulge))
