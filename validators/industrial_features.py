"""Reopen a generated enclosure and compare with independent material budgets."""
import math

from build123d import import_step

from cadquery.scripts.enclosure import expected_volume_mm3


def inspect(spec, features, step):
    model = import_step(step)
    solids = model.solids()
    if len(solids) != 1 or not solids[0].is_valid:
        raise ValueError("expected one valid solid")
    solid = solids[0]
    e = spec["enclosure"]
    w, h, z = e["outer_width"], e["outer_height"], e["outer_depth"]
    t, r = e["wall_thickness"], e["corner_radius"]
    expected = expected_volume_mm3(spec)
    issues = []

    def probe(name, point, material):
        if bool(solid.is_inside(point)) != material:
            issues.append(name)

    if "gasket_groove" in features:
        g = features["gasket_groove"]
        perimeter = 2*(w+h-4*r) + 2*math.pi*(r-t/2)
        expected -= perimeter * g["width"] * g["depth"]
        for x, y in ((t/2, h/2), (w-t/2, h/2), (w/2, t/2), (w/2, h-t/2)):
            probe("groove", (x, y, z-g["depth"]/2), False)
    if "heatsink_fins" in features:
        f = features["heatsink_fins"]
        expected += f["count"] * f["projection"] * f["thickness"] * f["height"]
        for index in range(f["count"]):
            x = w/2 + (index - (f["count"]-1)/2)*f["pitch"]
            probe("fin", (x, h+f["projection"]/2, z/2), True)
    if "panel_cutout" in features:
        p = features["panel_cutout"]
        expected -= p["width"] * p["height"] * t
        probe("panel", (p["center_x"], t/2, p["center_z"]), False)
        if "terminal_cover" in features:
            c = features["terminal_cover"]
            expected += (p["width"]+2*c["overhang"]) * c["projection"] * c["thickness"]
            probe("cover", (p["center_x"], -c["projection"]/2,
                            p["center_z"]+(p["height"]+c["thickness"])/2), True)
    if "wall_mount_brackets" in features:
        m = features["wall_mount_brackets"]
        expected += 2*m["thickness"]*(m["width"]*m["span"]-math.pi*(m["bore"]/2)**2)
        for x in (-m["width"]/2, w+m["width"]/2):
            probe("bore", (x, h/2, m["thickness"]/2), False)
            probe("mount", (x, h/2+(m["span"]+m["bore"])/4, m["thickness"]/2), True)
    if not math.isclose(solid.volume, expected, rel_tol=1e-8, abs_tol=1e-4):
        issues.append("volume")
    return {"volume_mm3": solid.volume, "expected_mm3": expected, "issues": issues,
            "ip_target": features.get("ip_rating"), "ip_verified": False}
