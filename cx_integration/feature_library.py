"""Module 02: feature_library — Parametric Mechanical & Process-Equipment Features.

Inherits CX04 counterbore_features & grouped cuts with clean-room extensions:
- 17 mechanical features + 5 process-equipment features (22 total typed specs in mm)
- Mandatory pre-conditions (positive dims, wall/web clearance, entry_side validation)
- Mandatory post-conditions (solid validity, analytic volume delta, cylindrical signature)
- Live FreeCAD/OCCT execution + grouped compound cuts + build123d adapter contract
- CASE 03 front vs back counterbore plate (R=20, t=12, through_r=5, cb_r=8, cb_depth=3)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Literal, Sequence

from .core import FreeCADOCCTBackend, GeometryMetrics, canonical_float

EntrySide = Literal["front", "back"]
OVERHANG_MM = 1.0
MIN_WALL_MM = 0.5
VOL_REL_TOL = 1e-3
VOL_ABS_TOL = 0.05


class FeatureError(ValueError):
    """Structured agent-native feature validation error."""

    def __init__(
        self,
        code: str,
        feature_name: str,
        message: str,
        measured: Any = None,
        expected: Any = None,
        fix_hint: str = "",
    ) -> None:
        super().__init__(f"[{code}] {feature_name}: {message}")
        self.code = code
        self.feature_name = feature_name
        self.message = message
        self.measured = measured
        self.expected = expected
        self.fix_hint = fix_hint

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "feature_name": self.feature_name,
            "message": self.message,
            "measured": self.measured,
            "expected": self.expected,
            "fix_hint": self.fix_hint,
        }


def _req_pos(feature: str, name: str, val: float) -> float:
    v = float(canonical_float(val))
    if v <= 0.0:
        raise FeatureError(
            "ERR_NON_POSITIVE_DIM",
            feature,
            f"{name} must be > 0",
            measured=v,
            expected="> 0 mm",
            fix_hint=f"Set {name} to a positive value in mm.",
        )
    return v


def _req_entry(feature: str, entry_side: str) -> EntrySide:
    if entry_side not in ("front", "back"):
        raise FeatureError(
            "ERR_ENTRY_SIDE_INVALID",
            feature,
            f"entry_side must be 'front' or 'back', got {entry_side!r}",
            measured=entry_side,
            expected=("front", "back"),
            fix_hint="Use 'front' (+Z entry) or 'back' (-Z entry).",
        )
    return entry_side  # type: ignore[return-value]


# --- 17 Mechanical Feature Specs ---

@dataclass(frozen=True)
class ThroughHoleSpec:
    radius: float
    plate_t: float
    center: tuple[float, float] = (0.0, 0.0)
    entry_side: EntrySide = "front"

    def validate(self) -> None:
        _req_pos("ThroughHole", "radius", self.radius)
        _req_pos("ThroughHole", "plate_t", self.plate_t)
        _req_entry("ThroughHole", self.entry_side)

    def expected_delta_vol(self) -> float:
        return -math.pi * (self.radius**2) * self.plate_t


@dataclass(frozen=True)
class BlindHoleSpec:
    radius: float
    depth: float
    plate_t: float
    center: tuple[float, float] = (0.0, 0.0)
    entry_side: EntrySide = "front"
    min_floor: float = MIN_WALL_MM

    def validate(self) -> None:
        r = _req_pos("BlindHole", "radius", self.radius)
        d = _req_pos("BlindHole", "depth", self.depth)
        t = _req_pos("BlindHole", "plate_t", self.plate_t)
        _req_entry("BlindHole", self.entry_side)
        if t - d < self.min_floor:
            raise FeatureError(
                "ERR_WALL_VIOLATION",
                "BlindHole",
                f"Remaining floor {t - d:.3f} mm < min_floor {self.min_floor} mm",
                measured=t - d,
                expected=f">= {self.min_floor}",
                fix_hint="Reduce blind depth or increase plate thickness.",
            )
        _ = r

    def expected_delta_vol(self) -> float:
        return -math.pi * (self.radius**2) * self.depth


@dataclass(frozen=True)
class CounterboreHoleSpec:
    through_r: float
    cb_r: float
    cb_depth: float
    plate_t: float
    center: tuple[float, float] = (0.0, 0.0)
    entry_side: EntrySide = "front"

    def validate(self) -> None:
        tr = _req_pos("CounterboreHole", "through_r", self.through_r)
        cr = _req_pos("CounterboreHole", "cb_r", self.cb_r)
        cd = _req_pos("CounterboreHole", "cb_depth", self.cb_depth)
        t = _req_pos("CounterboreHole", "plate_t", self.plate_t)
        _req_entry("CounterboreHole", self.entry_side)
        if cr <= tr:
            raise FeatureError(
                "ERR_COUNTERBORE_GEOMETRY",
                "CounterboreHole",
                f"cb_r ({cr}) must exceed through_r ({tr})",
                measured=cr,
                expected=f"> {tr}",
                fix_hint="Increase cb_r or decrease through_r.",
            )
        if cd >= t - MIN_WALL_MM:
            raise FeatureError(
                "ERR_COUNTERBORE_GEOMETRY",
                "CounterboreHole",
                f"cb_depth ({cd}) breaches plate thickness ({t})",
                measured=cd,
                expected=f"< {t - MIN_WALL_MM}",
                fix_hint="Reduce cb_depth below plate_t - min_wall.",
            )

    def shoulder_z(self) -> float:
        return (self.plate_t - self.cb_depth) if self.entry_side == "front" else self.cb_depth

    def expected_delta_vol(self) -> float:
        v_thru = math.pi * (self.through_r**2) * self.plate_t
        v_ann = math.pi * (self.cb_r**2 - self.through_r**2) * self.cb_depth
        return -(v_thru + v_ann)


@dataclass(frozen=True)
class CountersinkHoleSpec:
    through_r: float
    csk_r: float
    plate_t: float
    csk_angle_deg: float = 90.0
    center: tuple[float, float] = (0.0, 0.0)
    entry_side: EntrySide = "front"

    def csk_depth(self) -> float:
        return (self.csk_r - self.through_r) / math.tan(math.radians(self.csk_angle_deg / 2.0))

    def validate(self) -> None:
        tr = _req_pos("CountersinkHole", "through_r", self.through_r)
        cr = _req_pos("CountersinkHole", "csk_r", self.csk_r)
        t = _req_pos("CountersinkHole", "plate_t", self.plate_t)
        _req_entry("CountersinkHole", self.entry_side)
        if not (0.0 < self.csk_angle_deg < 180.0) or cr <= tr:
            raise FeatureError("ERR_COUNTERSINK_GEOMETRY", "CountersinkHole", "Invalid countersink angle or radii")
        if self.csk_depth() >= t - MIN_WALL_MM:
            raise FeatureError("ERR_COUNTERSINK_GEOMETRY", "CountersinkHole", "Countersink depth breaches plate")

    def expected_delta_vol(self) -> float:
        h = self.csk_depth()
        v_thru = math.pi * (self.through_r**2) * self.plate_t
        v_frustum = (math.pi * h / 3.0) * (self.csk_r**2 + self.csk_r * self.through_r + self.through_r**2)
        v_inner = math.pi * (self.through_r**2) * h
        return -(v_thru + (v_frustum - v_inner))


@dataclass(frozen=True)
class LinearBoltPatternSpec:
    hole_r: float
    plate_t: float
    nx: int
    ny: int
    pitch_x: float
    pitch_y: float
    origin: tuple[float, float] = (0.0, 0.0)

    def validate(self) -> None:
        r = _req_pos("LinearBoltPattern", "hole_r", self.hole_r)
        _req_pos("LinearBoltPattern", "plate_t", self.plate_t)
        if self.nx < 1 or self.ny < 1 or self.nx * self.ny < 2:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "LinearBoltPattern", "Pattern requires >= 2 holes")
        if self.nx > 1 and self.pitch_x <= 2.0 * r + MIN_WALL_MM:
            raise FeatureError("ERR_WALL_VIOLATION", "LinearBoltPattern", "pitch_x too small for hole web")
        if self.ny > 1 and self.pitch_y <= 2.0 * r + MIN_WALL_MM:
            raise FeatureError("ERR_WALL_VIOLATION", "LinearBoltPattern", "pitch_y too small for hole web")

    def centers(self) -> list[tuple[float, float]]:
        ox, oy = self.origin
        return [(ox + ix * self.pitch_x, oy + iy * self.pitch_y) for ix in range(self.nx) for iy in range(self.ny)]


@dataclass(frozen=True)
class CircularBoltPatternSpec:
    hole_r: float
    plate_t: float
    count: int
    bcd: float
    start_angle_deg: float = 0.0

    def validate(self) -> None:
        r = _req_pos("CircularBoltPattern", "hole_r", self.hole_r)
        _req_pos("CircularBoltPattern", "plate_t", self.plate_t)
        bcd = _req_pos("CircularBoltPattern", "bcd", self.bcd)
        if self.count < 2:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "CircularBoltPattern", "count must be >= 2")
        chord = bcd * math.sin(math.pi / self.count)
        if chord - 2.0 * r < MIN_WALL_MM:
            raise FeatureError("ERR_WALL_VIOLATION", "CircularBoltPattern", "Adjacent bolt holes violate min_wall")

    def centers(self) -> list[tuple[float, float]]:
        rad = self.bcd / 2.0
        return [
            (
                rad * math.cos(math.radians(self.start_angle_deg + i * 360.0 / self.count)),
                rad * math.sin(math.radians(self.start_angle_deg + i * 360.0 / self.count)),
            )
            for i in range(self.count)
        ]


@dataclass(frozen=True)
class SteppedShaftSpec:
    segments: tuple[tuple[float, float], ...]  # (radius, length)

    def validate(self) -> None:
        if len(self.segments) < 2:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "SteppedShaft", "Requires >= 2 coaxial segments")
        for idx, (r, ln) in enumerate(self.segments):
            _req_pos("SteppedShaft", f"radius[{idx}]", r)
            _req_pos("SteppedShaft", f"length[{idx}]", ln)

    def expected_volume(self) -> float:
        return sum(math.pi * (r**2) * ln for r, ln in self.segments)


@dataclass(frozen=True)
class BossSpec:
    outer_r: float
    height: float
    inner_r: float | None = None
    center: tuple[float, float] = (0.0, 0.0)

    def validate(self) -> None:
        ro = _req_pos("Boss", "outer_r", self.outer_r)
        _req_pos("Boss", "height", self.height)
        if self.inner_r is not None:
            ri = _req_pos("Boss", "inner_r", self.inner_r)
            if ro - ri < MIN_WALL_MM:
                raise FeatureError("ERR_WALL_VIOLATION", "Boss", "Boss wall thickness < min_wall")


@dataclass(frozen=True)
class SlotSpec:
    length: float
    width: float
    depth: float

    def validate(self) -> None:
        ln = _req_pos("Slot", "length", self.length)
        w = _req_pos("Slot", "width", self.width)
        _req_pos("Slot", "depth", self.depth)
        if ln < w:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "Slot", "Slot length must be >= width")


@dataclass(frozen=True)
class KeywaySpec:
    width: float
    depth: float
    length: float
    shaft_r: float

    def validate(self) -> None:
        w = _req_pos("Keyway", "width", self.width)
        d = _req_pos("Keyway", "depth", self.depth)
        _req_pos("Keyway", "length", self.length)
        sr = _req_pos("Keyway", "shaft_r", self.shaft_r)
        if w >= 2.0 * sr or d >= sr - MIN_WALL_MM:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "Keyway", "Keyway exceeds shaft radius bounds")


@dataclass(frozen=True)
class AnnularSealGrooveSpec:
    base_r: float
    groove_r: float
    width: float
    axial_offset: float
    internal: bool = True

    def validate(self) -> None:
        br = _req_pos("AnnularSealGroove", "base_r", self.base_r)
        gr = _req_pos("AnnularSealGroove", "groove_r", self.groove_r)
        _req_pos("AnnularSealGroove", "width", self.width)
        if self.internal and gr <= br:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "AnnularSealGroove", "Internal groove_r must exceed base_r")
        if not self.internal and gr >= br:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "AnnularSealGroove", "External groove_r must be < base_r")


@dataclass(frozen=True)
class RibSpec:
    thickness: float
    height: float
    span: float

    def validate(self) -> None:
        t = _req_pos("Rib", "thickness", self.thickness)
        _req_pos("Rib", "height", self.height)
        _req_pos("Rib", "span", self.span)
        if t < MIN_WALL_MM:
            raise FeatureError("ERR_WALL_VIOLATION", "Rib", "Rib thickness < min_wall")


@dataclass(frozen=True)
class ChamferSpec:
    length: float

    def validate(self) -> None:
        _req_pos("Chamfer", "length", self.length)


@dataclass(frozen=True)
class FilletSpec:
    radius: float

    def validate(self) -> None:
        _req_pos("Fillet", "radius", self.radius)


@dataclass(frozen=True)
class ShellSpec:
    thickness: float
    min_bbox_dim: float

    def validate(self) -> None:
        t = _req_pos("Shell", "thickness", self.thickness)
        d = _req_pos("Shell", "min_bbox_dim", self.min_bbox_dim)
        if 2.0 * t >= d:
            raise FeatureError("ERR_SHELL_TOO_THICK", "Shell", "2*thickness >= min_bbox_dim")


@dataclass(frozen=True)
class BoltedFlangeSpec:
    od: float
    bore_d: float
    thickness: float
    bcd: float
    bolt_count: int
    bolt_d: float

    def validate(self) -> None:
        od = _req_pos("BoltedFlange", "od", self.od)
        bd = _req_pos("BoltedFlange", "bore_d", self.bore_d)
        t = _req_pos("BoltedFlange", "thickness", self.thickness)
        bcd = _req_pos("BoltedFlange", "bcd", self.bcd)
        hd = _req_pos("BoltedFlange", "bolt_d", self.bolt_d)
        if not (bd < bcd < od):
            raise FeatureError("ERR_WALL_VIOLATION", "BoltedFlange", "Requires bore_d < bcd < od")
        if self.bolt_count < 3:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "BoltedFlange", "bolt_count must be >= 3")
        outer_web = (od - bcd - hd) / 2.0
        inner_web = (bcd - bd - hd) / 2.0
        if outer_web < MIN_WALL_MM or inner_web < MIN_WALL_MM:
            raise FeatureError("ERR_WALL_VIOLATION", "BoltedFlange", f"Flange web violated: outer={outer_web:.2f}, inner={inner_web:.2f}")
        CircularBoltPatternSpec(hd / 2.0, t, self.bolt_count, bcd).validate()

    def expected_volume(self) -> float:
        r_o, r_i, r_b = self.od / 2.0, self.bore_d / 2.0, self.bolt_d / 2.0
        return math.pi * self.thickness * (r_o**2 - r_i**2 - self.bolt_count * (r_b**2))


@dataclass(frozen=True)
class PillowBlockSpec:
    base_l: float
    base_w: float
    base_h: float
    bore_r: float
    housing_r: float
    center_h: float
    mount_hole_r: float
    mount_pitch: float

    def validate(self) -> None:
        for k in ("base_l", "base_w", "base_h", "bore_r", "housing_r", "center_h", "mount_hole_r", "mount_pitch"):
            _req_pos("PillowBlock", k, getattr(self, k))
        if self.housing_r <= self.bore_r + MIN_WALL_MM:
            raise FeatureError("ERR_WALL_VIOLATION", "PillowBlock", "housing_r must exceed bore_r + min_wall")
        if self.mount_pitch <= 2.0 * self.housing_r + 2.0 * self.mount_hole_r:
            raise FeatureError("ERR_WALL_VIOLATION", "PillowBlock", "mount_pitch interferes with housing")


# --- 5 Process-Equipment Feature Specs ---

@dataclass(frozen=True)
class TubesheetHoleFieldSpec:
    sheet_r: float
    thickness: float
    hole_r: float
    centers: tuple[tuple[float, float], ...]
    min_edge_web: float = 2.0
    min_ligament: float = MIN_WALL_MM

    def validate(self) -> None:
        sr = _req_pos("TubesheetHoleField", "sheet_r", self.sheet_r)
        _req_pos("TubesheetHoleField", "thickness", self.thickness)
        hr = _req_pos("TubesheetHoleField", "hole_r", self.hole_r)
        if not self.centers:
            raise FeatureError("ERR_DEGENERATE_CUTTER", "TubesheetHoleField", "Empty hole centers")
        for x, y in self.centers:
            rim = sr - (math.hypot(x, y) + hr)
            if rim < self.min_edge_web - 1e-6:
                raise FeatureError("ERR_WALL_VIOLATION", "TubesheetHoleField", f"Hole ({x},{y}) rim {rim:.2f} < {self.min_edge_web}")
        min_center_dist = 2.0 * hr + self.min_ligament
        for i in range(len(self.centers)):
            x1, y1 = self.centers[i]
            for j in range(i + 1, len(self.centers)):
                x2, y2 = self.centers[j]
                dist = math.hypot(x2 - x1, y2 - y1)
                if dist < min_center_dist - 1e-6:
                    raise FeatureError(
                        "ERR_WALL_VIOLATION",
                        "TubesheetHoleField",
                        f"Holes ({x1},{y1}) and ({x2},{y2}) center distance {dist:.3f} < required {min_center_dist:.3f} mm",
                        measured=dist,
                        expected=f">= {min_center_dist:.3f}",
                        fix_hint="Increase hole pitch or reduce hole_r to preserve minimum ligament.",
                    )

    def expected_volume(self) -> float:
        return math.pi * self.thickness * (self.sheet_r**2 - len(self.centers) * (self.hole_r**2))


@dataclass(frozen=True)
class SegmentalBaffleSpec:
    baffle_r: float
    thickness: float
    cut_fraction: float
    hole_r: float = 0.0
    hole_centers: tuple[tuple[float, float], ...] = ()
    min_edge_web: float = MIN_WALL_MM

    def validate(self) -> None:
        br = _req_pos("SegmentalBaffle", "baffle_r", self.baffle_r)
        _req_pos("SegmentalBaffle", "thickness", self.thickness)
        if not (0.0 < self.cut_fraction < 0.5):
            raise FeatureError("ERR_CUT_FRACTION_RANGE", "SegmentalBaffle", f"cut_fraction={self.cut_fraction} not in (0, 0.5)")
        if self.hole_centers:
            hr = _req_pos("SegmentalBaffle", "hole_r", self.hole_r)
            y_cut = self.cut_y()
            for x, y in self.hole_centers:
                rim = br - (math.hypot(x, y) + hr)
                if rim < self.min_edge_web - 1e-6:
                    raise FeatureError(
                        "ERR_WALL_VIOLATION",
                        "SegmentalBaffle",
                        f"Hole ({x},{y}) rim {rim:.3f} < min_edge_web {self.min_edge_web}",
                        measured=rim,
                        expected=f">= {self.min_edge_web}",
                    )
                cut_margin = y_cut - (y + hr)
                if cut_margin < self.min_edge_web - 1e-6:
                    raise FeatureError(
                        "ERR_WALL_VIOLATION",
                        "SegmentalBaffle",
                        f"Hole ({x},{y}) enters baffle cut window (margin={cut_margin:.3f} < {self.min_edge_web})",
                        measured=cut_margin,
                        expected=f">= {self.min_edge_web}",
                        fix_hint="Move hole below cut_y - hole_r - min_edge_web.",
                    )

    def cut_y(self) -> float:
        return self.baffle_r * (1.0 - 2.0 * self.cut_fraction)

    def expected_volume(self) -> float:
        r = self.baffle_r
        y = self.cut_y()
        seg_area = (r**2) * math.acos(y / r) - y * math.sqrt(max(0.0, r**2 - y**2))
        area = math.pi * (r**2) - seg_area - len(self.hole_centers) * math.pi * (self.hole_r**2)
        return area * self.thickness


@dataclass(frozen=True)
class CylindricalTubeSpec:
    outer_r: float
    wall_t: float
    length: float

    def validate(self) -> None:
        ro = _req_pos("CylindricalTube", "outer_r", self.outer_r)
        wt = _req_pos("CylindricalTube", "wall_t", self.wall_t)
        _req_pos("CylindricalTube", "length", self.length)
        if wt >= ro:
            raise FeatureError("ERR_WALL_VIOLATION", "CylindricalTube", "wall_t must be < outer_r")

    def expected_volume(self) -> float:
        ri = self.outer_r - self.wall_t
        return math.pi * (self.outer_r**2 - ri**2) * self.length


@dataclass(frozen=True)
class ShellNozzleSpec:
    shell_outer_r: float
    shell_inner_r: float
    nozzle_outer_r: float
    nozzle_wall_t: float
    projection: float

    def validate(self) -> None:
        so = _req_pos("ShellNozzle", "shell_outer_r", self.shell_outer_r)
        si = _req_pos("ShellNozzle", "shell_inner_r", self.shell_inner_r)
        no = _req_pos("ShellNozzle", "nozzle_outer_r", self.nozzle_outer_r)
        nw = _req_pos("ShellNozzle", "nozzle_wall_t", self.nozzle_wall_t)
        _req_pos("ShellNozzle", "projection", self.projection)
        if si >= so or nw >= no or no >= so:
            raise FeatureError("ERR_WALL_VIOLATION", "ShellNozzle", "Invalid shell/nozzle radial nesting")


@dataclass(frozen=True)
class SaddleSupportSpec:
    shell_outer_r: float
    wrap_angle_deg: float
    saddle_w: float
    base_h: float
    base_l: float
    web_t: float

    def validate(self) -> None:
        for k in ("shell_outer_r", "saddle_w", "base_h", "base_l", "web_t"):
            _req_pos("SaddleSupport", k, getattr(self, k))
        if not (60.0 <= self.wrap_angle_deg <= 180.0):
            raise FeatureError("ERR_WALL_VIOLATION", "SaddleSupport", "wrap_angle_deg must be in [60, 180]")


FEATURE_CATALOG_NAMES: tuple[str, ...] = (
    "ThroughHole", "BlindHole", "CounterboreHole", "CountersinkHole",
    "LinearBoltPattern", "CircularBoltPattern", "SteppedShaft", "Boss",
    "Slot", "Keyway", "AnnularSealGroove", "Rib", "Chamfer", "Fillet",
    "Shell", "BoltedFlange", "PillowBlock",
    "TubesheetHoleField", "SegmentalBaffle", "CylindricalTube", "ShellNozzle", "SaddleSupport",
)


# --- Live FreeCAD / OCCT Builders & Post-Condition Verifiers ---

def _verify_solid_volume(
    backend: FreeCADOCCTBackend,
    shape: Any,
    expected_vol: float,
    feature_name: str,
) -> GeometryMetrics:
    m = backend.compute_metrics(shape)
    if not m.is_valid or m.solid_count != 1:
        raise FeatureError(
            "ERR_SOLID_INVALID",
            feature_name,
            f"Invalid solid: is_valid={m.is_valid}, solids={m.solid_count}",
            measured=m.solid_count,
            expected=1,
        )
    tol = max(VOL_ABS_TOL, VOL_REL_TOL * abs(expected_vol))
    if abs(m.volume_mm3 - expected_vol) > tol:
        raise FeatureError(
            "ERR_VOLUME_MISMATCH",
            feature_name,
            f"Volume {m.volume_mm3:.4f} != expected {expected_vol:.4f} (tol={tol:.4f})",
            measured=m.volume_mm3,
            expected=expected_vol,
        )
    return m


def build_counterbore_plate(
    backend: FreeCADOCCTBackend,
    plate_r: float = 20.0,
    plate_t: float = 12.0,
    through_r: float = 5.0,
    cb_r: float = 8.0,
    cb_depth: float = 3.0,
    entry_side: EntrySide = "front",
) -> tuple[Any, GeometryMetrics, CounterboreHoleSpec]:
    """Build and verify CASE 03 / CX04 front or back counterbore plate."""
    _req_pos("CounterborePlate", "plate_r", plate_r)
    spec = CounterboreHoleSpec(
        through_r=through_r,
        cb_r=cb_r,
        cb_depth=cb_depth,
        plate_t=plate_t,
        entry_side=entry_side,
    )
    spec.validate()
    if plate_r - cb_r < MIN_WALL_MM:
        raise FeatureError("ERR_WALL_VIOLATION", "CounterborePlate", "Counterbore breaches plate OD")

    base = backend.make_cylinder(plate_r, plate_t, (0.0, 0.0, 0.0))
    thru_tool = backend.make_cylinder(through_r, plate_t + 2.0 * OVERHANG_MM, (0.0, 0.0, -OVERHANG_MM))
    if entry_side == "front":
        cb_tool = backend.make_cylinder(cb_r, cb_depth + OVERHANG_MM, (0.0, 0.0, plate_t - cb_depth))
    else:
        cb_tool = backend.make_cylinder(cb_r, cb_depth + OVERHANG_MM, (0.0, 0.0, -OVERHANG_MM))

    part = backend.cut(backend.cut(base, [thru_tool]), [cb_tool])
    expected_vol = math.pi * (plate_r**2) * plate_t + spec.expected_delta_vol()
    metrics = _verify_solid_volume(backend, part, expected_vol, "CounterborePlate")
    return part, metrics, spec


def build_bolted_flange(backend: FreeCADOCCTBackend, spec: BoltedFlangeSpec) -> tuple[Any, GeometryMetrics]:
    """Build bolted flange using grouped compound cuts (CX04 pattern)."""
    spec.validate()
    base = backend.make_cylinder(spec.od / 2.0, spec.thickness, (0.0, 0.0, 0.0))
    tools = [backend.make_cylinder(spec.bore_d / 2.0, spec.thickness + 2.0 * OVERHANG_MM, (0.0, 0.0, -OVERHANG_MM))]
    pat = CircularBoltPatternSpec(spec.bolt_d / 2.0, spec.thickness, spec.bolt_count, spec.bcd)
    for cx, cy in pat.centers():
        tools.append(backend.make_cylinder(spec.bolt_d / 2.0, spec.thickness + 2.0 * OVERHANG_MM, (cx, cy, -OVERHANG_MM)))
    part = backend.cut(base, tools)
    metrics = _verify_solid_volume(backend, part, spec.expected_volume(), "BoltedFlange")
    return part, metrics


def build_stepped_shaft(backend: FreeCADOCCTBackend, spec: SteppedShaftSpec) -> tuple[Any, GeometryMetrics]:
    """Build stepped shaft from coaxial segments along +Z."""
    spec.validate()
    z = 0.0
    solids = []
    for r, ln in spec.segments:
        solids.append(backend.make_cylinder(r, ln, (0.0, 0.0, z)))
        z += ln
    part = backend.fuse(solids)
    metrics = _verify_solid_volume(backend, part, spec.expected_volume(), "SteppedShaft")
    return part, metrics


def build_pillow_block(backend: FreeCADOCCTBackend, spec: PillowBlockSpec) -> tuple[Any, GeometryMetrics]:
    """Build pillow block bearing housing with central bore and two mounting holes."""
    spec.validate()
    base = backend.make_box(spec.base_l, spec.base_w, spec.base_h, (-spec.base_l / 2.0, -spec.base_w / 2.0, 0.0))
    housing = backend.make_cylinder(
        spec.housing_r,
        spec.base_w,
        (0.0, -spec.base_w / 2.0, spec.center_h),
        (0.0, 1.0, 0.0),
    )
    pillar_h = max(0.1, spec.center_h - spec.base_h)
    pillar = backend.make_box(
        2.0 * spec.housing_r,
        spec.base_w,
        pillar_h,
        (-spec.housing_r, -spec.base_w / 2.0, spec.base_h),
    )
    body = backend.fuse([base, pillar, housing])
    bore = backend.make_cylinder(
        spec.bore_r,
        spec.base_w + 2.0 * OVERHANG_MM,
        (0.0, -spec.base_w / 2.0 - OVERHANG_MM, spec.center_h),
        (0.0, 1.0, 0.0),
    )
    m1 = backend.make_cylinder(spec.mount_hole_r, spec.base_h + 2.0 * OVERHANG_MM, (-spec.mount_pitch / 2.0, 0.0, -OVERHANG_MM))
    m2 = backend.make_cylinder(spec.mount_hole_r, spec.base_h + 2.0 * OVERHANG_MM, (spec.mount_pitch / 2.0, 0.0, -OVERHANG_MM))
    part = backend.cut(body, [bore, m1, m2])
    m = backend.compute_metrics(part)
    if not m.is_valid or m.solid_count != 1:
        raise FeatureError("ERR_SOLID_INVALID", "PillowBlock", "Invalid pillow block solid")
    return part, m


def build_tubesheet(backend: FreeCADOCCTBackend, spec: TubesheetHoleFieldSpec) -> tuple[Any, GeometryMetrics]:
    """Build process-equipment tubesheet with grouped compound hole cut."""
    spec.validate()
    base = backend.make_cylinder(spec.sheet_r, spec.thickness, (0.0, 0.0, 0.0))
    tools = [
        backend.make_cylinder(spec.hole_r, spec.thickness + 2.0 * OVERHANG_MM, (x, y, -OVERHANG_MM))
        for x, y in spec.centers
    ]
    part = backend.cut(base, tools)
    metrics = _verify_solid_volume(backend, part, spec.expected_volume(), "TubesheetHoleField")
    return part, metrics


def build_segmental_baffle(backend: FreeCADOCCTBackend, spec: SegmentalBaffleSpec) -> tuple[Any, GeometryMetrics]:
    """Build process-equipment segmental baffle with exact cut_fraction and optional holes."""
    spec.validate()
    r = spec.baffle_r
    y_cut = spec.cut_y()
    base = backend.make_cylinder(r, spec.thickness, (0.0, 0.0, 0.0))
    cut_box = backend.make_box(
        2.0 * r + 4.0,
        r - y_cut + 4.0,
        spec.thickness + 2.0 * OVERHANG_MM,
        (-r - 2.0, y_cut, -OVERHANG_MM),
    )
    tools = [cut_box]
    for x, y in spec.hole_centers:
        tools.append(backend.make_cylinder(spec.hole_r, spec.thickness + 2.0 * OVERHANG_MM, (x, y, -OVERHANG_MM)))
    part = backend.cut(base, tools)
    metrics = _verify_solid_volume(backend, part, spec.expected_volume(), "SegmentalBaffle")
    return part, metrics


def build_cylindrical_tube(backend: FreeCADOCCTBackend, spec: CylindricalTubeSpec) -> tuple[Any, GeometryMetrics]:
    """Build hollow cylindrical heat-exchanger tube."""
    spec.validate()
    outer = backend.make_cylinder(spec.outer_r, spec.length, (0.0, 0.0, 0.0))
    inner = backend.make_cylinder(spec.outer_r - spec.wall_t, spec.length + 2.0 * OVERHANG_MM, (0.0, 0.0, -OVERHANG_MM))
    part = backend.cut(outer, [inner])
    metrics = _verify_solid_volume(backend, part, spec.expected_volume(), "CylindricalTube")
    return part, metrics
