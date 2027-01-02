"""Measure pre-aligned, solid STEP models in a shared mm frame."""
import argparse
import json
import math
from pathlib import Path

from build123d import GeomType, Pos, import_step
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps


def measure(board, enclosure, *, nominal_mm, tolerance_mm, minimum_mm, missing_3d_count,
            components=None, cavity=None):
    limits = (nominal_mm, tolerance_mm, minimum_mm)
    if (not all(type(x) in (int, float) and math.isfinite(x) for x in limits)
            or nominal_mm <= 0 or min(tolerance_mm, minimum_mm) < 0):
        raise ValueError("invalid dimensional limit")
    if type(missing_3d_count) is not int or missing_3d_count < 0:
        raise ValueError("explicit nonnegative missing model count required")
    objects = [board, enclosure] + ([] if components is None else [components])
    for item in objects:
        if not item.is_valid or not item.solids() or any(s.volume <= 0 for s in item.solids()):
            raise ValueError("expected valid solid geometry")
    if len(board.solids()) != 1:
        raise ValueError("supply the single bare substrate separately")
    thickness = board.bounding_box().size.Z
    volume = 0.0
    gap = math.inf
    for item in [board] + objects[2:]:
        for solid in item.solids():
            for wall in enclosure.solids():
                common = BRepAlgoAPI_Common(solid.wrapped, wall.wrapped)
                if not common.IsDone() or common.Shape().IsNull():
                    raise ValueError("intersection failed")
                props = GProp_GProps()
                BRepGProp.VolumeProperties_s(common.Shape(), props, True)
                overlap = props.Mass()
                distance = solid.distance_to(wall)
                if not all(math.isfinite(x) and x >= 0 for x in (overlap, distance)):
                    raise ValueError("invalid kernel result")
                volume += overlap
                gap = min(gap, distance)
    issues = []
    if missing_3d_count:
        issues.append("missing_models")
    if abs(thickness - nominal_mm) > tolerance_mm + 1e-7:
        issues.append("board_thickness")
    if volume > 0:
        issues.append("interference")
        gap = 0.0
    if gap < minimum_mm:
        issues.append("clearance")
    directional = {}
    if cavity is not None:
        floor, lid, bottom_min, top_min = cavity
        if (not all(type(x) in (float, int) and math.isfinite(x) for x in cavity)
                or floor >= lid or min(bottom_min, top_min) < 0):
            raise ValueError("invalid cavity planes or limits")
        boxes = [part.bounding_box() for part in [board] + objects[2:]]
        bottom = min(box.min.Z for box in boxes) - floor
        top = lid - max(box.max.Z for box in boxes)
        directional = dict(bottom_mm=bottom, top_mm=top)
        if bottom < bottom_min:
            issues.append("bottom")
        if top < top_min:
            issues.append("top")
    return dict(**directional, board_z_mm=thickness, missing_3d_count=missing_3d_count,
                pairwise_overlap_mm3=volume, nearest_mm=gap, issues=issues)


def thermal_interface(lower, upper, *, minimum_mm, maximum_mm, minimum_area_mm2):
    """Measure overlapping planar end faces of two selected solids along +Z."""
    limits = (minimum_mm, maximum_mm, minimum_area_mm2)
    if not all(type(v) in (int, float) and math.isfinite(v) for v in limits):
        raise ValueError("invalid limits")
    if not 0 <= minimum_mm <= maximum_mm or minimum_area_mm2 <= 0:
        raise ValueError("invalid TIM range or contact area")

    def end(part, direction):
        if not part.is_valid or len(part.solids()) != 1:
            raise ValueError("select one valid solid per interface")
        bounds = part.bounding_box()
        z = bounds.max.Z if direction > 0 else bounds.min.Z
        faces = [face for face in part.faces() if face.geom_type == GeomType.PLANE
                 and direction * face.normal_at().Z > 1-1e-12
                 and abs(face.center().Z-z) < 1e-6]
        if not faces:
            raise ValueError("expected planar horizontal end faces")
        return faces, faces[0].center().Z

    hot, z0 = end(lower, 1)
    sink, z1 = end(upper, -1)
    gap = z1-z0
    area = 0.0
    for a in hot:
        for b in sink:
            common = a.intersect(Pos(0, 0, -gap) * b)
            if common is not None:
                area += sum(face.area for face in common.faces())
    issues = []
    if not minimum_mm <= gap <= maximum_mm:
        issues.append("thermal_gap")
    if area < minimum_area_mm2:
        issues.append("contact_area")
    return dict(gap_mm=gap, projected_area_mm2=area, issues=issues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("enclosure", type=Path)
    parser.add_argument("--components", type=Path)
    parser.add_argument("--cavity", nargs=4, type=float,
                        metavar=("FLOOR_Z", "LID_Z", "MIN_BOTTOM", "MIN_TOP"))
    for option in ("nominal-mm", "tolerance-mm", "minimum-mm"):
        parser.add_argument("--" + option, required=True, type=float)
    parser.add_argument("--missing-3d-count", required=True, type=int)
    args = vars(parser.parse_args())
    for key in ("board", "enclosure", "components"):
        if args[key] is not None:
            args[key] = import_step(args[key])
    report = measure(**args)
    print(json.dumps(report, allow_nan=False))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
