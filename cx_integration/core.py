"""CX-INTEGRATION-V1 unified core foundation.

Provides:
- Canonical units (mm) and rigid 3D coordinate frames (`Frame3D`)
- Canonical JSON serialization and SHA-256 hashing (`allow_nan=False`, `-0.0 -> +0.0`)
- Parameter provenance and stable semantic IDs
- Dual-kernel runtime adapter (`FreeCADOCCTBackend` live OCCT kernel + optional `Build123dOCPBackend`)
- Shared maturity / verification status enums
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import hashlib
import json
import math
import os
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence


MM_UNIT = "mm"
DEFAULT_LEN_TOL_MM = 1e-3
DEFAULT_VOL_TOL_MM3 = 1e-2
DEFAULT_ANG_TOL_DEG = 1.0


class MaturityStage(str, Enum):
    PAPER_ONLY = "PAPER_ONLY"
    PROTOTYPE = "PROTOTYPE"
    UNIT_TESTED = "UNIT_TESTED"
    CAD_RUNTIME_TESTED = "CAD_RUNTIME_TESTED"
    REGRESSION_TESTED = "REGRESSION_TESTED"
    PENDING_RUNTIME = "PENDING_RUNTIME"


class CheckStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    SKIP = "SKIP"
    ERROR = "ERROR"
    NOT_RUN = "NOT_RUN"
    UNCERTAIN = "UNCERTAIN"


def canonical_float(val: float | int) -> float | int:
    """Validate finiteness and normalize -0.0 to +0.0."""
    if isinstance(val, bool):
        raise ValueError(f"Boolean is not a valid numeric value: {val!r}")
    if isinstance(val, int):
        return val
    if not isinstance(val, float) or not math.isfinite(val):
        raise ValueError(f"Non-finite or non-numeric value: {val!r}")
    if val == 0.0:
        return 0.0
    return val


def canonical_value(obj: Any) -> Any:
    """Recursively normalize objects for deterministic JSON serialization."""
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if isinstance(obj, (int, float)):
        return canonical_float(obj)
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Mapping):
        return {str(k): canonical_value(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [canonical_value(x) for x in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted(canonical_value(x) for x in obj)
    if hasattr(obj, "to_dict"):
        return canonical_value(obj.to_dict())
    raise TypeError(f"Unsupported type for canonical serialization: {type(obj).__name__}")


def canonical_json(obj: Any) -> str:
    """Deterministic UTF-8 JSON with sorted keys and strict NaN/Inf rejection."""
    return json.dumps(
        canonical_value(obj),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=True,
    )


def sha256_canonical(obj: Any) -> str:
    """SHA-256 hex digest of canonical JSON representation."""
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    """SHA-256 hex digest of a file's raw bytes."""
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class Frame3D:
    """Right-handed 3D coordinate frame in millimetres."""

    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)
    x_axis: tuple[float, float, float] = (1.0, 0.0, 0.0)
    y_axis: tuple[float, float, float] = (0.0, 1.0, 0.0)
    z_axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    name: str = "world"

    def __post_init__(self) -> None:
        for attr in ("origin", "x_axis", "y_axis", "z_axis"):
            vec = getattr(self, attr)
            if len(vec) != 3:
                raise ValueError(f"Frame3D.{attr} must have 3 elements")
            normed = tuple(float(canonical_float(c)) for c in vec)
            object.__setattr__(self, attr, normed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "origin": list(self.origin),
            "x_axis": list(self.x_axis),
            "y_axis": list(self.y_axis),
            "z_axis": list(self.z_axis),
        }


@dataclass(frozen=True)
class ParameterProvenance:
    """Tracks where a parameter value originated and whether it is frozen."""

    name: str
    value: float | int | str | bool
    unit: str = MM_UNIT
    source: str = "spec"
    frozen: bool = False
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": self.value,
            "unit": self.unit,
            "source": self.source,
            "frozen": self.frozen,
            "note": self.note,
        }


@dataclass(frozen=True)
class GeometryMetrics:
    """Standardized B-Rep metrics for equivalence & verification checks."""

    volume_mm3: float
    area_mm2: float
    bbox_min_mm: tuple[float, float, float]
    bbox_max_mm: tuple[float, float, float]
    com_mm: tuple[float, float, float]
    solid_count: int
    face_count: int
    edge_count: int
    vertex_count: int
    is_valid: bool
    is_closed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "volume_mm3": round(self.volume_mm3, 6),
            "area_mm2": round(self.area_mm2, 6),
            "bbox_min_mm": [round(v, 6) for v in self.bbox_min_mm],
            "bbox_max_mm": [round(v, 6) for v in self.bbox_max_mm],
            "com_mm": [round(v, 6) for v in self.com_mm],
            "solid_count": self.solid_count,
            "face_count": self.face_count,
            "edge_count": self.edge_count,
            "vertex_count": self.vertex_count,
            "is_valid": self.is_valid,
            "is_closed": self.is_closed,
        }


def _ensure_freecad_paths() -> None:
    for p in ("/usr/lib/freecad-python3/lib", "/usr/lib/freecad/lib", "/usr/share/freecad/Mod"):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


def detect_kernels() -> dict[str, Any]:
    """Probe available 3D CAD kernels honestly without fabricating availability."""
    info: dict[str, Any] = {
        "freecad_occt": {"available": False, "version": None},
        "build123d": {"available": False, "version": None},
    }
    _ensure_freecad_paths()
    try:
        import FreeCAD  # type: ignore
        import Part  # type: ignore  # noqa: F401

        ver = ".".join(str(x) for x in FreeCAD.Version()[:3])
        info["freecad_occt"] = {"available": True, "version": f"FreeCAD-{ver}"}
    except Exception:
        pass
    try:
        import build123d  # type: ignore

        info["build123d"] = {
            "available": True,
            "version": getattr(build123d, "__version__", "unknown"),
        }
    except Exception:
        pass
    return info


def _vec_xyz(v: Any) -> tuple[float, float, float]:
    """Extract (x, y, z) floats from a vector-like object without eager subscripting."""
    if hasattr(v, "X") and hasattr(v, "Y") and hasattr(v, "Z"):
        return (float(v.X), float(v.Y), float(v.Z))
    if hasattr(v, "x") and hasattr(v, "y") and hasattr(v, "z"):
        return (float(v.x), float(v.y), float(v.z))
    x, y, z = tuple(v)[:3]
    return (float(x), float(y), float(z))


def _unit_vec3(v: Sequence[float]) -> tuple[float, float, float]:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-12:
        raise ValueError(f"Zero-length direction vector: {v!r}")
    return (x / n, y / n, z / n)


def _canonical_positive_axis(axis: Sequence[float]) -> tuple[float, float, float]:
    """Canonicalize an axis direction so its dominant component is positive (+Z > +X > +Y)."""
    ux, uy, uz = _unit_vec3(axis)
    ax, ay, az = abs(ux), abs(uy), abs(uz)
    if az >= ax and az >= ay:
        return (-ux, -uy, -uz) if uz < 0.0 else (ux, uy, uz)
    if ax >= ay:
        return (-ux, -uy, -uz) if ux < 0.0 else (ux, uy, uz)
    return (-ux, -uy, -uz) if uy < 0.0 else (ux, uy, uz)


_CURVED_SWEEP_EPS_MM = 0.15


def _triangle_slab_swept_polygons(
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
    u: tuple[float, float, float],
    delta_eps: float = _CURVED_SWEEP_EPS_MM,
    normal_tol: float = 1e-9,
) -> list[list[tuple[float, float, float]]] | None:
    """Return conservative thickness-2*delta_eps slab faces non-parallel to sweep dir `u`.

    Returns `None` for degenerate triangles (area ~ 0). For non-degenerate triangles:
    - Offsets edges outward in-plane by `delta_eps` with bounded corner joins.
    - Offsets along -tn*delta_eps (inner cap) and +tn*delta_eps (outer cap).
    - Emits both caps when |tn·u| > normal_tol, and any side quad (I_a,I_b,O_b,O_a)
      when |qn·u| > normal_tol (ensuring grazing silhouette coverage).
    """
    e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
    nx = e1y * e2z - e1z * e2y
    ny = e1z * e2x - e1x * e2z
    nz = e1x * e2y - e1y * e2x
    n_len = math.sqrt(nx * nx + ny * ny + nz * nz)
    if n_len <= 1e-12:
        return None
    tnx, tny, tnz = nx / n_len, ny / n_len, nz / n_len

    # Offset each edge by epsilon. At every corner insert a tangent
    # perpendicular to the exterior bisector to avoid long miter spikes.
    points = (p0, p1, p2)
    normals = []
    for a, b in zip(points, (p1, p2, p0)):
        x, y, z = (b[j] - a[j] for j in range(3))
        normals.append(_unit_vec3((y*tnz - z*tny, z*tnx - x*tnz, x*tny - y*tnx)))
    inner, outer = [], []
    normal = (tnx, tny, tnz)
    for i, vertex in enumerate(points):
        left, right = normals[i-1], normals[i]
        bisector = _unit_vec3(tuple(l + r for l, r in zip(left, right)))
        for edge in (left, right):
            scale = delta_eps / (1.0 + sum(a*b for a, b in zip(edge, bisector)))
            pt = tuple(vertex[j] + scale * (edge[j] + bisector[j]) for j in range(3))
            inner.append(tuple(x - delta_eps*n for x, n in zip(pt, normal)))
            outer.append(tuple(x + delta_eps*n for x, n in zip(pt, normal)))

    polys: list[list[tuple[float, float, float]]] = []
    if abs(tnx * u[0] + tny * u[1] + tnz * u[2]) > normal_tol:
        polys.extend((inner, outer))

    for a in range(len(inner)):
        b = (a + 1) % len(inner)
        ex = outer[b][0] - outer[a][0]
        ey = outer[b][1] - outer[a][1]
        ez = outer[b][2] - outer[a][2]
        if ex * ex + ey * ey + ez * ez <= 1e-18:
            continue
        qnx = ey * tnz - ez * tny
        qny = ez * tnx - ex * tnz
        qnz = ex * tny - ey * tnx
        q_len = math.sqrt(qnx * qnx + qny * qny + qnz * qnz)
        if q_len <= 1e-12:
            continue
        if abs((qnx * u[0] + qny * u[1] + qnz * u[2]) / q_len) > normal_tol:
            polys.append([inner[a], inner[b], outer[b], outer[a]])
    return polys


class FreeCADOCCTBackend:
    """Live headless OpenCASCADE backend via FreeCAD Part module (LGPL runtime boundary)."""

    backend_id = "freecad_occt"

    def __init__(self) -> None:
        _ensure_freecad_paths()
        import FreeCAD  # type: ignore
        import Part  # type: ignore

        self.FreeCAD = FreeCAD
        self.Part = Part
        ver = ".".join(str(x) for x in FreeCAD.Version()[:3])
        self.backend_version = f"FreeCAD-{ver}"
        self.version = self.backend_version

    def vec(
        self,
        x: float | Sequence[float],
        y: float | None = None,
        z: float | None = None,
    ) -> Any:
        if y is None and z is None and not isinstance(x, (int, float)):
            return self.FreeCAD.Vector(float(x[0]), float(x[1]), float(x[2]))
        return self.FreeCAD.Vector(
            float(x),  # type: ignore[arg-type]
            float(y if y is not None else 0.0),
            float(z if z is not None else 0.0),
        )

    def make_box(
        self,
        length: float,
        width: float,
        height: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
    ) -> Any:
        return self.Part.makeBox(float(length), float(width), float(height), self.vec(origin))

    def make_cylinder(
        self,
        radius: float,
        height: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
        axis: Sequence[float] = (0.0, 0.0, 1.0),
    ) -> Any:
        return self.Part.makeCylinder(
            float(radius), float(height), self.vec(origin), self.vec(axis)
        )

    def make_cone(
        self,
        r1: float,
        r2: float,
        height: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
        axis: Sequence[float] = (0.0, 0.0, 1.0),
    ) -> Any:
        return self.Part.makeCone(
            float(r1), float(r2), float(height), self.vec(origin), self.vec(axis)
        )

    def cut(self, base: Any, tools: Sequence[Any]) -> Any:
        if not tools:
            return base
        if len(tools) == 1:
            return base.cut(tools[0])
        return base.cut(self.Part.makeCompound(list(tools)))

    def fuse(self, shapes: Sequence[Any]) -> Any:
        if not shapes:
            raise ValueError("Cannot fuse empty shape sequence")
        acc = shapes[0]
        for s in shapes[1:]:
            acc = acc.fuse(s)
        return acc

    def common(self, a: Any, b: Any) -> Any:
        return a.common(b)

    def make_compound(self, shapes: Sequence[Any]) -> Any:
        return self.Part.makeCompound(list(shapes))

    def translate(self, shape: Any, delta: Sequence[float]) -> Any:
        copied = shape.copy()
        copied.translate(self.vec(delta))
        return copied

    def rotate(
        self,
        shape: Any,
        axis: Sequence[float],
        angle_deg: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
    ) -> Any:
        copied = shape.copy()
        copied.rotate(self.vec(origin), self.vec(axis), float(angle_deg))
        return copied

    def export_step(self, shape: Any, path: str | Path) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        shape.exportStep(str(out))
        return out

    def import_step(self, path: str | Path) -> Any:
        shape = self.Part.Shape()
        shape.read(str(path))
        return shape

    def export_stl(self, shape: Any, path: str | Path, linear_deflection: float = 0.05) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        shape.exportStl(str(out), float(linear_deflection))
        return out

    def compute_metrics(self, shape: Any) -> GeometryMetrics:
        bb = shape.BoundBox
        solids = list(shape.Solids)
        vol = float(shape.Volume) if solids else 0.0
        area = float(shape.Area)
        if solids and vol > 0.0:
            if hasattr(shape, "CenterOfMass"):
                com_v = shape.CenterOfMass
                com = (float(com_v.x), float(com_v.y), float(com_v.z))
            else:
                wx = wy = wz = wsum = 0.0
                for s in solids:
                    sv = float(s.Volume)
                    if sv > 0.0 and hasattr(s, "CenterOfMass"):
                        sc = s.CenterOfMass
                        wx += sv * float(sc.x)
                        wy += sv * float(sc.y)
                        wz += sv * float(sc.z)
                        wsum += sv
                com = (wx / wsum, wy / wsum, wz / wsum) if wsum > 0.0 else (
                    0.5 * (float(bb.XMin) + float(bb.XMax)),
                    0.5 * (float(bb.YMin) + float(bb.YMax)),
                    0.5 * (float(bb.ZMin) + float(bb.ZMax)),
                )
        else:
            com = (
                0.5 * (float(bb.XMin) + float(bb.XMax)),
                0.5 * (float(bb.YMin) + float(bb.YMax)),
                0.5 * (float(bb.ZMin) + float(bb.ZMax)),
            )
        is_closed = bool(all(s.isClosed() for s in solids)) if solids else False
        return GeometryMetrics(
            volume_mm3=vol,
            area_mm2=area,
            bbox_min_mm=(float(bb.XMin), float(bb.YMin), float(bb.ZMin)),
            bbox_max_mm=(float(bb.XMax), float(bb.YMax), float(bb.ZMax)),
            com_mm=com,
            solid_count=len(solids),
            face_count=len(shape.Faces),
            edge_count=len(shape.Edges),
            vertex_count=len(shape.Vertexes),
            is_valid=bool(shape.isValid()),
            is_closed=is_closed,
        )

    def boolean_symmetric_diff_volume(self, shape_a: Any, shape_b: Any) -> dict[str, float]:
        only_a = shape_a.cut(shape_b)
        only_b = shape_b.cut(shape_a)
        inter = shape_a.common(shape_b)
        v_a = float(shape_a.Volume)
        v_b = float(shape_b.Volume)
        v_only_a = float(only_a.Volume)
        v_only_b = float(only_b.Volume)
        v_inter = float(inter.Volume)
        v_sym = v_only_a + v_only_b
        v_union = v_a + v_b - v_inter
        iou = (v_inter / v_union) if v_union > 1e-12 else 0.0
        return {
            "vol_a_mm3": v_a,
            "vol_b_mm3": v_b,
            "only_a_mm3": v_only_a,
            "only_b_mm3": v_only_b,
            "symdiff_mm3": v_sym,
            "intersection_mm3": v_inter,
            "iou_3d": iou,
        }

    def dist_to_shape(self, shape_a: Any, shape_b: Any) -> float:
        dist, _, _ = shape_a.distToShape(shape_b)
        return float(dist)

    def tessellate(self, shape: Any, deflection: float = 0.05) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
        verts, tris = shape.tessellate(float(deflection))
        return [(float(v.x), float(v.y), float(v.z)) for v in verts], [
            (int(t[0]), int(t[1]), int(t[2])) for t in tris
        ]

    def stl_to_solid(self, stl_path: str | Path, tol: float = 0.05) -> Any:
        """Convert a watertight STL mesh into a real OCCT B-Rep Solid for true 3D Boolean IoU."""
        import Mesh

        mesh = Mesh.Mesh(str(stl_path))
        shape = self.Part.Shape()
        shape.makeShapeFromMesh(mesh.Topology, float(tol))
        shell = self.Part.makeShell(shape.Faces)
        solid = self.Part.makeSolid(shell)
        if solid.Volume < 0.0:
            solid.reverse()
        return solid

    def shape_volume(self, shape: Any) -> float:
        return float(shape.Volume)

    def shape_bbox(self, shape: Any) -> tuple[float, float, float, float, float, float]:
        bb = shape.BoundBox
        return (
            float(bb.XMin),
            float(bb.YMin),
            float(bb.ZMin),
            float(bb.XMax),
            float(bb.YMax),
            float(bb.ZMax),
        )

    def shape_is_valid(self, shape: Any) -> bool:
        return bool(shape.isValid())

    def swept_face_prisms(self, shape: Any, delta: Sequence[float]) -> list[Any]:
        """Build conservative swept 3D prism solids for all non-parallel faces translated by `delta`."""
        if shape is None:
            return []
        dx, dy, dz = float(delta[0]), float(delta[1]), float(delta[2])
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length <= 1e-9:
            return []
        u = (dx / length, dy / length, dz / length)
        d_vec = self.FreeCAD.Vector(dx, dy, dz)
        delta_eps = _CURVED_SWEEP_EPS_MM
        prisms: list[Any] = []
        for f in shape.Faces:
            area = float(f.Area)
            if area <= 1e-6:
                continue
            surf = f.Surface
            tid = getattr(surf, "TypeId", "")
            if tid == "Part::GeomPlane":
                try:
                    u0, u1, v0, v1 = f.ParameterRange
                    n = f.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
                except Exception:
                    n = f.normalAt(0.0, 0.0)
                nx, ny, nz = float(n.x), float(n.y), float(n.z)
                n_len = math.sqrt(nx * nx + ny * ny + nz * nz)
                if n_len <= 1e-12:
                    raise RuntimeError("Conservative swept prism failed on planar face")
                if abs((nx * u[0] + ny * u[1] + nz * u[2]) / n_len) <= 1e-7:
                    continue
                try:
                    prism = f.extrude(d_vec)
                except Exception as exc:
                    raise RuntimeError("Conservative swept prism failed on planar face") from exc
                if prism is None or not bool(prism.isValid()) or float(prism.Volume) <= 1e-9:
                    raise RuntimeError("Conservative swept prism failed on planar face")
                prisms.append(prism)
            else:
                try:
                    verts, tris = f.tessellate(delta_eps)
                except Exception as exc:
                    raise RuntimeError("Conservative swept prism failed on curved face") from exc
                if not verts or not tris:
                    raise RuntimeError("Conservative swept prism failed on curved face: empty tessellation")
                v_xyz = [_vec_xyz(v) for v in verts]
                for t in tris:
                    i0, i1, i2 = int(t[0]), int(t[1]), int(t[2])
                    polys = _triangle_slab_swept_polygons(v_xyz[i0], v_xyz[i1], v_xyz[i2], u, delta_eps=delta_eps)
                    if not polys:
                        raise RuntimeError("Cannot certify degenerate sweep triangle")
                    for poly in polys:
                        try:
                            pts = [self.FreeCAD.Vector(px, py, pz) for px, py, pz in poly]
                            pts.append(pts[0])
                            patch_face = self.Part.Face(self.Part.makePolygon(pts))
                            prism = patch_face.extrude(d_vec)
                        except Exception as exc:
                            raise RuntimeError("Conservative swept prism failed on curved face") from exc
                        if (
                            prism is None
                            or bool(prism.isNull())
                            or len(prism.Solids) == 0
                            or not bool(prism.isClosed())
                            or float(prism.Volume) <= 1e-9
                        ):
                            raise RuntimeError("Conservative swept prism failed on curved face")
                        prisms.append(prism)
        return prisms

    def chamfer_circular_edges(
        self,
        shape: Any,
        dist: float,
        z_center: float,
        radius: float,
        z_tol: float = 1e-3,
        r_tol: float = 1e-2,
    ) -> Any:
        target_edges = []
        for edge in shape.Edges:
            curve = edge.Curve
            if getattr(curve, "TypeId", "") == "Part::GeomCircle":
                c = curve.Center
                if abs(float(c.z) - float(z_center)) <= z_tol and abs(float(curve.Radius) - float(radius)) <= r_tol:
                    target_edges.append(edge)
        if not target_edges:
            raise ValueError("No matching circular edge found for chamfer")
        return shape.makeChamfer(float(dist), target_edges)

    def extract_cylindrical_faces(self, shape: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for face in shape.Faces:
            surf = face.Surface
            if getattr(surf, "TypeId", "") == "Part::GeomCylinder":
                c = surf.Center
                a = surf.Axis
                out.append(
                    {
                        "center": (float(c.x), float(c.y), float(c.z)),
                        "axis": _unit_vec3((float(a.x), float(a.y), float(a.z))),
                        "radius": float(surf.Radius),
                        "area": float(face.Area),
                    }
                )
        return out

    def extract_circular_edges(self, shape: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for edge in shape.Edges:
            curve = edge.Curve
            if getattr(curve, "TypeId", "") == "Part::GeomCircle":
                c = curve.Center
                out.append(
                    {
                        "center": (float(c.x), float(c.y), float(c.z)),
                        "radius": float(curve.Radius),
                        "is_closed": bool(edge.isClosed()),
                    }
                )
        return out

    def extract_topology_descriptors(self, shape: Any) -> dict[str, list[dict[str, Any]]]:
        raw_faces = list(shape.Faces)
        raw_edges = list(shape.Edges)
        raw_vertices = list(shape.Vertexes)

        edge_to_faces: dict[int, list[str]] = {}
        face_to_edge_ids: dict[str, list[str]] = {}
        edge_id_by_hash: dict[int, str] = {}

        for e_idx, edge in enumerate(raw_edges):
            eh = edge.hashCode()
            if eh in edge_id_by_hash:
                continue
            eid = f"E{e_idx}"
            edge_id_by_hash[eh] = eid
            edge_to_faces[eh] = []

        for f_idx, face in enumerate(raw_faces):
            fid = f"F{f_idx}"
            face_to_edge_ids[fid] = []
            for edge in face.Edges:
                eh = edge.hashCode()
                if eh in edge_id_by_hash:
                    eid = edge_id_by_hash[eh]
                    if eid not in face_to_edge_ids[fid]:
                        face_to_edge_ids[fid].append(eid)
                    if fid not in edge_to_faces[eh]:
                        edge_to_faces[eh].append(fid)

        edges_desc: list[dict[str, Any]] = []
        seen_eh: set[int] = set()
        for edge in raw_edges:
            eh = edge.hashCode()
            if eh in seen_eh:
                continue
            seen_eh.add(eh)
            eid = edge_id_by_hash[eh]
            curve = edge.Curve
            tid = getattr(curve, "TypeId", "")
            ctype = "OTHER"
            center: tuple[float, float, float] | None = None
            axis: tuple[float, float, float] | None = None
            radius: float | None = None
            if tid == "Part::GeomCircle":
                ctype = "CIRCLE"
                c = curve.Center
                a = curve.Axis
                center = (float(c.x), float(c.y), float(c.z))
                axis = _unit_vec3((float(a.x), float(a.y), float(a.z)))
                radius = float(curve.Radius)
            elif tid == "Part::GeomLine":
                ctype = "LINE"
                d = curve.Direction
                axis = _unit_vec3((float(d.x), float(d.y), float(d.z)))
            elif tid == "Part::GeomEllipse":
                ctype = "ELLIPSE"
            elif "BSpline" in tid:
                ctype = "BSPLINE"
            edges_desc.append(
                {
                    "id": eid,
                    "curve_type": ctype,
                    "length": float(edge.Length),
                    "is_closed": bool(edge.isClosed()),
                    "center": center,
                    "axis": axis,
                    "radius": radius,
                    "bbox": self.shape_bbox(edge),
                    "incident_face_ids": list(edge_to_faces[eh]),
                }
            )

        faces_desc: list[dict[str, Any]] = []
        for f_idx, face in enumerate(raw_faces):
            fid = f"F{f_idx}"
            surf = face.Surface
            tid = getattr(surf, "TypeId", "")
            com = face.CenterOfMass
            centroid = (float(com.x), float(com.y), float(com.z))
            area = float(face.Area)
            verts = [(float(v.X), float(v.Y), float(v.Z)) for v in face.Vertexes]

            stype = "OTHER"
            normal: tuple[float, float, float] | None = None
            axis: tuple[float, float, float] | None = None
            origin = centroid
            radius: float | None = None
            axial_span: tuple[float, float] | None = None
            concave: bool | None = None

            if tid == "Part::GeomPlane":
                stype = "PLANE"
                u0, u1, v0, v1 = face.ParameterRange
                n = face.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
                normal = _unit_vec3((float(n.x), float(n.y), float(n.z)))
                axis = normal
                p = surf.Position
                origin = (float(p.x), float(p.y), float(p.z))
            elif tid == "Part::GeomCylinder":
                stype = "CYLINDER"
                a = surf.Axis
                c = surf.Center
                c_ax = _canonical_positive_axis((float(a.x), float(a.y), float(a.z)))
                axis = c_ax
                origin = (float(c.x), float(c.y), float(c.z))
                radius = float(surf.Radius)
                if verts:
                    projs = [v[0] * c_ax[0] + v[1] * c_ax[1] + v[2] * c_ax[2] for v in verts]
                    axial_span = (min(projs), max(projs))
                u0, u1, v0, v1 = face.ParameterRange
                um, vm = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
                pt_v = face.valueAt(um, vm)
                n_v = face.normalAt(um, vm)
                pt = (float(pt_v.x), float(pt_v.y), float(pt_v.z))
                n_out = (float(n_v.x), float(n_v.y), float(n_v.z))
                rel = (pt[0] - origin[0], pt[1] - origin[1], pt[2] - origin[2])
                ax_comp = rel[0] * c_ax[0] + rel[1] * c_ax[1] + rel[2] * c_ax[2]
                rad_vec = (rel[0] - ax_comp * c_ax[0], rel[1] - ax_comp * c_ax[1], rel[2] - ax_comp * c_ax[2])
                concave = (n_out[0] * rad_vec[0] + n_out[1] * rad_vec[1] + n_out[2] * rad_vec[2]) < 0.0
            elif tid == "Part::GeomCone":
                stype = "CONE"
                a = surf.Axis
                axis = _unit_vec3((float(a.x), float(a.y), float(a.z)))
            elif tid == "Part::GeomTorus":
                stype = "TORUS"
                a = surf.Axis
                axis = _unit_vec3((float(a.x), float(a.y), float(a.z)))
                radius = float(surf.MajorRadius)
            elif tid == "Part::GeomSphere":
                stype = "SPHERE"
                radius = float(surf.Radius)
            elif "BSpline" in tid:
                stype = "BSPLINE"

            faces_desc.append(
                {
                    "id": fid,
                    "surface_type": stype,
                    "area": area,
                    "center_of_mass": centroid,
                    "bbox": self.shape_bbox(face),
                    "normal": normal,
                    "axis": axis,
                    "origin": origin,
                    "radius": radius,
                    "axial_span": axial_span,
                    "concave": concave,
                    "vertices": verts,
                    "edge_ids": list(face_to_edge_ids[fid]),
                }
            )

        verts_desc = [
            {"id": f"V{v_idx}", "coords": (float(v.X), float(v.Y), float(v.Z))}
            for v_idx, v in enumerate(raw_vertices)
        ]
        return {"faces": faces_desc, "edges": edges_desc, "vertices": verts_desc}


class Build123dOCPBackend:
    """Portable OCCT backend adapter for Python 3.12 + build123d / cadquery-ocp-novtk CI."""

    backend_id = "build123d_ocp"

    def __init__(self) -> None:
        import build123d as b3d

        self.b3d = b3d
        self.backend_version = f"build123d-{getattr(b3d, '__version__', 'unknown')}"
        self.version = self.backend_version

    @staticmethod
    def _safe_shape_volume(shape: Any) -> float:
        if shape is None:
            return 0.0
        if isinstance(shape, (list, tuple)):
            return float(sum((Build123dOCPBackend._safe_shape_volume(item) for item in shape), 0.0))
        if hasattr(shape, "solids") and not list(shape.solids()):
            return 0.0
        return float(shape.volume)

    @staticmethod
    def _cylinder_radius(face: Any) -> float:
        """Trimmed cylinders may lack a build123d radius despite their analytic surface."""
        radius = face.radius
        if radius is None:
            from OCP.BRepAdaptor import BRepAdaptor_Surface

            radius = BRepAdaptor_Surface(face.wrapped).Cylinder().Radius()
        return float(radius)

    @staticmethod
    def _cylinder_axis_and_center(
        face: Any,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
        """Return (axis_origin, unit_axis_dir, axial_midpoint_on_axis) for a cylindrical face."""
        if hasattr(face, "axis_of_rotation") and face.axis_of_rotation is not None:
            ax_obj = face.axis_of_rotation
            pos = _vec_xyz(ax_obj.position)
            direction = _unit_vec3(_vec_xyz(ax_obj.direction))
        else:
            from OCP.BRepAdaptor import BRepAdaptor_Surface

            cyl = BRepAdaptor_Surface(face.wrapped).Cylinder()
            ax = cyl.Axis()
            pos = _vec_xyz(ax.Location())
            direction = _unit_vec3(_vec_xyz(ax.Direction()))

        sample_pts: list[tuple[float, float, float]] = []
        if hasattr(face, "vertices"):
            sample_pts = [_vec_xyz(v) for v in face.vertices()]
        if not sample_pts and hasattr(face, "bounding_box"):
            bb = face.bounding_box()
            bmin = _vec_xyz(bb.min)
            bmax = _vec_xyz(bb.max)
            sample_pts = [
                (x, y, z)
                for x in (bmin[0], bmax[0])
                for y in (bmin[1], bmax[1])
                for z in (bmin[2], bmax[2])
            ]
        if sample_pts:
            ts = [
                (p[0] - pos[0]) * direction[0]
                + (p[1] - pos[1]) * direction[1]
                + (p[2] - pos[2]) * direction[2]
                for p in sample_pts
            ]
            t_mid = 0.5 * (min(ts) + max(ts))
            center = (
                pos[0] + t_mid * direction[0],
                pos[1] + t_mid * direction[1],
                pos[2] + t_mid * direction[2],
            )
        else:
            center = pos
        return pos, direction, center

    def vec(
        self,
        x: float | Sequence[float],
        y: float | None = None,
        z: float | None = None,
    ) -> Any:
        if y is None and z is None and not isinstance(x, (int, float)):
            vx, vy, vz = _vec_xyz(x)
            return self.b3d.Vector(vx, vy, vz)
        return self.b3d.Vector(
            float(x),  # type: ignore[arg-type]
            float(y if y is not None else 0.0),
            float(z if z is not None else 0.0),
        )

    def make_box(
        self,
        length: float,
        width: float,
        height: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
    ) -> Any:
        s = self.b3d.Solid.make_box(float(length), float(width), float(height))
        return s.moved(self.b3d.Location(tuple(float(c) for c in origin)))

    def make_cylinder(
        self,
        radius: float,
        height: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
        axis: Sequence[float] = (0.0, 0.0, 1.0),
    ) -> Any:
        plane = self.b3d.Plane(origin=tuple(float(c) for c in origin), z_dir=tuple(float(c) for c in axis))
        return self.b3d.Solid.make_cylinder(float(radius), float(height), plane=plane)

    def make_cone(
        self,
        r1: float,
        r2: float,
        height: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
        axis: Sequence[float] = (0.0, 0.0, 1.0),
    ) -> Any:
        plane = self.b3d.Plane(origin=tuple(float(c) for c in origin), z_dir=tuple(float(c) for c in axis))
        return self.b3d.Solid.make_cone(float(r1), float(r2), float(height), plane=plane)

    def cut(self, base: Any, tools: Sequence[Any]) -> Any:
        if base is None:
            return None
        acc = base
        for t in tools:
            if t is None:
                continue
            acc = acc - t
            if acc is None:
                return None
        return acc

    def fuse(self, shapes: Sequence[Any]) -> Any:
        if not shapes:
            raise ValueError("Cannot fuse empty shape sequence")
        acc = shapes[0]
        for s in shapes[1:]:
            acc = acc + s
        return acc

    def common(self, a: Any, b: Any) -> Any:
        if a is None or b is None:
            return None
        return a & b

    def make_compound(self, shapes: Sequence[Any]) -> Any:
        return self.b3d.Compound(children=list(shapes))

    def translate(self, shape: Any, delta: Sequence[float]) -> Any:
        return shape.moved(self.b3d.Location(tuple(float(c) for c in delta)))

    def rotate(
        self,
        shape: Any,
        axis: Sequence[float],
        angle_deg: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
    ) -> Any:
        rot_axis = self.b3d.Axis(tuple(float(c) for c in origin), tuple(float(c) for c in axis))
        return shape.rotate(rot_axis, float(angle_deg))

    def export_step(self, shape: Any, path: str | Path) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.b3d.export_step(shape, str(out))
        return out

    def import_step(self, path: str | Path) -> Any:
        return self.b3d.import_step(str(path))

    def export_stl(self, shape: Any, path: str | Path, linear_deflection: float = 0.05) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.b3d.export_stl(shape, str(out), tolerance=float(linear_deflection))
        return out

    def compute_metrics(self, shape: Any) -> GeometryMetrics:
        if shape is None:
            return GeometryMetrics(
                volume_mm3=0.0,
                area_mm2=0.0,
                bbox_min_mm=(0.0, 0.0, 0.0),
                bbox_max_mm=(0.0, 0.0, 0.0),
                com_mm=(0.0, 0.0, 0.0),
                solid_count=0,
                face_count=0,
                edge_count=0,
                vertex_count=0,
                is_valid=False,
                is_closed=False,
            )
        bb = shape.bounding_box()
        solids = list(shape.solids())
        vol = self._safe_shape_volume(shape)
        area = float(shape.area)
        c = shape.center()
        return GeometryMetrics(
            volume_mm3=vol,
            area_mm2=area,
            bbox_min_mm=(float(bb.min.X), float(bb.min.Y), float(bb.min.Z)),
            bbox_max_mm=(float(bb.max.X), float(bb.max.Y), float(bb.max.Z)),
            com_mm=(float(c.X), float(c.Y), float(c.Z)),
            solid_count=len(solids),
            face_count=len(shape.faces()),
            edge_count=len(shape.edges()),
            vertex_count=len(shape.vertices()),
            is_valid=bool(shape.is_valid),
            is_closed=bool(all(s.is_valid for s in solids)) if solids else False,
        )

    def boolean_symmetric_diff_volume(self, shape_a: Any, shape_b: Any) -> dict[str, float]:
        only_a = shape_a - shape_b
        only_b = shape_b - shape_a
        inter = shape_a & shape_b
        v_a = self._safe_shape_volume(shape_a)
        v_b = self._safe_shape_volume(shape_b)
        v_oa = self._safe_shape_volume(only_a)
        v_ob = self._safe_shape_volume(only_b)
        v_in = self._safe_shape_volume(inter)
        v_sym = v_oa + v_ob
        v_union = v_a + v_b - v_in
        return {
            "vol_a_mm3": v_a,
            "vol_b_mm3": v_b,
            "only_a_mm3": v_oa,
            "only_b_mm3": v_ob,
            "symdiff_mm3": v_sym,
            "intersection_mm3": v_in,
            "iou_3d": (v_in / v_union) if v_union > 1e-12 else 0.0,
        }

    def dist_to_shape(self, shape_a: Any, shape_b: Any) -> float:
        return float(shape_a.distance_to(shape_b))

    def tessellate(
        self,
        shape: Any,
        deflection: float = 0.05,
    ) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
        verts, tris = shape.tessellate(float(deflection))
        verts_out = [_vec_xyz(v) for v in verts]
        tris_out = [(int(t[0]), int(t[1]), int(t[2])) for t in tris]
        return verts_out, tris_out

    def stl_to_solid(self, stl_path: str | Path, tol: float = 0.05) -> Any:
        """Convert a watertight STL mesh into a real OCCT B-Rep Solid via OCP."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
        from OCP.StlAPI import StlAPI_Reader
        from OCP.TopoDS import TopoDS, TopoDS_Shape

        reader = StlAPI_Reader()
        raw = TopoDS_Shape()
        if not reader.Read(raw, str(stl_path)):
            raise ValueError(f"Failed to read STL file: {stl_path}")
        sewing = BRepBuilderAPI_Sewing(float(tol))
        sewing.Add(raw)
        sewing.Perform()
        shell_cast = getattr(TopoDS, "Shell", None) or getattr(TopoDS, "Shell_s")
        shell = shell_cast(sewing.SewedShape())
        maker = BRepBuilderAPI_MakeSolid(shell)
        if not maker.IsDone():
            raise RuntimeError("STL shell could not form a valid closed solid")
        solid = self.b3d.Solid(maker.Solid())
        if float(solid.volume) < 0.0:
            solid = self.b3d.Solid(solid.wrapped.Reversed())
        return solid

    def shape_volume(self, shape: Any) -> float:
        return self._safe_shape_volume(shape)

    def shape_bbox(self, shape: Any) -> tuple[float, float, float, float, float, float]:
        bb = shape.bounding_box()
        return (
            float(bb.min.X),
            float(bb.min.Y),
            float(bb.min.Z),
            float(bb.max.X),
            float(bb.max.Y),
            float(bb.max.Z),
        )

    def shape_is_valid(self, shape: Any) -> bool:
        if shape is None:
            return False
        return bool(shape.is_valid)

    def swept_face_prisms(self, shape: Any, delta: Sequence[float]) -> list[Any]:
        """Build conservative swept 3D prism solids for all non-parallel faces translated by `delta`."""
        if shape is None:
            return []
        dx, dy, dz = float(delta[0]), float(delta[1]), float(delta[2])
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length <= 1e-9:
            return []
        u = (dx / length, dy / length, dz / length)
        delta_eps = _CURVED_SWEEP_EPS_MM

        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
        from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
        from OCP.gp import gp_Pnt, gp_Vec

        d_vec = gp_Vec(dx, dy, dz)
        prisms: list[Any] = []
        for face in shape.faces():
            area = float(face.area)
            if area <= 1e-6:
                continue
            gt = str(face.geom_type).upper()
            if "PLANE" in gt:
                n = face.normal_at()
                if n is None:
                    raise RuntimeError("Conservative swept prism failed on planar face")
                nx, ny, nz = _vec_xyz(n)
                n_len = math.sqrt(nx * nx + ny * ny + nz * nz)
                if n_len <= 1e-12:
                    raise RuntimeError("Conservative swept prism failed on planar face")
                if abs((nx * u[0] + ny * u[1] + nz * u[2]) / n_len) <= 1e-7:
                    continue
                try:
                    maker = BRepPrimAPI_MakePrism(face.wrapped, d_vec)
                    if not maker.IsDone():
                        raise RuntimeError("Conservative swept prism failed on planar face")
                    prism = self.b3d.Shape.cast(maker.Shape())
                except RuntimeError:
                    raise
                except Exception as exc:
                    raise RuntimeError("Conservative swept prism failed on planar face") from exc
                if prism is None or self._safe_shape_volume(prism) <= 1e-9 or not bool(prism.is_valid):
                    raise RuntimeError("Conservative swept prism failed on planar face")
                prisms.append(prism)
            else:
                try:
                    verts, tris = face.tessellate(delta_eps)
                except Exception as exc:
                    raise RuntimeError("Conservative swept prism failed on curved face") from exc
                if not verts or not tris:
                    raise RuntimeError("Conservative swept prism failed on curved face: empty tessellation")
                v_xyz = [_vec_xyz(v) for v in verts]
                for t in tris:
                    i0, i1, i2 = int(t[0]), int(t[1]), int(t[2])
                    polys = _triangle_slab_swept_polygons(v_xyz[i0], v_xyz[i1], v_xyz[i2], u, delta_eps=delta_eps)
                    if not polys:
                        raise RuntimeError("Cannot certify degenerate sweep triangle")
                    for poly_pts in polys:
                        try:
                            poly = BRepBuilderAPI_MakePolygon()
                            for px, py, pz in poly_pts:
                                poly.Add(gp_Pnt(px, py, pz))
                            poly.Close()
                            if not poly.IsDone():
                                raise RuntimeError("Conservative swept prism failed on curved face")
                            f_maker = BRepBuilderAPI_MakeFace(poly.Wire(), True)
                            if not f_maker.IsDone():
                                raise RuntimeError("Conservative swept prism failed on curved face")
                            p_maker = BRepPrimAPI_MakePrism(f_maker.Face(), d_vec)
                            if not p_maker.IsDone():
                                raise RuntimeError("Conservative swept prism failed on curved face")
                            prism = self.b3d.Shape.cast(p_maker.Shape())
                        except RuntimeError:
                            raise
                        except Exception as exc:
                            raise RuntimeError("Conservative swept prism failed on curved face") from exc
                        if prism is None or self._safe_shape_volume(prism) <= 1e-9 or not bool(prism.is_valid):
                            raise RuntimeError("Conservative swept prism failed on curved face")
                        prisms.append(prism)
        return prisms

    def chamfer_circular_edges(
        self,
        shape: Any,
        dist: float,
        z_center: float,
        radius: float,
        z_tol: float = 1e-3,
        r_tol: float = 1e-2,
    ) -> Any:
        target_edges = []
        for edge in shape.edges():
            gt = str(edge.geom_type).upper()
            if "CIRCLE" in gt:
                c = edge.arc_center
                if abs(float(c.Z) - float(z_center)) <= z_tol and abs(float(edge.radius) - float(radius)) <= r_tol:
                    target_edges.append(edge)
        if not target_edges:
            raise ValueError("No matching circular edge found for chamfer")
        return self.b3d.chamfer(target_edges, length=float(dist))

    def extract_cylindrical_faces(self, shape: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for face in shape.faces():
            gt = str(face.geom_type).upper()
            if "CYLINDER" in gt:
                _, axis_dir, axis_center = self._cylinder_axis_and_center(face)
                out.append(
                    {
                        "center": axis_center,
                        "axis": axis_dir,
                        "radius": self._cylinder_radius(face),
                        "area": float(face.area),
                    }
                )
        return out

    def extract_circular_edges(self, shape: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for edge in shape.edges():
            gt = str(edge.geom_type).upper()
            if "CIRCLE" in gt:
                c = edge.arc_center
                out.append(
                    {
                        "center": (float(c.X), float(c.Y), float(c.Z)),
                        "radius": float(edge.radius),
                        "is_closed": bool(edge.is_closed),
                    }
                )
        return out

    def extract_topology_descriptors(self, shape: Any) -> dict[str, list[dict[str, Any]]]:
        raw_faces = list(shape.faces())
        raw_edges = list(shape.edges())
        raw_vertices = list(shape.vertices())

        edge_to_faces: dict[int, list[str]] = {}
        face_to_edge_ids: dict[str, list[str]] = {}
        edge_id_by_key: dict[int, str] = {}

        for e_idx, edge in enumerate(raw_edges):
            ek = hash(edge.wrapped) if hasattr(edge, "wrapped") else id(edge)
            if ek in edge_id_by_key:
                continue
            eid = f"E{e_idx}"
            edge_id_by_key[ek] = eid
            edge_to_faces[ek] = []

        for f_idx, face in enumerate(raw_faces):
            fid = f"F{f_idx}"
            face_to_edge_ids[fid] = []
            for edge in face.edges():
                ek = hash(edge.wrapped) if hasattr(edge, "wrapped") else id(edge)
                if ek in edge_id_by_key:
                    eid = edge_id_by_key[ek]
                    if eid not in face_to_edge_ids[fid]:
                        face_to_edge_ids[fid].append(eid)
                    if fid not in edge_to_faces[ek]:
                        edge_to_faces[ek].append(fid)

        edges_desc: list[dict[str, Any]] = []
        seen_ek: set[int] = set()
        for edge in raw_edges:
            ek = hash(edge.wrapped) if hasattr(edge, "wrapped") else id(edge)
            if ek in seen_ek:
                continue
            seen_ek.add(ek)
            eid = edge_id_by_key[ek]
            gt = str(edge.geom_type).upper()
            ctype = "OTHER"
            center: tuple[float, float, float] | None = None
            axis: tuple[float, float, float] | None = None
            radius: float | None = None
            if "CIRCLE" in gt:
                ctype = "CIRCLE"
                c = edge.arc_center
                center = (float(c.X), float(c.Y), float(c.Z))
                if hasattr(edge, "axis_of_rotation"):
                    d = edge.axis_of_rotation.direction
                    axis = _unit_vec3((float(d.X), float(d.Y), float(d.Z)))
                radius = float(edge.radius)
            elif "LINE" in gt:
                ctype = "LINE"
                if hasattr(edge, "tangent_at"):
                    t = edge.tangent_at(0.5)
                    axis = _unit_vec3((float(t.X), float(t.Y), float(t.Z)))
            elif "ELLIPSE" in gt:
                ctype = "ELLIPSE"
            elif "BSPLINE" in gt or "SPLINE" in gt:
                ctype = "BSPLINE"
            edges_desc.append(
                {
                    "id": eid,
                    "curve_type": ctype,
                    "length": float(edge.length),
                    "is_closed": bool(edge.is_closed),
                    "center": center,
                    "axis": axis,
                    "radius": radius,
                    "bbox": self.shape_bbox(edge),
                    "incident_face_ids": list(edge_to_faces[ek]),
                }
            )

        faces_desc: list[dict[str, Any]] = []
        for f_idx, face in enumerate(raw_faces):
            fid = f"F{f_idx}"
            gt = str(face.geom_type).upper()
            com = face.center()
            centroid = (float(com.X), float(com.Y), float(com.Z))
            area = float(face.area)
            verts = [(float(v.X), float(v.Y), float(v.Z)) for v in face.vertices()]

            stype = "OTHER"
            normal: tuple[float, float, float] | None = None
            axis: tuple[float, float, float] | None = None
            origin = centroid
            radius: float | None = None
            axial_span: tuple[float, float] | None = None
            concave: bool | None = None

            if "PLANE" in gt:
                stype = "PLANE"
                n = face.normal_at()
                normal = _unit_vec3((float(n.X), float(n.Y), float(n.Z)))
                axis = normal
                p = face.position_at(0.5, 0.5)
                origin = (float(p.X), float(p.Y), float(p.Z))
            elif "CYLINDER" in gt:
                stype = "CYLINDER"
                axis_pos, axis_dir, axis_center = self._cylinder_axis_and_center(face)
                c_ax = _canonical_positive_axis(axis_dir)
                axis = c_ax
                origin = axis_pos
                centroid = axis_center
                radius = self._cylinder_radius(face)
                if verts:
                    projs = [v[0] * c_ax[0] + v[1] * c_ax[1] + v[2] * c_ax[2] for v in verts]
                    axial_span = (min(projs), max(projs))
                pt_v = face.position_at(0.5, 0.5)
                n_v = face.normal_at(pt_v)
                pt = (float(pt_v.X), float(pt_v.Y), float(pt_v.Z))
                n_out = (float(n_v.X), float(n_v.Y), float(n_v.Z))
                rel = (pt[0] - origin[0], pt[1] - origin[1], pt[2] - origin[2])
                ax_comp = rel[0] * c_ax[0] + rel[1] * c_ax[1] + rel[2] * c_ax[2]
                rad_vec = (rel[0] - ax_comp * c_ax[0], rel[1] - ax_comp * c_ax[1], rel[2] - ax_comp * c_ax[2])
                concave = (n_out[0] * rad_vec[0] + n_out[1] * rad_vec[1] + n_out[2] * rad_vec[2]) < 0.0
            elif "CONE" in gt:
                stype = "CONE"
                ax_obj = getattr(face, "axis_of_rotation", None)
                if ax_obj is not None:
                    axis = _unit_vec3(_vec_xyz(ax_obj.direction))
            elif "TORUS" in gt:
                stype = "TORUS"
                ax_obj = getattr(face, "axis_of_rotation", None)
                if ax_obj is not None:
                    axis = _unit_vec3(_vec_xyz(ax_obj.direction))
                radius = float(face.major_radius) if hasattr(face, "major_radius") else None
            elif "SPHERE" in gt:
                stype = "SPHERE"
                radius = float(face.radius)
            elif "BSPLINE" in gt or "SPLINE" in gt:
                stype = "BSPLINE"

            faces_desc.append(
                {
                    "id": fid,
                    "surface_type": stype,
                    "area": area,
                    "center_of_mass": centroid,
                    "bbox": self.shape_bbox(face),
                    "normal": normal,
                    "axis": axis,
                    "origin": origin,
                    "radius": radius,
                    "axial_span": axial_span,
                    "concave": concave,
                    "vertices": verts,
                    "edge_ids": list(face_to_edge_ids[fid]),
                }
            )

        verts_desc = [
            {"id": f"V{v_idx}", "coords": (float(v.X), float(v.Y), float(v.Z))}
            for v_idx, v in enumerate(raw_vertices)
        ]
        return {"faces": faces_desc, "edges": edges_desc, "vertices": verts_desc}


def get_live_backend() -> Any:
    """Return an active live OCCT 3D CAD backend (FreeCAD/OCCT or build123d/OCP)."""
    kernels = detect_kernels()
    if kernels["freecad_occt"]["available"]:
        return FreeCADOCCTBackend()
    if kernels["build123d"]["available"]:
        return Build123dOCPBackend()
    raise RuntimeError("No live OCCT kernel available (neither FreeCAD nor build123d is installed).")
