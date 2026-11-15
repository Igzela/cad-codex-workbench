"""Read cylindrical faces from an imported solid."""

from __future__ import annotations

from validators.common.geometry import Vec3


def cylindrical_faces(solid) -> list[dict]:
    from build123d import GeomType

    records = []
    for face in solid.faces().filter_by(GeomType.CYLINDER):
        axis = face.axis_of_rotation
        position: Vec3 = (float(axis.position.X), float(axis.position.Y), float(axis.position.Z))
        direction: Vec3 = (float(axis.direction.X), float(axis.direction.Y), float(axis.direction.Z))
        bounds = face.bounding_box()
        records.append(
            {
                "radius": float(face.radius),
                "position": position,
                "direction": direction,
                "z_span": (float(bounds.min.Z), float(bounds.max.Z)),
            }
        )
    return records
