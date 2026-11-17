"""Two-pass cooler: one tube master, repeated placements, explicit assumptions.

Z is the exchanger axis. Dimensions are mm. No pressure-code approval is made.
"""

from __future__ import annotations

import math
from copy import deepcopy

from validators.common.fields import require_mapping, require_number, require_positive

MECHANICAL_FIELDS = (
    "shell_id",
    "shell_wall",
    "tube_od",
    "tube_wall",
    "tube_length",
    "tube_count",
    "tube_pitch",
    "tube_passes",
    "tube_sheet_thickness",
    "hole_clearance",
    "baffle_count",
    "baffle_thickness",
    "baffle_clearance",
    "channel_length",
    "cover_thickness",
    "divider_thickness",
    "flange_od",
    "flange_thickness",
    "nozzle_od",
    "nozzle_wall",
    "nozzle_length",
    "support_height",
    "support_width",
)
BOLT_FIELDS = ("flange_bolt_count", "flange_bolt_circle", "flange_bolt_hole")
PROCESS_FIELDS = (
    "kerosene_kg_s",
    "kerosene_in_c",
    "kerosene_out_c",
    "water_kg_s",
    "water_in_c",
    "water_out_c",
    "water_cp_kj_kg_k",
    "nominal_area_m2",
    "shell_pressure_mpa",
    "tube_pressure_mpa",
    "annual_tonnes",
)
PROCESS_OPTIONAL_FIELDS = ("kerosene_cp_kj_kg_k", "kerosene_cp_source")


def parameters(spec: dict) -> dict:
    if spec.get("part", {}).get("unit") != "mm":
        raise ValueError("kerosene_cooler requires unit mm")
    root = require_mapping(spec, "kerosene_cooler")
    p = require_mapping(root, "mechanical")
    unknown = set(p) - set(MECHANICAL_FIELDS) - set(BOLT_FIELDS)
    if unknown:
        raise ValueError(f"unknown mechanical fields: {sorted(unknown)}")
    q = {
        k: require_positive(require_number(p, k, "mechanical"), k)
        for k in MECHANICAL_FIELDS
    }
    if any(isinstance(p[k], bool) for k in MECHANICAL_FIELDS):
        raise ValueError(
            "mechanical dimensions/counts must be numeric (integer for counts), not boolean"
        )
    for k in ("tube_count", "tube_passes", "baffle_count"):
        if isinstance(p[k], bool) or q[k] != int(q[k]):
            raise ValueError(f"{k} must be an integer")
        q[k] = int(q[k])
    if q["tube_passes"] != 2 or q["tube_count"] % 4:
        raise ValueError(
            "two tube passes require tube_count divisible by 4 for this symmetric layout"
        )
    if q["tube_count"] > 1000 or q["baffle_count"] > 100:
        raise ValueError("tube_count <= 1000 and baffle_count <= 100 required")
    for od, wall in (("tube_od", "tube_wall"), ("nozzle_od", "nozzle_wall")):
        if 2 * q[wall] >= q[od]:
            raise ValueError(f"{wall} leaves no bore")
    if q["tube_pitch"] <= q["tube_od"] + q["hole_clearance"]:
        raise ValueError("tube_pitch must exceed hole diameter")
    if q["tube_pitch"] - q["tube_od"] <= q["divider_thickness"]:
        raise ValueError("tube_pitch leaves no clearance for the pass divider")
    if q["tube_sheet_thickness"] * 4 >= q["tube_length"]:
        raise ValueError("tube_length too short for tube sheets")
    if q["flange_od"] <= q["shell_id"] + 2 * q["shell_wall"]:
        raise ValueError("flange_od must exceed shell OD")
    if q["baffle_clearance"] >= q["shell_id"] / 10:
        raise ValueError("baffle_clearance is too large")
    active = q["tube_length"] - 2 * q["tube_sheet_thickness"]
    if q["baffle_thickness"] >= active / (q["baffle_count"] + 1):
        raise ValueError("baffles overlap axially")
    if q["nozzle_od"] >= min(q["channel_length"], active / 5):
        raise ValueError("nozzle diameter does not fit channel/shell length")
    if q["support_width"] >= active / 5 or q["flange_thickness"] >= min(
        active / 10, q["channel_length"]
    ):
        raise ValueError("support/flange axial dimensions do not fit")
    tube_positions(q)  # rejects bundle overflow before importing the kernel
    if set(p).intersection(BOLT_FIELDS):
        if any(isinstance(p.get(key), bool) for key in BOLT_FIELDS):
            raise ValueError("flange bolt fields must be numeric, not boolean")
        for key in BOLT_FIELDS:
            q[key] = require_positive(require_number(p, key, "mechanical"), key)
        count = q["flange_bolt_count"]
        if (
            isinstance(p["flange_bolt_count"], bool)
            or count != int(count)
            or not 4 <= count <= 100
        ):
            raise ValueError("flange_bolt_count must be an integer from 4 to 100")
        q["flange_bolt_count"] = int(count)
        radius = q["flange_bolt_circle"] / 2
        hole = q["flange_bolt_hole"] / 2
        if (
            radius - hole <= q["shell_id"] / 2 + q["shell_wall"]
            or radius + hole >= q["flange_od"] / 2
        ):
            raise ValueError(
                "flange bolt holes must clear the shell OD and flange outer edge"
            )
        if 2 * radius * math.sin(math.pi / count) <= 2 * hole:
            raise ValueError("flange bolt holes overlap")
    return q


def bolt_positions(p: dict) -> list[tuple[float, float]]:
    count = p.get("flange_bolt_count", 0)
    return [
        (
            p["flange_bolt_circle"] / 2 * math.cos(2 * math.pi * (i + 0.5) / count),
            p["flange_bolt_circle"] / 2 * math.sin(2 * math.pi * (i + 0.5) / count),
        )
        for i in range(count)
    ]


def model_version(p: dict) -> str:
    return "kerosene-cooler-v2"


def tube_positions(p: dict) -> list[tuple[float, float]]:
    """Square pitch, fourfold symmetry; the centre lane is the pass partition."""
    pitch = p["tube_pitch"]
    limit = (
        p["shell_id"] / 2
        - p["baffle_clearance"]
        - (p["tube_od"] + p["hole_clearance"]) / 2
        - pitch / 4
    )
    n = max(0, int(limit / pitch) + 1)
    if n > 200:
        raise ValueError("tube_pitch too small relative to shell_id")
    quadrant = [
        (pitch * (i + 0.5), pitch * (j + 0.5))
        for i in range(n)
        for j in range(n)
        if math.hypot(pitch * (i + 0.5), pitch * (j + 0.5)) <= limit
    ]
    quadrant.sort(key=lambda xy: (xy[0] ** 2 + xy[1] ** 2, xy[1], xy[0]))
    needed = p["tube_count"] // 4
    if len(quadrant) < needed:
        raise ValueError("tube_count and tube_pitch do not fit inside shell/baffle")
    return sorted(
        (sx * x, sy * y)
        for x, y in quadrant[:needed]
        for sx in (-1, 1)
        for sy in (-1, 1)
    )


def thermal(spec: dict) -> dict:
    p = parameters(spec)
    src = require_mapping(spec["kerosene_cooler"], "process")
    t = {k: require_number(src, k, "process") for k in PROCESS_FIELDS}
    temperatures = {"kerosene_in_c", "kerosene_out_c", "water_in_c", "water_out_c"}
    for key in set(PROCESS_FIELDS) - temperatures:
        require_positive(t[key], key)
    if any(isinstance(src[k], bool) for k in PROCESS_FIELDS):
        raise ValueError("process values must be numeric, not boolean")
    if set(src) - set(PROCESS_FIELDS) - set(PROCESS_OPTIONAL_FIELDS):
        raise ValueError("unknown process field")
    hot_cp = None
    if any(key in src for key in PROCESS_OPTIONAL_FIELDS):
        if isinstance(src.get("kerosene_cp_kj_kg_k"), bool):
            raise ValueError("kerosene cp must be numeric, not boolean")
        hot_cp = require_positive(
            require_number(src, "kerosene_cp_kj_kg_k", "process"), "kerosene cp"
        )
        if (
            not isinstance(src.get("kerosene_cp_source"), str)
            or not src["kerosene_cp_source"].strip()
        ):
            raise ValueError(
                "kerosene_cp_source must identify the supplied property basis"
            )
    dh = t["kerosene_in_c"] - t["kerosene_out_c"]
    dc = t["water_out_c"] - t["water_in_c"]
    dt1 = t["kerosene_in_c"] - t["water_out_c"]
    dt2 = t["kerosene_out_c"] - t["water_in_c"]
    if min(dh, dc, dt1, dt2) <= 0:
        raise ValueError(
            "temperature order requires hot cooling, cold heating and positive terminal differences"
        )
    duty = t["water_kg_s"] * t["water_cp_kj_kg_k"] * dc
    lmtd = (
        dt1 if math.isclose(dt1, dt2) else (dt1 - dt2) / math.log1p((dt1 - dt2) / dt2)
    )
    r, s = dh / dc, dc / (t["kerosene_in_c"] - t["water_in_c"])
    # One shell pass, two tube passes, ideal mixing: Bowman/Mueller/Nagle form.
    a = math.sqrt(r * r + 1)
    numerator_log = (1 - s) / (1 - r * s)
    denominator_log = (
        (2 - s * (r + 1 - a)) / (2 - s * (r + 1 + a)) if 2 - s * (r + 1 + a) > 0 else -1
    )
    f = None
    if min(numerator_log, denominator_log) > 0:
        if math.isclose(r, 1, rel_tol=1e-8):
            f = math.sqrt(2) * s / (1 - s) / math.log(denominator_log)
        else:
            f = (
                a
                / (r - 1)
                * (math.log1p(-s) - math.log1p(-r * s))
                / math.log(denominator_log)
            )
        if not math.isfinite(f) or not 0 < f <= 1:
            f = None
    effective = p["tube_length"] - 2 * p["tube_sheet_thickness"]
    gross = math.pi * p["tube_od"] * p["tube_length"] * p["tube_count"] / 1e6
    area = math.pi * p["tube_od"] * effective * p["tube_count"] / 1e6
    hot_duty = t["kerosene_kg_s"] * hot_cp * dh if hot_cp else None
    reviews = [
        dict(
            id="kerosene_properties",
            status="PENDING",
            reason="Supplied property source needs engineering verification"
            if hot_cp
            else "No independent kerosene enthalpy/cp basis",
        ),
        dict(
            id="area_basis",
            status="SHORTFALL" if area < t["nominal_area_m2"] else "REVIEW",
            reason=f"Exposed area {area:.6f} m2 versus nominal {t['nominal_area_m2']:.6f} m2; gross/exposed basis must be confirmed",
        ),
        dict(
            id="pressure_design",
            status="PENDING",
            reason="Design pressure/temperature, material, corrosion, joints, strength and applicable clauses unverified",
        ),
        dict(
            id="thermal_expansion",
            status="PENDING",
            reason="Fixed tube-sheet differential expansion and support movement unverified",
        ),
        dict(
            id="hydraulic_performance",
            status="PENDING",
            reason="Fluid properties and correlations required before U, velocity or pressure-drop approval",
        ),
        dict(
            id="drawing_release",
            status="PENDING",
            reason="Tolerances, surface finish, welds, sealing, bolt grades and drawing review unfinished",
        ),
    ]
    return {
        "water_duty_kw_assumed_cp": duty,
        "implied_kerosene_cp_kj_kg_k": duty / (t["kerosene_kg_s"] * dh),
        "counterflow_lmtd_k": lmtd,
        "R": r,
        "P": s,
        "one_shell_two_pass_F": f,
        "correction_applicability": "ideal one-shell/two-tube-pass only; property and flow review pending"
        if f
        else "outside implemented correlation domain",
        "gross_tube_area_m2": gross,
        "exposed_tube_area_m2": area,
        "nominal_area_m2": t["nominal_area_m2"],
        "exposed_area_deviation_fraction": area / t["nominal_area_m2"] - 1,
        "required_U_w_m2_k_diagnostic": duty * 1000 / (area * lmtd * f) if f else None,
        "annual_operating_hours_implied": t["annual_tonnes"]
        * 1000
        / t["kerosene_kg_s"]
        / 3600,
        "hot_side_balance_status": "calculated from supplied cp; property source still requires verification"
        if hot_cp
        else "pending measured kerosene enthalpy/cp; implied cp is not independent validation",
        "supplied_kerosene_cp_source": src.get("kerosene_cp_source"),
        "hot_duty_kw_supplied_cp": hot_duty,
        "relative_heat_imbalance": (hot_duty - duty) / duty
        if hot_duty is not None
        else None,
        "engineering_reviews": reviews,
        "engineering_status": "待工程复核: properties, U, velocity, pressure drop, strength, expansion and standards",
    }


def build_components(spec: dict):
    """Return named solids; repeated items share master geometry, never fuse tubes."""
    p = parameters(spec)
    thermal(spec)
    from build123d import Solid, Plane, Location, Axis

    def cyl(r, h, z=0, x=0, y=0, direction=(0, 0, 1)):
        return Solid.make_cylinder(r, h, Plane(origin=(x, y, z), z_dir=direction))

    def ring(ro, ri, h, z=0):
        return cyl(ro, h, z).cut(cyl(ri, h, z))

    def box(x, y, z, dx, dy, dz):
        return Solid.make_box(dx, dy, dz, Plane(origin=(x, y, z)))

    def drilled(ro, h, positions, bolts=False):
        blank = cyl(ro, h)
        cutters = [
            cyl((p["tube_od"] + p["hole_clearance"]) / 2, h, x=x, y=y)
            for x, y in positions
        ]
        if bolts:
            cutters.extend(
                cyl(p["flange_bolt_hole"] / 2, h, x=x, y=y)
                for x, y in bolt_positions(p)
            )
        return blank.cut(*cutters)

    ri = p["shell_id"] / 2
    ro = ri + p["shell_wall"]
    length = p["tube_length"]
    t = p["tube_sheet_thickness"]
    ch = p["channel_length"]
    ft = p["flange_thickness"]
    fr = p["flange_od"] / 2
    positions = tube_positions(p)
    active = length - 2 * t
    components = []

    def add(name, shape):
        shape = deepcopy(shape)
        shape.label = name
        components.append(shape)

    shell = ring(ro, ri, active, t)
    nr = p["nozzle_od"] / 2
    ni = nr - p["nozzle_wall"]
    # Both shell nozzles on +X; tube-side nozzles on +/-Y in separate header halves.
    for z in (t + 0.15 * active, t + 0.85 * active):
        shell = shell.cut(cyl(ni, ro + 1, z=z, direction=(1, 0, 0)))
        nozzle = cyl(nr, ro + p["nozzle_length"], z=z, direction=(1, 0, 0)).cut(
            cyl(ni, ro + p["nozzle_length"], z=z, direction=(1, 0, 0)), cyl(ro, length)
        )
        add(f"shell_nozzle_{len(components)}", nozzle)
    add("shell", shell)
    tube = ring(p["tube_od"] / 2, p["tube_od"] / 2 - p["tube_wall"], length)
    for i, (x, y) in enumerate(positions):
        add(f"tube_{i:03}", tube.moved(Location((x, y, 0))))
    sheet = drilled(fr, t, positions, bolts=True)
    add("tube_sheet_front", sheet)
    add("tube_sheet_rear", sheet.moved(Location((0, 0, length - t))))
    br = ri - p["baffle_clearance"]
    bh = p["baffle_thickness"]
    cut_y = round(0.55 * br / p["tube_pitch"]) * p["tube_pitch"]
    baffle = drilled(br, bh, positions).cut(box(-br, cut_y, 0, 2 * br, 2 * br, bh))
    for i in range(p["baffle_count"]):
        z = t + active * (i + 1) / (p["baffle_count"] + 1) - bh / 2
        part = baffle if i % 2 == 0 else baffle.rotate(Axis.Z, 180)
        add(f"baffle_{i:02}", part.moved(Location((0, 0, z))))
    front = ring(ro, ri, ch, -ch)
    for sign in (-1, 1):
        front = front.cut(cyl(ni, ro + 1, z=-ch / 2, direction=(0, sign, 0)))
        nozzle = cyl(
            nr, ro + p["nozzle_length"], z=-ch / 2, direction=(0, sign, 0)
        ).cut(
            cyl(ni, ro + p["nozzle_length"], z=-ch / 2, direction=(0, sign, 0)),
            cyl(ro, ch, -ch),
        )
        add(f"water_nozzle_{sign}", nozzle)
    add("channel_front", front)
    add("channel_rear", ring(ro, ri, ch, length))
    for name, z in (("front", -ch - p["cover_thickness"]), ("rear", length + ch)):
        add("flat_head_" + name, cyl(ro, p["cover_thickness"], z))
    dw = p["divider_thickness"]
    # Curved ends follow the actual header bore. A straight chord-ended plate
    # leaves two additional crescent fluid pockets in the ideal CAD section.
    divider = cyl(ri, ch, -ch).intersect(box(-ri, -dw / 2, -ch, 2 * ri, dw, ch))
    if divider is None or len(divider.solids()) != 1:
        raise ValueError("pass divider did not form one solid")
    add("pass_divider", divider.solids()[0])
    for i, z in enumerate((t, length - t - ft, -ft, length)):
        flange = ring(fr, ro, ft, z)
        if bolt_positions(p):
            flange = flange.cut(
                *(
                    cyl(p["flange_bolt_hole"] / 2, ft, z, x, y)
                    for x, y in bolt_positions(p)
                )
            )
        add(f"main_flange_{i}", flange)
    # Saddle inner radius matches shell OD: allowed curved contact, no overlap.
    sw = p["support_width"]
    saddle = box(
        -0.6 * p["shell_id"],
        -ro - p["support_height"],
        0,
        1.2 * p["shell_id"],
        p["support_height"] + 0.4 * ro,
        sw,
    ).cut(cyl(ro, sw))
    for i, z in enumerate((t + 0.3 * active - sw / 2, t + 0.7 * active - sw / 2)):
        add(f"saddle_{i}", saddle.moved(Location((0, 0, z))))
    return components


def build_kerosene_cooler(spec: dict):
    from build123d import Compound

    return Compound(label=spec["part"]["name"], children=build_components(spec))
