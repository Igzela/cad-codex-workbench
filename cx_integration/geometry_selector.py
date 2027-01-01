"""Module 03: geometry_selector — Deterministic Multi-Strategy B-Rep Entity Selector.

Inherits CX03 axial_selector concepts with clean-room extensions:
- Zero fragile faces()[n] / edges()[n] indexing and zero silent fuzzy tie-breaking
- Explicit tri-state resolution: UNIQUE | AMBIGUOUS | NOT_FOUND
- Strategy A: Operation-history / semantic tags
- Strategy B: Analytic geometric signature (surface type, axis, radius, axial span, normal, area, centroid, inner/outer wall)
- Strategy C: Topological adjacency graph (incident circular/linear edges, coaxial neighbors, SHOULDER_BETWEEN)
- Live FreeCAD/OCCT B-Rep extractor (survives axis reversals, rotations, edits, and STEP round-trips)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Literal, Mapping, Sequence

from .core import get_live_backend, sha256_canonical

SurfaceType = Literal["PLANE", "CYLINDER", "CONE", "TORUS", "SPHERE", "BSPLINE", "OTHER"]
CurveType = Literal["LINE", "CIRCLE", "ELLIPSE", "BSPLINE", "OTHER"]
ResolutionStatus = Literal["UNIQUE", "AMBIGUOUS", "NOT_FOUND"]

Vec3 = tuple[float, float, float]


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: Vec3) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Vec3) -> Vec3:
    n = _norm(a)
    if n < 1e-12:
        raise ValueError(f"Zero-length direction vector: {a}")
    return (a[0] / n, a[1] / n, a[2] / n)


def _axis_aligned(a: Vec3, b: Vec3, angle_tol_deg: float, signed: bool) -> bool:
    ua, ub = _unit(a), _unit(b)
    d = _dot(ua, ub)
    thresh = math.cos(math.radians(angle_tol_deg))
    return (d >= thresh) if signed else (abs(d) >= thresh)


def _point_to_line_dist(pt: Vec3, line_pt: Vec3, line_dir: Vec3) -> float:
    u = _unit(line_dir)
    return _norm(_cross(_sub(pt, line_pt), u))


@dataclass(frozen=True)
class EdgeRecord:
    edge_id: str
    curve_type: CurveType
    center: Vec3 | None
    axis: Vec3 | None
    radius: float | None
    length: float
    is_closed: bool
    incident_face_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class FaceRecord:
    face_id: str
    surface_type: SurfaceType
    axis: Vec3 | None
    origin: Vec3
    centroid: Vec3
    radius: float | None
    axial_span: tuple[float, float] | None
    area: float
    is_inner_wall: bool | None
    semantic_tags: frozenset[str] = frozenset()
    edge_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class BRepSnapshot:
    faces: tuple[FaceRecord, ...]
    edges: tuple[EdgeRecord, ...]
    adjacency: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def face_map(self) -> dict[str, FaceRecord]:
        return {f.face_id: f for f in self.faces}

    def edge_map(self) -> dict[str, EdgeRecord]:
        return {e.edge_id: e for e in self.edges}


@dataclass(frozen=True)
class SelectionResult:
    status: ResolutionStatus
    matches: tuple[str, ...]
    strategy_used: str
    selector_digest: str
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def unique_id(self) -> str:
        if self.status != "UNIQUE" or len(self.matches) != 1:
            raise ValueError(f"Expected UNIQUE match, got {self.status} ({len(self.matches)} matches)")
        return self.matches[0]


# --- Selector Expressions ---

@dataclass(frozen=True)
class TagSelector:
    tag: str

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "TAG", "tag": self.tag}


@dataclass(frozen=True)
class AnalyticFaceSelector:
    surface_type: SurfaceType | None = None
    axis: Vec3 | None = None
    axis_signed: bool = False
    radius: float | None = None
    radius_tol: float = 1e-2
    axial_span: tuple[float, float] | None = None
    axial_tol: float = 5e-2
    area: float | None = None
    area_rel_tol: float = 0.05
    centroid: Vec3 | None = None
    centroid_tol: float = 5e-2
    is_inner_wall: bool | None = None
    angle_tol_deg: float = 1.0
    group_by_coaxial_region: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "ANALYTIC",
            "surface_type": self.surface_type,
            "axis": list(self.axis) if self.axis else None,
            "axis_signed": self.axis_signed,
            "radius": self.radius,
            "radius_tol": self.radius_tol,
            "axial_span": list(self.axial_span) if self.axial_span else None,
            "axial_tol": self.axial_tol,
            "area": self.area,
            "area_rel_tol": self.area_rel_tol,
            "centroid": list(self.centroid) if self.centroid else None,
            "centroid_tol": self.centroid_tol,
            "is_inner_wall": self.is_inner_wall,
            "angle_tol_deg": self.angle_tol_deg,
            "group_by_coaxial_region": self.group_by_coaxial_region,
        }


@dataclass(frozen=True)
class ShoulderBetweenSelector:
    outer_bore: AnalyticFaceSelector
    inner_bore: AnalyticFaceSelector
    angle_tol_deg: float = 1.0
    pos_tol: float = 2e-2

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "SHOULDER_BETWEEN",
            "outer_bore": self.outer_bore.to_dict(),
            "inner_bore": self.inner_bore.to_dict(),
            "angle_tol_deg": self.angle_tol_deg,
            "pos_tol": self.pos_tol,
        }


@dataclass(frozen=True)
class FallbackChain:
    primary: Any
    fallback: Any

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "FALLBACK", "primary": self.primary.to_dict(), "fallback": self.fallback.to_dict()}


def _match_analytic_faces(snapshot: BRepSnapshot, sel: AnalyticFaceSelector) -> list[FaceRecord]:
    out: list[FaceRecord] = []
    for f in snapshot.faces:
        if sel.surface_type is not None and f.surface_type != sel.surface_type:
            continue
        if sel.is_inner_wall is not None and f.is_inner_wall != sel.is_inner_wall:
            continue
        if sel.axis is not None:
            if f.axis is None or not _axis_aligned(f.axis, sel.axis, sel.angle_tol_deg, sel.axis_signed):
                continue
        if sel.radius is not None:
            if f.radius is None or abs(f.radius - sel.radius) > sel.radius_tol:
                continue
        if sel.axial_span is not None:
            if f.axial_span is None:
                continue
            lo, hi = sel.axial_span
            if abs(f.axial_span[0] - lo) > sel.axial_tol or abs(f.axial_span[1] - hi) > sel.axial_tol:
                continue
        if sel.area is not None:
            if abs(f.area - sel.area) > max(1e-3, sel.area_rel_tol * abs(sel.area)):
                continue
        if sel.centroid is not None:
            if math.dist(f.centroid, sel.centroid) > sel.centroid_tol:
                continue
        out.append(f)
    return out


def _cluster_coaxial_faces(faces: Sequence[FaceRecord], pos_tol: float = 2e-2, angle_tol_deg: float = 1.0) -> list[list[FaceRecord]]:
    clusters: list[list[FaceRecord]] = []
    for f in faces:
        placed = False
        for cl in clusters:
            rep = cl[0]
            if (
                f.surface_type == "CYLINDER"
                and rep.surface_type == "CYLINDER"
                and f.axis is not None
                and rep.axis is not None
                and f.radius is not None
                and rep.radius is not None
                and f.is_inner_wall == rep.is_inner_wall
                and abs(f.radius - rep.radius) <= pos_tol
                and _axis_aligned(f.axis, rep.axis, angle_tol_deg, signed=False)
                and _point_to_line_dist(f.origin, rep.origin, rep.axis) <= pos_tol
            ):
                cl.append(f)
                placed = True
                break
        if not placed:
            clusters.append([f])
    return clusters


def resolve_selector(snapshot: BRepSnapshot, selector: Any) -> SelectionResult:
    """Resolve a selector deterministically with strict UNIQUE/AMBIGUOUS/NOT_FOUND status."""
    digest = sha256_canonical(selector.to_dict())

    if isinstance(selector, FallbackChain):
        primary_res = resolve_selector(snapshot, selector.primary)
        if primary_res.status != "NOT_FOUND":
            return primary_res
        fb_res = resolve_selector(snapshot, selector.fallback)
        return SelectionResult(
            status=fb_res.status,
            matches=fb_res.matches,
            strategy_used=f"{fb_res.strategy_used}(fallback_from={primary_res.strategy_used})",
            selector_digest=digest,
            diagnostics={**fb_res.diagnostics, "fallback_from": primary_res.strategy_used},
        )

    if isinstance(selector, TagSelector):
        hits = tuple(f.face_id for f in snapshot.faces if selector.tag in f.semantic_tags)
        status: ResolutionStatus = "UNIQUE" if len(hits) == 1 else ("NOT_FOUND" if not hits else "AMBIGUOUS")
        return SelectionResult(status=status, matches=hits, strategy_used="TAG", selector_digest=digest)

    if isinstance(selector, AnalyticFaceSelector):
        matched = _match_analytic_faces(snapshot, selector)
        if selector.group_by_coaxial_region and matched:
            clusters = _cluster_coaxial_faces(matched)
            if len(clusters) == 1:
                rep_ids = tuple(f.face_id for f in clusters[0])
                return SelectionResult(
                    status="UNIQUE",
                    matches=(rep_ids[0],),
                    strategy_used="ANALYTIC_CLUSTERED",
                    selector_digest=digest,
                    diagnostics={"clustered_face_ids": list(rep_ids), "cluster_count": 1},
                )
            return SelectionResult(
                status="AMBIGUOUS",
                matches=tuple(cl[0].face_id for cl in clusters),
                strategy_used="ANALYTIC_CLUSTERED",
                selector_digest=digest,
                diagnostics={"cluster_count": len(clusters)},
            )
        hits = tuple(f.face_id for f in matched)
        status = "UNIQUE" if len(hits) == 1 else ("NOT_FOUND" if not hits else "AMBIGUOUS")
        return SelectionResult(
            status=status,
            matches=hits,
            strategy_used="ANALYTIC",
            selector_digest=digest,
            diagnostics={"match_count": len(hits)},
        )

    if isinstance(selector, ShoulderBetweenSelector):
        outer_faces = _match_analytic_faces(snapshot, selector.outer_bore)
        inner_faces = _match_analytic_faces(snapshot, selector.inner_bore)
        outer_ids = {f.face_id for f in outer_faces}
        inner_ids = {f.face_id for f in inner_faces}
        candidates: list[str] = []
        for f in snapshot.faces:
            if f.surface_type != "PLANE" or f.axis is None:
                continue
            nbrs = snapshot.adjacency.get(f.face_id, frozenset())
            adj_outer = [of for of in outer_faces if of.face_id in nbrs]
            adj_inner = [inf for inf in inner_faces if inf.face_id in nbrs]
            if not adj_outer or not adj_inner:
                continue
            # Check coaxiality between outer & inner and normal alignment with bore axis
            ok_pair = False
            for of in adj_outer:
                for inf in adj_inner:
                    if (
                        of.axis is not None
                        and inf.axis is not None
                        and of.radius is not None
                        and inf.radius is not None
                        and of.radius > inf.radius + 1e-3
                        and _axis_aligned(of.axis, inf.axis, selector.angle_tol_deg, signed=False)
                        and _point_to_line_dist(of.origin, inf.origin, inf.axis) <= selector.pos_tol
                        and _axis_aligned(f.axis, of.axis, selector.angle_tol_deg, signed=False)
                    ):
                        ok_pair = True
                        break
                if ok_pair:
                    break
            if ok_pair:
                candidates.append(f.face_id)
        hits = tuple(candidates)
        status = "UNIQUE" if len(hits) == 1 else ("NOT_FOUND" if not hits else "AMBIGUOUS")
        return SelectionResult(
            status=status,
            matches=hits,
            strategy_used="TOPOLOGY_SHOULDER",
            selector_digest=digest,
            diagnostics={"outer_count": len(outer_ids), "inner_count": len(inner_ids)},
        )

    raise TypeError(f"Unsupported selector type: {type(selector).__name__}")


def _canonical_pos_axis(axis: Vec3) -> Vec3:
    """Canonicalize an axis so its dominant component is positive (+Z > +X > +Y)."""
    ux, uy, uz = _unit(axis)
    ax, ay, az = abs(ux), abs(uy), abs(uz)
    if az >= ax and az >= ay:
        return (-ux, -uy, -uz) if uz < 0.0 else (ux, uy, uz)
    if ax >= ay:
        return (-ux, -uy, -uz) if ux < 0.0 else (ux, uy, uz)
    return (-ux, -uy, -uz) if uy < 0.0 else (ux, uy, uz)


def extract_brep_snapshot(
    shape: Any,
    semantic_tags: Mapping[int, Sequence[str]] | None = None,
    backend: Any | None = None,
) -> BRepSnapshot:
    """Extract kernel-agnostic BRepSnapshot + adjacency graph via the unified backend contract."""
    semantic_tags = semantic_tags or {}
    be = backend if backend is not None else get_live_backend()
    desc = be.extract_topology_descriptors(shape)
    raw_faces = desc.get("faces", [])
    raw_edges = desc.get("edges", [])

    edge_records: list[EdgeRecord] = []
    adj_sets: dict[str, set[str]] = {str(f["id"]): set() for f in raw_faces}

    for ed in raw_edges:
        eid = str(ed["id"])
        inc_fids = tuple(str(fid) for fid in ed.get("incident_face_ids", ()))
        for a in inc_fids:
            adj_sets.setdefault(a, set())
            for b in inc_fids:
                if a != b:
                    adj_sets[a].add(b)
        center_raw = ed.get("center")
        axis_raw = ed.get("axis")
        edge_records.append(
            EdgeRecord(
                edge_id=eid,
                curve_type=ed.get("curve_type", "OTHER"),  # type: ignore[arg-type]
                center=(float(center_raw[0]), float(center_raw[1]), float(center_raw[2])) if center_raw is not None else None,
                axis=_unit((float(axis_raw[0]), float(axis_raw[1]), float(axis_raw[2]))) if axis_raw is not None else None,
                radius=float(ed["radius"]) if ed.get("radius") is not None else None,
                length=float(ed.get("length", 0.0)),
                is_closed=bool(ed.get("is_closed", False)),
                incident_face_ids=inc_fids,
            )
        )

    face_records: list[FaceRecord] = []
    for f_idx, fd in enumerate(raw_faces):
        fid = str(fd["id"])
        stype: SurfaceType = fd.get("surface_type", "OTHER")  # type: ignore[assignment]
        com_raw = fd.get("center_of_mass", (0.0, 0.0, 0.0))
        centroid: Vec3 = (float(com_raw[0]), float(com_raw[1]), float(com_raw[2]))
        origin_raw = fd.get("origin", centroid)
        origin: Vec3 = (float(origin_raw[0]), float(origin_raw[1]), float(origin_raw[2]))
        area = float(fd.get("area", 0.0))
        radius = float(fd["radius"]) if fd.get("radius") is not None else None

        axis_raw = fd.get("axis") if fd.get("axis") is not None else fd.get("normal")
        axis: Vec3 | None = (
            _unit((float(axis_raw[0]), float(axis_raw[1]), float(axis_raw[2])))
            if axis_raw is not None
            else None
        )
        axial_span: tuple[float, float] | None = None
        if stype == "CYLINDER" and axis is not None:
            c_ax = _canonical_pos_axis(axis)
            axis = c_ax
            verts = fd.get("vertices") or []
            if verts:
                projs = [_dot((float(v[0]), float(v[1]), float(v[2])), c_ax) for v in verts]
                axial_span = (min(projs), max(projs))
            elif fd.get("axial_span") is not None:
                s0, s1 = fd["axial_span"]
                axial_span = (float(s0), float(s1))
        elif fd.get("axial_span") is not None:
            s0, s1 = fd["axial_span"]
            axial_span = (float(s0), float(s1))

        concave = fd.get("concave")
        is_inner_wall = bool(concave) if concave is not None else None
        tags = frozenset(semantic_tags.get(f_idx, ()))
        face_records.append(
            FaceRecord(
                face_id=fid,
                surface_type=stype,
                axis=axis,
                origin=origin,
                centroid=centroid,
                radius=radius,
                axial_span=axial_span,
                area=area,
                is_inner_wall=is_inner_wall,
                semantic_tags=tags,
                edge_ids=tuple(str(eid) for eid in fd.get("edge_ids", ())),
            )
        )

    return BRepSnapshot(
        faces=tuple(face_records),
        edges=tuple(edge_records),
        adjacency={k: frozenset(v) for k, v in adj_sets.items()},
    )
