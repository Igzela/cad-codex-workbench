"""OCCT orthographic edges and actual planar sections for dimensioned DXF.

Coordinates are millimetres. This module never substitutes a drawn rectangle
for a model view; each edge and section boundary comes from a B-rep.
"""

import io
import math

import ezdxf


def edge_document(edges):
    from build123d import ExportDXF, GeomType

    stream = io.BytesIO()
    exporter = ExportDXF()
    analytic = [
        e
        for e in edges
        if e.geom_type in (GeomType.LINE, GeomType.CIRCLE, GeomType.ELLIPSE)
    ]
    exporter.add_shape(analytic)
    exporter.write(stream)
    doc = ezdxf.read(io.StringIO(stream.getvalue().decode("utf-8")))
    # HLR sometimes represents circular outlines as B-splines. DXF/PDF
    # spline-to-Bezier conversion has a scale-dependent approximation. Sample
    # these curves against the original OCCT edge at 0.005 mm chord deviation.
    for edge in edges:
        if edge.geom_type in (GeomType.LINE, GeomType.CIRCLE, GeomType.ELLIPSE):
            continue
        points = []

        def segment(t0, t1, a, b, depth=0):
            probes = [edge.position_at(t0 + (t1 - t0) * f) for f in (0.25, 0.5, 0.75)]
            delta = b - a

            def distance(p):
                if delta.length < 1e-12:
                    return (p - a).length
                alpha = max(0, min(1, (p - a).dot(delta) / delta.dot(delta)))
                return (p - a - delta * alpha).length

            if max(distance(p) for p in probes) > 0.005:
                if depth > 20:
                    raise ValueError(
                        "projected curve cannot meet 0.005 mm chord tolerance"
                    )
                middle = probes[1]
                tm = (t0 + t1) / 2
                segment(t0, tm, a, middle, depth + 1)
                segment(tm, t1, middle, b, depth + 1)
            else:
                points.append((b.X, b.Y))

        first = edge.position_at(0)
        points.append((first.X, first.Y))
        for i in range(16):
            segment(
                i / 16,
                (i + 1) / 16,
                edge.position_at(i / 16),
                edge.position_at((i + 1) / 16),
            )
        doc.modelspace().add_lwpolyline(points)
    return doc


def project(shape, direction, up=(0, 0, 1)):
    from build123d import Vector

    bounds = shape.bounding_box()
    center = (bounds.min + bounds.max) * 0.5
    eye = center + Vector(direction).normalized() * max(1000, bounds.diagonal * 2)
    return shape.project_to_viewport(eye, viewport_up=up, look_at=center)


def section_faces(parts, plane, window=None):
    """Return (component name, planar XY face) in the section coordinate frame."""
    from build123d import Face, Plane, GeomType

    faces = []
    for part in parts:
        # Skip disjoint bounding boxes before asking the kernel for intersections.
        bounds = part.bounding_box()
        normal = list(plane.z_dir)
        aligned = next(
            (i for i, v in enumerate(normal) if abs(abs(v) - 1) < 1e-10), None
        )
        if aligned is not None:
            position = list(plane.origin)[aligned]
            if (
                position < list(bounds.min)[aligned] - 1e-6
                or position > list(bounds.max)[aligned] + 1e-6
            ):
                continue
        intersection = part.intersect(plane)
        if intersection is None:
            continue
        for item in intersection:
            for face in item.faces():
                if face.geom_type != GeomType.PLANE:
                    continue
                local = face.moved(plane.location.inverse())
                if window:
                    x0, x1, y0, y1 = window
                    clip = Face.make_rect(
                        x1 - x0,
                        y1 - y0,
                        Plane(origin=((x0 + x1) / 2, (y0 + y1) / 2, 0)),
                    )
                    clipped = local.intersect(clip)
                    local_faces = [f for s in clipped or [] for f in s.faces()]
                else:
                    local_faces = [local]
                faces.extend((part.label, f) for f in local_faces if f.area > 1e-7)
    return faces


def wire_points(wire, chord=0.04):
    """Ordered closed polygon, with curved-edge sag below the drawing band."""
    from build123d import GeomType

    points = []
    for edge in wire.order_edges():
        if edge.geom_type == GeomType.LINE:
            count = 1
        elif edge.geom_type in (GeomType.CIRCLE, GeomType.ELLIPSE):
            radius = (
                edge.radius
                if edge.geom_type == GeomType.CIRCLE
                else max(edge.bounding_box().size) / 2
            )
            angle = 2 * math.acos(max(-1, min(1, 1 - chord / max(radius, chord))))
            count = max(
                8, min(2000, math.ceil(edge.length / max(radius * angle, chord)))
            )
        else:
            count = max(16, min(2000, math.ceil(edge.length / 2)))
        samples = [edge.position_at(i / count) for i in range(count + 1)]
        if (
            points
            and (samples[-1] - points[-1]).length < (samples[0] - points[-1]).length
        ):
            samples.reverse()
        if points and (samples[0] - points[-1]).length > 0.001:
            raise ValueError("section boundary has disconnected edges")
        points.extend(samples if not points else samples[1:])
    if not points or (points[-1] - points[0]).length > 0.001:
        raise ValueError("section boundary is not closed")
    return [(p.X, p.Y) for p in points[:-1]]


def polygon_area(points):
    return (
        abs(
            sum(
                x1 * y2 - x2 * y1
                for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1])
            )
        )
        / 2
    )
