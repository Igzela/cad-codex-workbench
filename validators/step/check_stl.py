"""STL vertex-box check.

The mesher may place a vertex up to four times the linear chord tolerance
outside the re-imported STEP box. This checker does not repair the mesh and
does not compare mesh volume with the solid volume.
"""

from __future__ import annotations

import struct
from pathlib import Path


VERTEX_BOX_FACTOR = 4.0


def check_stl_vertex_box(step_path: Path, stl_path: Path, linear_tolerance_mm: float) -> list[str]:
    if not step_path.exists():
        return [f"STEP file does not exist: {step_path}"]
    if not stl_path.exists():
        return [f"STL file does not exist: {stl_path}"]
    try:
        vertices = stl_vertices(stl_path)
    except (OSError, UnicodeError, ValueError, struct.error) as exc:
        return [f"STL could not be parsed: {exc}"]

    try:
        from build123d import import_step
    except ImportError as exc:
        return [f"build123d is not installed: {exc}"]
    try:
        shape = import_step(step_path)
    except Exception as exc:  # noqa: BLE001 - report the parser failure
        return [f"STEP could not be parsed: {exc}"]

    solids = list(shape.solids())
    if len(solids) != 1:
        return [f"expected 1 solid, found {len(solids)}"]
    bounds = solids[0].bounding_box()
    allowance = VERTEX_BOX_FACTOR * linear_tolerance_mm
    box = (
        (float(bounds.min.X) - allowance, float(bounds.max.X) + allowance),
        (float(bounds.min.Y) - allowance, float(bounds.max.Y) + allowance),
        (float(bounds.min.Z) - allowance, float(bounds.max.Z) + allowance),
    )
    outside = [
        vertex
        for vertex in vertices
        if any(vertex[axis] < box[axis][0] or vertex[axis] > box[axis][1] for axis in range(3))
    ]
    if not outside:
        return []
    first = outside[0]
    errors = [
        f"STL vertex ({first[0]:.4f}, {first[1]:.4f}, {first[2]:.4f}) lies outside "
        f"the STEP box by more than {allowance:.4f} mm"
    ]
    if len(outside) > 1:
        errors.append(f"{len(outside)} STL vertices lie outside the STEP box")
    return errors


def stl_vertices(path: Path) -> list[tuple[float, float, float]]:
    data = path.read_bytes()
    if _is_binary_stl(data):
        count = struct.unpack_from("<I", data, 80)[0]
        vertices: list[tuple[float, float, float]] = []
        offset = 84
        for _ in range(count):
            numbers = struct.unpack_from("<12fH", data, offset)
            vertices.append((numbers[3], numbers[4], numbers[5]))
            vertices.append((numbers[6], numbers[7], numbers[8]))
            vertices.append((numbers[9], numbers[10], numbers[11]))
            offset += 50
        return vertices
    return _ascii_vertices(data)


def _is_binary_stl(data: bytes) -> bool:
    if len(data) < 84:
        return False
    count = struct.unpack_from("<I", data, 80)[0]
    return count >= 0 and len(data) == 84 + count * 50


def _ascii_vertices(data: bytes) -> list[tuple[float, float, float]]:
    vertices: list[tuple[float, float, float]] = []
    for line in data.decode("utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0].lower() == "vertex":
            vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
    if not vertices:
        raise ValueError("STL has no vertex lines")
    return vertices
