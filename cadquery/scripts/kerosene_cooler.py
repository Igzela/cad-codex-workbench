"""Parametric kerosene cooler (legacy 2-pass flat-head and BEM800 4-pass EHA).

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
BEM_OPTIONAL_FIELDS = (
    "tube_layout",
    "head_type",
    "head_straight_flange",
    "head_crown_height",
    "rear_channel_length",
    "baffle_cut_pct",
    "baffle_spacing",
    "baffle_hole_clearance",
    "saddle_type",
    "saddle_offset",
    "saddle_base_width",
    "saddle_bolt_span",
    "saddle_wear_pad_width",
    "saddle_wear_pad_thickness",
    "tube_nozzle_od",
    "tube_nozzle_wall",
    "tube_nozzle_length",
    "vent_nozzle_od",
    "vent_nozzle_wall",
    "vent_nozzle_length",
    "nozzle_flanges",
    "tie_rod_count",
    "tie_rod_diameter",
    "shell_flange_count",
)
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

# HG/T 20592-2009 PN16 RF flange metadata:
# (od, thickness, bcd, bolt_count, bolt_hole, rf_od, flange_type, hub_base_od, total_height)
_NOZZLE_FLANGE_TABLE = {
    48.0: (150.0, 16.0, 110.0, 4, 18.0, 88.0, "PL", 0.0, 16.0),      # DN40 PL PN16 RF
    108.0: (220.0, 20.0, 180.0, 8, 18.0, 158.0, "WN", 131.0, 52.0),  # DN100 WN PN16 RF
    159.0: (285.0, 22.0, 240.0, 8, 22.0, 212.0, "WN", 184.0, 55.0),  # DN150 WN PN16 RF
}


def parameters(spec: dict) -> dict:
    if spec.get("part", {}).get("unit") != "mm":
        raise ValueError("kerosene_cooler requires unit mm")
    root = require_mapping(spec, "kerosene_cooler")
    p = require_mapping(root, "mechanical")
    unknown = set(p) - set(MECHANICAL_FIELDS) - set(BOLT_FIELDS) - set(BEM_OPTIONAL_FIELDS)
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
    if q["tube_passes"] not in (2, 4):
        raise ValueError("tube_passes must be 2 or 4 for this symmetric layout")
    if q["tube_count"] % 4:
        raise ValueError(
            "tube_passes requires tube_count divisible by 4 for this symmetric layout"
        )
    if q["tube_count"] > 1000 or q["baffle_count"] > 100:
        raise ValueError("tube_count <= 1000 and baffle_count <= 100 required")

    # Optional BEM800 / extended structural fields with backward-compatible defaults
    tube_layout = p.get("tube_layout", "square")
    if tube_layout not in ("square", "triangular_30"):
        raise ValueError("tube_layout must be 'square' or 'triangular_30'")
    q["tube_layout"] = tube_layout

    head_type = p.get("head_type", "flat")
    if head_type not in ("flat", "elliptical_eha"):
        raise ValueError("head_type must be 'flat' or 'elliptical_eha'")
    q["head_type"] = head_type

    saddle_type = p.get("saddle_type", "simple")
    if saddle_type not in ("simple", "heavy_120_5rib"):
        raise ValueError("saddle_type must be 'simple' or 'heavy_120_5rib'")
    q["saddle_type"] = saddle_type

    if "nozzle_flanges" in p:
        if not isinstance(p["nozzle_flanges"], bool):
            raise ValueError("nozzle_flanges must be a boolean")
        q["nozzle_flanges"] = p["nozzle_flanges"]
    else:
        q["nozzle_flanges"] = False

    def _opt_pos(key: str, default: float) -> float:
        if key not in p:
            return default
        if isinstance(p[key], bool):
            raise ValueError(f"{key} must be numeric, not boolean")
        return require_positive(require_number(p, key, "mechanical"), key)

    q["head_straight_flange"] = _opt_pos("head_straight_flange", 25.0 if head_type == "elliptical_eha" else 0.0) if (head_type == "elliptical_eha" or "head_straight_flange" in p) else 0.0
    q["head_crown_height"] = _opt_pos("head_crown_height", q["shell_id"] / 4.0) if (head_type == "elliptical_eha" or "head_crown_height" in p) else 0.0
    q["rear_channel_length"] = _opt_pos("rear_channel_length", q["channel_length"])
    q["baffle_cut_pct"] = _opt_pos("baffle_cut_pct", 25.0) if "baffle_cut_pct" in p else None
    q["baffle_spacing"] = _opt_pos("baffle_spacing", 180.0) if "baffle_spacing" in p else None
    q["baffle_hole_clearance"] = _opt_pos("baffle_hole_clearance", q["hole_clearance"])
    q["saddle_offset"] = _opt_pos("saddle_offset", 650.0) if "saddle_offset" in p else None
    q["saddle_base_width"] = _opt_pos("saddle_base_width", 720.0)
    q["saddle_bolt_span"] = _opt_pos("saddle_bolt_span", 580.0)
    q["saddle_wear_pad_width"] = _opt_pos("saddle_wear_pad_width", 300.0)
    q["saddle_wear_pad_thickness"] = _opt_pos("saddle_wear_pad_thickness", 10.0)
    q["tube_nozzle_od"] = _opt_pos("tube_nozzle_od", q["nozzle_od"])
    q["tube_nozzle_wall"] = _opt_pos("tube_nozzle_wall", q["nozzle_wall"])
    q["tube_nozzle_length"] = _opt_pos("tube_nozzle_length", q["nozzle_length"])
    if any(k in p for k in ("vent_nozzle_od", "vent_nozzle_wall", "vent_nozzle_length")):
        q["vent_nozzle_od"] = _opt_pos("vent_nozzle_od", 48.0)
        q["vent_nozzle_wall"] = _opt_pos("vent_nozzle_wall", 3.5)
        q["vent_nozzle_length"] = _opt_pos("vent_nozzle_length", 140.0)
        if 2 * q["vent_nozzle_wall"] >= q["vent_nozzle_od"]:
            raise ValueError("vent_nozzle_wall leaves no bore")
    else:
        q["vent_nozzle_od"] = None
        q["vent_nozzle_wall"] = None
        q["vent_nozzle_length"] = None

    if "tie_rod_count" in p:
        if isinstance(p["tie_rod_count"], bool):
            raise ValueError("tie_rod_count must be an integer")
        tr_cnt = require_number(p, "tie_rod_count", "mechanical")
        if tr_cnt < 0 or tr_cnt != int(tr_cnt) or int(tr_cnt) > 24:
            raise ValueError("tie_rod_count must be an integer from 0 to 24")
        q["tie_rod_count"] = int(tr_cnt)
    else:
        q["tie_rod_count"] = 0
    q["tie_rod_diameter"] = _opt_pos("tie_rod_diameter", 12.0)

    if "shell_flange_count" in p:
        if isinstance(p["shell_flange_count"], bool):
            raise ValueError("shell_flange_count must be an integer")
        sfc = require_number(p, "shell_flange_count", "mechanical")
        if int(sfc) not in (2, 4) or sfc != int(sfc):
            raise ValueError("shell_flange_count must be 2 or 4")
        q["shell_flange_count"] = int(sfc)
    else:
        q["shell_flange_count"] = 4

    for od, wall in (
        ("tube_od", "tube_wall"),
        ("nozzle_od", "nozzle_wall"),
        ("tube_nozzle_od", "tube_nozzle_wall"),
    ):
        if 2 * q[wall] >= q[od]:
            raise ValueError(f"{wall} leaves no bore")
    if q["tube_pitch"] <= q["tube_od"] + q["hole_clearance"]:
        raise ValueError("tube_pitch must exceed hole diameter")
    if q["tube_layout"] == "square":
        if q["tube_pitch"] - q["tube_od"] <= q["divider_thickness"]:
            raise ValueError("tube_pitch leaves no clearance for the pass divider")
    else:
        # 30-deg triangular 4-pass layout: horizontal lane is 2 * (pitch * sqrt(3)/2)
        h_lane = 2.0 * q["tube_pitch"] * math.sqrt(3.0) / 2.0 - (q["tube_od"] + q["hole_clearance"])
        v_bore_gap = q["tube_pitch"] / 2.0 - (q["tube_od"] / 2.0 - q["tube_wall"])
        if h_lane <= q["divider_thickness"]:
            raise ValueError("triangular tube_pitch leaves no horizontal pass-divider lane")
        if v_bore_gap <= q["divider_thickness"] / 2.0:
            raise ValueError("triangular tube_pitch leaves no vertical pass-divider clearance")
    if q["tube_sheet_thickness"] * 4 >= q["tube_length"]:
        raise ValueError("tube_length too short for tube sheets")
    if q["flange_od"] <= q["shell_id"] + 2 * q["shell_wall"]:
        raise ValueError("flange_od must exceed shell OD")
    if q["baffle_clearance"] >= q["shell_id"] / 10:
        raise ValueError("baffle_clearance is too large")
    active = q["tube_length"] - 2 * q["tube_sheet_thickness"]
    if q["baffle_spacing"] is not None:
        if q["baffle_thickness"] >= q["baffle_spacing"]:
            raise ValueError("baffles overlap axially")
        if (q["baffle_count"] - 1) * q["baffle_spacing"] + q["baffle_thickness"] >= active:
            raise ValueError("baffle span exceeds active shell length")
    elif q["baffle_thickness"] >= active / (q["baffle_count"] + 1):
        raise ValueError("baffles overlap axially")
    if q["baffle_cut_pct"] is not None and not (10.0 <= q["baffle_cut_pct"] <= 45.0):
        raise ValueError("baffle_cut_pct must be in [10, 45]")
    if q["nozzle_od"] >= min(q["channel_length"], active / 5):
        raise ValueError("nozzle diameter does not fit channel/shell length")
    if q["tube_nozzle_od"] >= q["channel_length"]:
        raise ValueError("tube_nozzle_od does not fit front channel")
    if q["support_width"] >= active / 5 or q["flange_thickness"] >= min(
        active / 10, q["channel_length"]
    ):
        raise ValueError("support/flange axial dimensions do not fit")
    if q["saddle_offset"] is not None and 2.0 * q["saddle_offset"] >= active:
        raise ValueError("saddle_offset leaves no positive span")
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


def tie_rod_positions(p: dict) -> list[tuple[float, float]]:
    """Return 6 tie-rod centers in the uncut baffle zone clearing all tubes."""
    cnt = p.get("tie_rod_count", 0)
    if cnt <= 0:
        return []
    br = p["shell_id"] / 2.0 - p["baffle_clearance"]
    r = 380.0  # R380, M16 candidate only
    if cnt == 6:
        angles = (0.0, 26.0, -26.0, 180.0, 154.0, -154.0)
        return [
            (r * math.cos(math.radians(a)), r * math.sin(math.radians(a)))
            for a in angles
        ]
    return [
        (r * math.cos(2.0 * math.pi * i / cnt), r * math.sin(2.0 * math.pi * i / cnt))
        for i in range(cnt)
    ]


def model_version(p: dict) -> str:
    if p.get("head_type") == "elliptical_eha" or p.get("tube_passes") == 4:
        return "kerosene-cooler-bem800-v5"
    return "kerosene-cooler-v2"


def overall_axial_length(p: dict) -> float:
    """Return total exterior Z length (mm) including heads/covers."""
    t = p["tube_sheet_thickness"]
    ch_f = p["channel_length"]
    ch_r = p.get("rear_channel_length", ch_f)
    if p.get("head_type") == "elliptical_eha":
        ext_head = p["head_straight_flange"] + p["head_crown_height"] + p["cover_thickness"]
        return p["tube_length"] + ch_f + ch_r + 2.0 * ext_head
    return p["tube_length"] + ch_f + ch_r + 2.0 * p["cover_thickness"]


def baffle_z_centers(p: dict) -> list[float]:
    """Return axial Z midplane positions (mm) for all baffles."""
    t = p["tube_sheet_thickness"]
    active = p["tube_length"] - 2.0 * t
    cnt = p["baffle_count"]
    spacing = p.get("baffle_spacing")
    if spacing is not None:
        start = t + (active - (cnt - 1) * spacing) / 2.0
        return [start + i * spacing for i in range(cnt)]
    return [t + active * (i + 1) / (cnt + 1) for i in range(cnt)]


def saddle_z_centers(p: dict) -> tuple[float, float]:
    """Return axial Z midplane positions (mm) for fixed and sliding saddles."""
    t = p["tube_sheet_thickness"]
    active = p["tube_length"] - 2.0 * t
    offset = p.get("saddle_offset")
    if offset is not None:
        return (t + offset, t + active - offset)
    return (t + 0.3 * active, t + 0.7 * active)


def _triangular_quadrant_points(p: dict) -> list[tuple[float, float]]:
    return [(32.0, 55.426), (32.0, 110.851), (32.0, 166.277), (32.0, 221.703), (32.0, 277.128), (32.0, 332.554), (48.0, 27.713), (48.0, 83.138), (48.0, 138.564), (48.0, 249.415), (48.0, 304.841), (48.0, 360.267), (64.0, 55.426), (64.0, 110.851), (64.0, 166.277), (64.0, 221.703), (64.0, 277.128), (64.0, 332.554), (80.0, 27.713), (80.0, 83.138), (80.0, 138.564), (80.0, 249.415), (80.0, 304.841), (80.0, 360.267), (96.0, 55.426), (96.0, 110.851), (96.0, 166.277), (96.0, 221.703), (96.0, 277.128), (96.0, 332.554), (112.0, 27.713), (112.0, 83.138), (112.0, 138.564), (112.0, 249.415), (112.0, 304.841), (128.0, 55.426), (128.0, 110.851), (128.0, 166.277), (128.0, 221.703), (128.0, 277.128), (128.0, 332.554), (144.0, 27.713), (144.0, 83.138), (144.0, 138.564), (144.0, 249.415), (144.0, 304.841), (160.0, 55.426), (160.0, 110.851), (160.0, 166.277), (160.0, 221.703), (160.0, 277.128), (160.0, 332.554), (176.0, 27.713), (176.0, 83.138), (176.0, 138.564), (176.0, 249.415), (176.0, 304.841), (192.0, 55.426), (192.0, 110.851), (192.0, 166.277), (192.0, 221.703), (192.0, 277.128), (208.0, 27.713), (208.0, 83.138), (208.0, 138.564), (208.0, 249.415), (208.0, 304.841), (224.0, 55.426), (224.0, 110.851), (224.0, 166.277), (224.0, 221.703), (224.0, 277.128), (240.0, 27.713), (240.0, 83.138), (240.0, 138.564), (240.0, 249.415), (256.0, 55.426), (256.0, 110.851), (256.0, 166.277), (256.0, 221.703), (272.0, 27.713), (272.0, 83.138), (272.0, 138.564), (272.0, 249.415), (288.0, 55.426), (288.0, 110.851), (288.0, 166.277), (288.0, 221.703), (304.0, 27.713), (304.0, 83.138), (304.0, 138.564), (320.0, 55.426), (320.0, 110.851), (336.0, 27.713), (336.0, 83.138), (352.0, 55.426), (352.0, 110.851), (368.0, 27.713)]


def tube_pass_assignments(p: dict) -> list[tuple[float, float, int]]:
    """Return ordered list of (x, y, pass_group) tuples matching tube_positions(p)."""
    if p.get("tube_layout", "square") == "triangular_30":
        q1 = _triangular_quadrant_points(p)
        if p["tube_passes"] == 4:
            all_pts = [
                (x, y, 1) for x, y in q1
            ] + [
                (-x, y, 2) for x, y in q1
            ] + [
                (-x, -y, 3) for x, y in q1
            ] + [
                (x, -y, 4) for x, y in q1
            ]
        else:
            all_pts = [
                (sx * x, sy * y, 1 if sy > 0 else 2)
                for x, y in q1
                for sx in (-1, 1)
                for sy in (-1, 1)
            ]
        return sorted(all_pts, key=lambda item: (item[0], item[1]))
    pts = tube_positions(p)
    return [(x, y, 1 if y > 0 else 2) for x, y in pts]


def tube_positions(p: dict) -> list[tuple[float, float]]:
    """Tube center coordinates (mm), symmetric across all four quadrants."""
    if p.get("tube_layout", "square") == "triangular_30":
        q1 = _triangular_quadrant_points(p)
        return sorted(
            (sx * x, sy * y)
            for x, y in q1
            for sx in (-1, 1)
            for sy in (-1, 1)
        )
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
    # One shell pass, even tube passes, ideal mixing: Bowman/Mueller/Nagle form.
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
        "correction_applicability": "ideal one-shell/even-tube-pass correlation; property and flow review pending"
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


def _make_revolved_elliptical_head(ri: float, ro: float, h0: float, hi: float, ho: float, z_join: float, direction: int):
    """Exact OCCT revolved standard elliptical head (EHA) using analytic ellipses."""
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeEdge,
        BRepBuilderAPI_MakeFace,
        BRepBuilderAPI_MakeWire,
        BRepBuilderAPI_NurbsConvert,
    )
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.GC import GC_MakeArcOfEllipse
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Elips, gp_Pnt
    from build123d import Solid

    s = float(direction)  # +1 for rear (+Z), -1 for front (-Z)
    z0 = float(z_join)
    zt = z0 + s * h0
    # Quarter ellipses lie in XZ plane (y=0), major=r (along +X), minor=h (along s*Z).
    ax_elips = gp_Ax2(gp_Pnt(0.0, 0.0, zt), gp_Dir(0.0, -s, 0.0), gp_Dir(1.0, 0.0, 0.0))
    c_in = GC_MakeArcOfEllipse(gp_Elips(ax_elips, ri, hi), 0.0, math.pi / 2.0, True).Value()
    c_out = GC_MakeArcOfEllipse(gp_Elips(ax_elips, ro, ho), 0.0, math.pi / 2.0, True).Value()

    p_i0 = gp_Pnt(ri, 0.0, z0)
    p_it = c_in.StartPoint()
    p_ic = c_in.EndPoint()
    p_ot = c_out.StartPoint()
    p_oc = c_out.EndPoint()
    p_o0 = gp_Pnt(ro, 0.0, z0)

    e1 = BRepBuilderAPI_MakeEdge(p_o0, p_i0).Edge()
    e2 = BRepBuilderAPI_MakeEdge(p_i0, p_it).Edge()
    e3 = BRepBuilderAPI_MakeEdge(c_in).Edge()
    e4 = BRepBuilderAPI_MakeEdge(p_ic, p_oc).Edge()
    e5 = BRepBuilderAPI_MakeEdge(c_out.Reversed()).Edge()
    e6 = BRepBuilderAPI_MakeEdge(p_ot, p_o0).Edge()

    mw = BRepBuilderAPI_MakeWire()
    for edge in (e1, e2, e3, e4, e5, e6):
        mw.Add(edge)
    face = BRepBuilderAPI_MakeFace(mw.Wire(), True).Face()
    revol = BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(0.0, 0.0, z0), gp_Dir(0.0, 0.0, 1.0)), 2.0 * math.pi)
    if not revol.IsDone():
        raise RuntimeError("elliptical head revolution failed")
    nurbs = BRepBuilderAPI_NurbsConvert(revol.Shape(), True)
    return Solid(nurbs.Shape())


def _make_inner_head_cavity(ri: float, h0: float, hi: float, z_join: float, direction: int):
    """Build exact inner fluid cavity solid inside an EHA elliptical head (for sealing pass dividers)."""
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeEdge,
        BRepBuilderAPI_MakeFace,
        BRepBuilderAPI_MakeWire,
        BRepBuilderAPI_NurbsConvert,
    )
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.GC import GC_MakeArcOfEllipse
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Elips, gp_Pnt
    from build123d import Solid

    s = float(direction)
    z0 = float(z_join)
    zt = z0 + s * h0
    ax_elips = gp_Ax2(gp_Pnt(0.0, 0.0, zt), gp_Dir(0.0, -s, 0.0), gp_Dir(1.0, 0.0, 0.0))
    c_in = GC_MakeArcOfEllipse(gp_Elips(ax_elips, ri, hi), 0.0, math.pi / 2.0, True).Value()

    p_c0 = gp_Pnt(0.0, 0.0, z0)
    p_i0 = gp_Pnt(ri, 0.0, z0)
    p_it = c_in.StartPoint()
    p_ic = c_in.EndPoint()

    mw = BRepBuilderAPI_MakeWire()
    for edge in (
        BRepBuilderAPI_MakeEdge(p_c0, p_i0).Edge(),
        BRepBuilderAPI_MakeEdge(p_i0, p_it).Edge(),
        BRepBuilderAPI_MakeEdge(c_in).Edge(),
        BRepBuilderAPI_MakeEdge(p_ic, p_c0).Edge(),
    ):
        mw.Add(edge)
    face = BRepBuilderAPI_MakeFace(mw.Wire(), True).Face()
    revol = BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(0.0, 0.0, z0), gp_Dir(0.0, 0.0, 1.0)), 2.0 * math.pi)
    if not revol.IsDone():
        raise RuntimeError("elliptical head inner cavity revolution failed")
    return Solid(BRepBuilderAPI_NurbsConvert(revol.Shape(), True).Shape())


def _make_stud_bolt_with_nuts(
    z_outer_a: float,
    z_outer_b: float,
    *,
    bolt_d: float = 20.0,
    stud_len: float = 125.0,
    nut_af: float = 30.0,
    nut_h: float = 16.0,
):
    """Build one fused stud bolt with two GB/T 6170-style hex nuts centered on [z_outer_a, z_outer_b]."""
    from build123d import Face, Plane, Solid, Wire, extrude

    za, zb = min(z_outer_a, z_outer_b), max(z_outer_a, z_outer_b)
    z_mid = 0.5 * (za + zb)
    shank = Solid.make_cylinder(
        bolt_d / 2.0, stud_len, Plane(origin=(0.0, 0.0, z_mid - stud_len / 2.0), z_dir=(0.0, 0.0, 1.0))
    )
    hex_r = (nut_af / 2.0) / math.cos(math.pi / 6.0)

    def _hex_nut(z_start: float, sign: float):
        pl = Plane(origin=(0.0, 0.0, z_start), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 0.0, sign))
        pts = [
            pl.from_local_coords((hex_r * math.cos(math.pi / 3.0 * k), hex_r * math.sin(math.pi / 3.0 * k), 0.0))
            for k in range(6)
        ]
        return extrude(Face(Wire.make_polygon(pts, close=True)), amount=nut_h)

    fused = shank.fuse(_hex_nut(za, -1.0), _hex_nut(zb, +1.0))
    solids = fused.solids()
    if len(solids) != 1:
        raise ValueError(f"stud bolt assembly produced {len(solids)} solids (expected 1)")
    return solids[0]


def _make_flanged_nozzle(
    ro: float,
    od: float,
    wall: float,
    length: float,
    z_pos: float,
    sign: int,
    *,
    x_pos: float = 0.0,
    with_flange: bool = True,
):
    """Build nozzle neck cleanly saddle-cut to shell/channel OD, with HG/T 20592 WN/PL RF flange."""
    from build123d import Face, Plane, Solid, Wire, extrude

    nr = od / 2.0
    ni = nr - wall
    s = float(sign)
    tip_y = s * (ro + length)
    # Bounding cylinder of the parent shell/channel centered at x=0, y=0 along Z.
    parent_cyl = Solid.make_cylinder(
        ro,
        od * 4.0 + 400.0,
        Plane(origin=(0.0, 0.0, z_pos - od * 2.0 - 200.0), z_dir=(0.0, 0.0, 1.0)),
    )
    if not with_flange or od not in _NOZZLE_FLANGE_TABLE:
        outer = Solid.make_cylinder(
            nr, ro + length, Plane(origin=(x_pos, 0.0, z_pos), z_dir=(0.0, s, 0.0))
        )
        inner = Solid.make_cylinder(
            ni, ro + length + 2.0, Plane(origin=(x_pos, 0.0, z_pos), z_dir=(0.0, s, 0.0))
        )
        return outer.cut(inner, parent_cyl)

    fl_od, fl_t, fl_bcd, bolt_cnt, bolt_hole, rf_od, ftype, hub_base_od, total_h = _NOZZLE_FLANGE_TABLE[od]
    rf_h = 2.0
    body_h = fl_t - rf_h
    hub_h = max(0.0, total_h - fl_t) if ftype == "WN" else 0.0

    # Pipe neck stops inside the hub/flange back (+2 mm overlap for clean boolean fuse).
    neck_end = ro + length - fl_t - hub_h + 2.0
    neck = Solid.make_cylinder(
        nr, neck_end, Plane(origin=(x_pos, 0.0, z_pos), z_dir=(0.0, s, 0.0))
    ).cut(parent_cyl)

    # Flange disk with bolt holes via fast 2D Face extrude
    fl_plane = Plane(
        origin=(x_pos, tip_y - s * fl_t, z_pos),
        x_dir=(1.0, 0.0, 0.0),
        z_dir=(0.0, s, 0.0),
    )
    fl_outer = Wire.make_circle(fl_od / 2.0, fl_plane)
    fl_holes = [Wire.make_circle(ni, fl_plane)]
    for i in range(bolt_cnt):
        ang = 2.0 * math.pi * (i + 0.5) / bolt_cnt
        bx = fl_bcd / 2.0 * math.cos(ang)
        by = fl_bcd / 2.0 * math.sin(ang)
        fl_holes.append(
            Wire.make_circle(
                bolt_hole / 2.0,
                Plane(origin=fl_plane.from_local_coords((bx, by, 0.0)), x_dir=fl_plane.x_dir, z_dir=fl_plane.z_dir),
            )
        )
    flange = extrude(Face(fl_outer, fl_holes), amount=body_h)

    rf_plane = Plane(
        origin=(x_pos, tip_y - s * rf_h, z_pos),
        x_dir=(1.0, 0.0, 0.0),
        z_dir=(0.0, s, 0.0),
    )
    rf = extrude(Face(Wire.make_circle(rf_od / 2.0, rf_plane), [Wire.make_circle(ni, rf_plane)]), amount=rf_h)

    bore_cut = Solid.make_cylinder(
        ni, ro + length + 4.0, Plane(origin=(x_pos, 0.0, z_pos), z_dir=(0.0, s, 0.0))
    )
    if hub_h > 0.0 and hub_base_od > od:
        # Tapered WN welding neck cone from flange back (hub_base_od) down to pipe OD (od)
        cone_plane = Plane(
            origin=(x_pos, tip_y - s * (fl_t - 0.5), z_pos),
            x_dir=(1.0, 0.0, 0.0),
            z_dir=(0.0, -s, 0.0),
        )
        cone_hub = Solid.make_cone(hub_base_od / 2.0, nr, hub_h + 0.5, cone_plane)
        fused = neck.fuse(cone_hub, flange, rf).cut(bore_cut)
    else:
        fused = neck.fuse(flange, rf).cut(bore_cut)
    solids = fused.solids()
    return solids[0] if len(solids) == 1 else fused


def _make_heavy_120_saddle(
    ro: float,
    support_height: float,
    support_width: float,
    base_width: float,
    bolt_span: float,
    pad_width: float,
    pad_thick: float,
    z_center: float,
    *,
    sliding: bool,
):
    """Build NB/T 47065.1-style 120-deg heavy saddle: wear pad, web, 5 ribs, drilled/slotted baseplate."""
    from build123d import Edge, Face, Plane, Solid, Wire, extrude

    y_base_bot = -ro - support_height
    base_t = 20.0
    y_base_top = y_base_bot + base_t
    pad_ro = ro + pad_thick

    # 1. 120-deg wear pad (angles 210..330 deg centered on -Y)
    a0, a1 = math.radians(210.0), math.radians(330.0)
    am = math.radians(270.0)

    def _pt(r: float, a: float) -> tuple[float, float]:
        return (r * math.cos(a), r * math.sin(a))

    e_out = Edge.make_three_point_arc(_pt(pad_ro, a0), _pt(pad_ro, am), _pt(pad_ro, a1))
    e_r1 = Edge.make_line(_pt(pad_ro, a1), _pt(ro, a1))
    e_in = Edge.make_three_point_arc(_pt(ro, a1), _pt(ro, am), _pt(ro, a0))
    e_r0 = Edge.make_line(_pt(ro, a0), _pt(pad_ro, a0))
    pad_face = Face(Wire([e_out, e_r1, e_in, e_r0]))
    pad_solid = extrude(
        pad_face.moved(Plane(origin=(0.0, 0.0, z_center - pad_width / 2.0)).location),
        amount=pad_width,
    )

    # 2. Baseplate with 4 anchor bolt holes (A-type round / B-type slotted along Z)
    bp_plane = Plane(origin=(0.0, y_base_bot, z_center), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 1.0, 0.0))
    bp_half_x = base_width / 2.0
    bp_half_z = support_width / 2.0
    bp_outer = Wire.make_polygon(
        [
            bp_plane.from_local_coords((-bp_half_x, -bp_half_z, 0.0)),
            bp_plane.from_local_coords((bp_half_x, -bp_half_z, 0.0)),
            bp_plane.from_local_coords((bp_half_x, bp_half_z, 0.0)),
            bp_plane.from_local_coords((-bp_half_x, bp_half_z, 0.0)),
        ],
        close=True,
    )
    bolt_x = bolt_span / 2.0
    bolt_z = 75.0 if support_width >= 200.0 else support_width * 0.3
    bolt_r = 13.0  # phi 26 mm
    holes = []
    for sx in (-1.0, 1.0):
        for sz in (-1.0, 1.0):
            cx, cz = sx * bolt_x, sz * bolt_z
            if not sliding:
                holes.append(
                    Wire.make_circle(
                        bolt_r,
                        Plane(
                            origin=bp_plane.from_local_coords((cx, cz, 0.0)),
                            x_dir=bp_plane.x_dir,
                            z_dir=bp_plane.z_dir,
                        ),
                    )
                )
            else:
                # Slotted hole: 26 mm wide (X) x 56 mm long (Z)
                hl = 15.0  # half straight segment length -> total 2*(15 + 13) = 56 mm
                s_e1 = Edge.make_line(
                    bp_plane.from_local_coords((cx - bolt_r, cz - hl, 0.0)),
                    bp_plane.from_local_coords((cx - bolt_r, cz + hl, 0.0)),
                )
                s_a1 = Edge.make_three_point_arc(
                    bp_plane.from_local_coords((cx - bolt_r, cz + hl, 0.0)),
                    bp_plane.from_local_coords((cx, cz + hl + bolt_r, 0.0)),
                    bp_plane.from_local_coords((cx + bolt_r, cz + hl, 0.0)),
                )
                s_e2 = Edge.make_line(
                    bp_plane.from_local_coords((cx + bolt_r, cz + hl, 0.0)),
                    bp_plane.from_local_coords((cx + bolt_r, cz - hl, 0.0)),
                )
                s_a2 = Edge.make_three_point_arc(
                    bp_plane.from_local_coords((cx + bolt_r, cz - hl, 0.0)),
                    bp_plane.from_local_coords((cx, cz - hl - bolt_r, 0.0)),
                    bp_plane.from_local_coords((cx - bolt_r, cz - hl, 0.0)),
                )
                holes.append(Wire([s_e1, s_a1, s_e2, s_a2]))
    baseplate = extrude(Face(bp_outer, holes), amount=base_t)

    # 3. Web plate (12 mm thick centered at z_center) and 5 gusset ribs (10 mm thick)
    # Clip width to 710 mm (<= 2 * 410 * sin(60°) = 710.14 mm) so web seats cleanly beneath wear pad.
    web_half_x = min(base_width / 2.0 - 5.0, ro * math.sin(math.radians(60.0)) - 0.1)
    y_horn_top = -pad_ro * math.cos(math.radians(60.0))  # -210 mm
    pad_outer_cut = Solid.make_cylinder(
        pad_ro,
        max(pad_width, support_width) + 20.0,
        Plane(origin=(0.0, 0.0, z_center - max(pad_width, support_width) / 2.0 - 10.0), z_dir=(0.0, 0.0, 1.0)),
    )
    web_t = 12.0
    web = Solid.make_box(
        2.0 * web_half_x,
        y_horn_top - y_base_top,
        web_t,
        Plane(origin=(-web_half_x, y_base_top - 0.1, z_center - web_t / 2.0)),
    ).cut(pad_outer_cut)

    rib_t = 10.0
    rib_positions = (-335.0, -170.0, 0.0, 170.0, 335.0)
    ribs = []
    for rx in rib_positions:
        if abs(rx) + rib_t / 2.0 > web_half_x:
            continue
        # Ensure rib top meets wear pad OD cleanly with small overlap inside pad (pad_ro - 0.5)
        rib = Solid.make_box(
            rib_t,
            y_horn_top - y_base_top,
            support_width,
            Plane(origin=(rx - rib_t / 2.0, y_base_top - 0.1, z_center - support_width / 2.0)),
        ).cut(
            Solid.make_cylinder(
                pad_ro,
                support_width + 20.0,
                Plane(origin=(0.0, 0.0, z_center - support_width / 2.0 - 10.0), z_dir=(0.0, 0.0, 1.0)),
            )
        )
        ribs.append(rib)

    fused = pad_solid.fuse(baseplate, web, *ribs)
    # Also ensure zero residual penetration into shell OD
    shell_cut = Solid.make_cylinder(
        ro,
        max(pad_width, support_width) + 40.0,
        Plane(origin=(0.0, 0.0, z_center - max(pad_width, support_width) / 2.0 - 20.0), z_dir=(0.0, 0.0, 1.0)),
    )
    fused = fused.cut(shell_cut)
    solids = fused.solids()
    if len(solids) != 1:
        raise ValueError(f"120-deg heavy saddle produced {len(solids)} solids (expected 1)")
    return solids[0]


def build_components(spec: dict):
    """Return named solids; repeated items share master geometry, never fuse tubes."""
    p = parameters(spec)
    thermal(spec)
    from build123d import Solid, Plane, Location, Axis, Face, Wire, extrude

    def cyl(r, h, z=0, x=0, y=0, direction=(0, 0, 1)):
        return Solid.make_cylinder(r, h, Plane(origin=(x, y, z), z_dir=direction))

    def ring(ro, ri, h, z=0):
        return cyl(ro, h, z).cut(cyl(ri, h, z))

    def box(x, y, z, dx, dy, dz):
        return Solid.make_box(dx, dy, dz, Plane(origin=(x, y, z)))

    def drilled_face_extrude(ro, h, hole_specs, z=0):
        """Fast exact 2D planar Face extrusion for multi-hole tubesheets, baffles & flanges."""
        pl = Plane(origin=(0, 0, z))
        outer = Wire.make_circle(ro, pl)
        inner = [
            Wire.make_circle(hr, Plane(origin=(hx, hy, z)))
            for hx, hy, hr in hole_specs
        ]
        return extrude(Face(outer, inner), amount=h)

    ri = p["shell_id"] / 2
    ro = ri + p["shell_wall"]
    length = p["tube_length"]
    t = p["tube_sheet_thickness"]
    ch_f = p["channel_length"]
    ch_r = p["rear_channel_length"]
    ft = p["flange_thickness"]
    fr = p["flange_od"] / 2
    positions = tube_positions(p)
    active = length - 2 * t
    is_bem = p["head_type"] == "elliptical_eha" or p["tube_passes"] == 4
    components = []

    def add(name, shape):
        shape = deepcopy(shape)
        shape.label = name
        components.append(shape)

    # 1. Shell & shell-side nozzles (N1, N2, plus optional N5/N6)
    shell = ring(ro, ri, active, t)
    bz = baffle_z_centers(p)
    bh = p["baffle_thickness"]
    if is_bem:
        # Bay 0 (z in [40, 177]) and Bay 24 (z in [4323, 4460]):
        # N1 (+Y, z=114) clears front TS by 20 mm and baffle_00 by 9 mm (OD 108 -> [60, 168])
        # N2 (-Y, z=4386) clears rear TS by 20 mm and baffle_23 by 9 mm (OD 108 -> [4332, 4440])
        n1_z = t + 74.0
        n2_z = length - t - 74.0
        n_od = p["nozzle_od"]
        n_w = p["nozzle_wall"]
        n_len = p["nozzle_length"]
        ni = n_od / 2.0 - n_w
        shell = shell.cut(cyl(ni, ro + 10.0, z=n1_z, direction=(0, 1, 0)))
        shell = shell.cut(cyl(ni, ro + 10.0, z=n2_z, direction=(0, -1, 0)))
        add("shell_nozzle_N1", _make_flanged_nozzle(ro, n_od, n_w, n_len, n1_z, +1, with_flange=p["nozzle_flanges"]))
        add("shell_nozzle_N2", _make_flanged_nozzle(ro, n_od, n_w, n_len, n2_z, -1, with_flange=p["nozzle_flanges"]))
        if p["vent_nozzle_od"] is not None:
            vz = t + active / 2.0
            v_od = p["vent_nozzle_od"]
            v_w = p["vent_nozzle_wall"]
            v_len = p["vent_nozzle_length"]
            vi = v_od / 2.0 - v_w
            shell = shell.cut(cyl(vi, ro + 10.0, z=vz, direction=(0, 1, 0)))
            shell = shell.cut(cyl(vi, ro + 10.0, z=vz, direction=(0, -1, 0)))
            add("vent_nozzle_N5", _make_flanged_nozzle(ro, v_od, v_w, v_len, vz, +1, with_flange=p["nozzle_flanges"]))
            add("drain_nozzle_N6", _make_flanged_nozzle(ro, v_od, v_w, v_len, vz, -1, with_flange=p["nozzle_flanges"]))
    else:
        nr = p["nozzle_od"] / 2
        ni = nr - p["nozzle_wall"]
        # Legacy 2-pass: both shell nozzles on +X.
        for z in (t + 0.15 * active, t + 0.85 * active):
            shell = shell.cut(cyl(ni, ro + 1, z=z, direction=(1, 0, 0)))
            nozzle = cyl(nr, ro + p["nozzle_length"], z=z, direction=(1, 0, 0)).cut(
                cyl(ni, ro + p["nozzle_length"], z=z, direction=(1, 0, 0)), cyl(ro, length)
            )
            add(f"shell_nozzle_{len(components)}", nozzle)
    add("shell", shell)

    # 2. Tubes (single master, never fused)
    tube = ring(p["tube_od"] / 2, p["tube_od"] / 2 - p["tube_wall"], length)
    for i, (x, y) in enumerate(positions):
        add(f"tube_{i:03}", tube.moved(Location((x, y, 0))))

    # 3. Tubesheets (fast 2D-Face-extrude)
    ts_holes = [(x, y, (p["tube_od"] + p["hole_clearance"]) / 2.0) for x, y in positions]
    ts_holes.extend((x, y, p["flange_bolt_hole"] / 2.0) for x, y in bolt_positions(p))
    sheet = drilled_face_extrude(fr, t, ts_holes)
    if is_bem:
        def web(hw,z,d,front):
            if front:
                return box(-hw,-ri,z,hw*2,ri*2,d).fuse(box(0,-hw,z,ri,2*hw,d)).intersect(cyl(ri,d,z)).solids()[0]
            return box(-ri,-hw,z,ri*2,2*hw,d).intersect(cyl(ri,d,z)).solids()[0]
        # Coplanar gasket seat and web grooves. Thread envelopes, no helical cut.
        taps = [cyl(8,26,t-25,x,y) for x,y in tie_rod_positions(p)]
        frontseat = ring(430,398,6,-1).fuse(web(6,-1,6,True))
        backseat = ring(430,398,6,t-5).fuse(web(6,t-5,6,False))
        add("tube_sheet_front", sheet.cut(frontseat,*taps).solids()[0])
        add("tube_sheet_rear", sheet.cut(backseat).solids()[0].moved(Location((0,0,length-t))))

    else:
        add("tube_sheet_front", sheet)
        add("tube_sheet_rear", sheet.moved(Location((0, 0, length - t))))

    # 4. Segmental baffles + optional tie rods & spacer tubes
    br = ri - p["baffle_clearance"]
    if p["baffle_cut_pct"] is not None:
        # 25% horizontal cut -> cut_y = shell_id * 0.25 = 200 mm from center
        cut_y = p["shell_id"] * (p["baffle_cut_pct"] / 100.0)
    else:
        cut_y = round(0.55 * br / p["tube_pitch"]) * p["tube_pitch"]
    baffle_holes = [
        (x, y, (p["tube_od"] + p["baffle_hole_clearance"]) / 2.0) for x, y in positions
    ]
    tr_pts = tie_rod_positions(p)
    tr_d = p["tie_rod_diameter"]
    baffle_holes.extend((tx, ty, (tr_d + 0.6) / 2.0) for tx, ty in tr_pts)
    if is_bem:
        # Three one-end capped dummy tubes, 20 mm projections beyond outer faces.
        start = bz[0]-bh/2-20
        run = bz[-1]-bz[0]+bh+40
        for j,y in enumerate((-144,0,144)):
            baffle_holes.append((0,y,16.2))
            add(f"dummy_{j}",cyl(16,run,start,0,y).cut(cyl(14,run,start+2,0,y)))
        # Continuous peripheral seals in open notches, four pairs.
        slots=[]
        for j,(y,x,width) in enumerate([(55.426,368,25),(138.564,320,51)]):
            for u in (-1,1):
                for v in (-1,1):
                    a=x if u>0 else -x-width
                    add(f"sealstrip_{j}_{u}_{v}",box(a,v*y-3,bz[0]-bh/2,width,6,bz[-1]-bz[0]+bh))
                    slots.append(box(x if u>0 else -410,v*y-3.1,-1,410-x,6.2,bh+2))
    else:
        slots=[]
    baffle = drilled_face_extrude(br, bh, baffle_holes).cut(
        box(-br - 1, cut_y, -1, 2 * br + 2, 2 * br + 2, bh + 2), *slots
    )
    for i, zc in enumerate(bz):
        if is_bem:
            # Flip parity so baffle_00 (solid top) guides N1 (+Y) downward across tube bundle,
            # and baffle_23 (solid bottom) guides bundle flow up into N2 (-Y) outlet.
            part = baffle.rotate(Axis.Z, 180) if i % 2 == 0 else baffle
        else:
            part = baffle if i % 2 == 0 else baffle.rotate(Axis.Z, 180)
        add(f"baffle_{i:02}", part.moved(Location((0, 0, zc - bh / 2.0))))

    if tr_pts:
        rod_len = (bz[-1] + bh / 2.0 - t) if (is_bem and bz) else active
        rod_master = cyl(tr_d / 2.0, rod_len+22+35, t-22)
        nut_plane=Plane(origin=(0,0,t+rod_len))
        nut_pts=[(24/math.sqrt(3)*math.cos(i*math.pi/3),24/math.sqrt(3)*math.sin(i*math.pi/3),t+rod_len) for i in range(6)]
        nut = extrude(Face(Wire.make_polygon(nut_pts,close=True),[Wire.make_circle(8,nut_plane)]),amount=14.8)
        for i, (tx, ty) in enumerate(tr_pts):
            add(f"tie_rod_{i}", rod_master.moved(Location((tx, ty, 0))))
            for j in range(2):
                add(f"locknut_{i}_{j}", nut.moved(Location((tx,ty,j*14.8))))
        if is_bem and bz:
            # OD25 ID18 spacer over M16 envelope
            bay_ranges = [(t, bz[0] - bh / 2.0)] + [
                (bz[j] + bh / 2.0, bz[j + 1] - bh / 2.0) for j in range(len(bz) - 1)
            ]
            sp_masters = {}
            for bay_j, (z0, z1) in enumerate(bay_ranges):
                sp_len = z1 - z0
                if sp_len <= 0.1:
                    continue
                key = round(sp_len, 3)
                if key not in sp_masters:
                    sp_masters[key] = ring(12.5, 9.0, sp_len, 0.0)
                sp_solid = sp_masters[key]
                for rod_i, (tx, ty) in enumerate(tr_pts):
                    add(f"spacer_{rod_i}_{bay_j:02}", sp_solid.moved(Location((tx, ty, z0))))

    # 5. Channels & tube-side nozzles (N3/N4)
    front = ring(ro, ri, ch_f+int(is_bem), -ch_f)
    if is_bem and p["tube_passes"] == 4:
        # Eccentric N3 (-Y) and N4 (+Y) at x=+110 clear the vertical divider (|x|<=5) cleanly:
        # N3 enters P4 (+X,-Y), N4 exits P1 (+X,+Y); turnaround chamber is (-X) half.
        tn_od = p["tube_nozzle_od"]
        tn_w = p["tube_nozzle_wall"]
        tn_len = p["tube_nozzle_length"]
        tn_i = tn_od / 2.0 - tn_w
        x_off = 110.0
        z_mid = -ch_f / 2.0
        front = front.cut(cyl(tn_i, ro + 10.0, z=z_mid, x=x_off, direction=(0, -1, 0)))
        front = front.cut(cyl(tn_i, ro + 10.0, z=z_mid, x=x_off, direction=(0, 1, 0)))
        add(
            "water_nozzle_N3",
            _make_flanged_nozzle(ro, tn_od, tn_w, tn_len, z_mid, -1, x_pos=x_off, with_flange=p["nozzle_flanges"]),
        )
        add(
            "water_nozzle_N4",
            _make_flanged_nozzle(ro, tn_od, tn_w, tn_len, z_mid, +1, x_pos=x_off, with_flange=p["nozzle_flanges"]),
        )
    else:
        nr = p["nozzle_od"] / 2
        ni = nr - p["nozzle_wall"]
        for sign in (-1, 1):
            front = front.cut(cyl(ni, ro + 1, z=-ch_f / 2, direction=(0, sign, 0)))
            nozzle = cyl(
                nr, ro + p["nozzle_length"], z=-ch_f / 2, direction=(0, sign, 0)
            ).cut(
                cyl(ni, ro + p["nozzle_length"], z=-ch_f / 2, direction=(0, sign, 0)),
                cyl(ro, ch_f, -ch_f),
            )
            add(f"water_nozzle_{sign}", nozzle)
    add("channel_front", front)
    add("channel_rear", ring(ro, ri, ch_r+int(is_bem), length-int(is_bem)))

    # 6. Heads / Covers
    if p["head_type"] == "elliptical_eha":
        h0 = p["head_straight_flange"]
        hi = p["head_crown_height"]
        ho = hi + p["cover_thickness"]
        add("elliptical_head_front", _make_revolved_elliptical_head(ri, ro, h0, hi, ho, -ch_f, -1))
        add("elliptical_head_rear", _make_revolved_elliptical_head(ri, ro, h0, hi, ho, length + ch_r, +1))
    else:
        for name, z in (("front", -ch_f - p["cover_thickness"]), ("rear", length + ch_r)):
            add("flat_head_" + name, cyl(ro, p["cover_thickness"], z))

    # 7. Pass Dividers (extended into BOTH elliptical head cavities when head_type == elliptical_eha)
    dw = p["divider_thickness"]
    if p["tube_passes"] == 4:
        if p["head_type"] == "elliptical_eha":
            h0 = p["head_straight_flange"]
            hi = p["head_crown_height"]
            head_in_ext = h0 + hi
            front_cavity = cyl(ri, ch_f, -ch_f).fuse(_make_inner_head_cavity(ri, h0, hi, -ch_f, -1)).solids()[0]
            rear_cavity = cyl(ri, ch_r, length).fuse(_make_inner_head_cavity(ri, h0, hi, length + ch_r, +1)).solids()[0]
            v_web = box(-dw / 2.0, -ri, -ch_f - head_in_ext - 5.0, dw, 2.0 * ri, ch_f + head_in_ext + 5.0)
            h_half = box(0.0, -dw / 2.0, -ch_f - head_in_ext - 5.0, ri, dw, ch_f + head_in_ext + 5.0)
            front_div = front_cavity.intersect(v_web.fuse(h_half))
            rear_div = rear_cavity.intersect(box(-ri, -dw / 2.0, length, 2.0 * ri, dw, ch_r + head_in_ext + 5.0))
        else:
            v_web = box(-dw / 2.0, -ri, -ch_f, dw, 2.0 * ri, ch_f)
            h_half = box(0.0, -dw / 2.0, -ch_f, ri, dw, ch_f)
            front_div = cyl(ri, ch_f, -ch_f).intersect(v_web.fuse(h_half))
            rear_div = cyl(ri, ch_r, length).intersect(box(-ri, -dw / 2.0, length, 2.0 * ri, dw, ch_r))
        if front_div is None or len(front_div.solids()) != 1:
            raise ValueError("front 4-pass T-divider did not form one solid")
        if rear_div is None or len(rear_div.solids()) != 1:
            raise ValueError("rear 4-pass divider did not form one solid")
        add("pass_divider_front", front_div.solids()[0].fuse(web(5,0,1,True)).solids()[0])
        add("pass_divider_rear", rear_div.solids()[0].fuse(web(5,length-1,1,False)).solids()[0])
    else:
        # Curved ends follow the actual header bore. A straight chord-ended plate
        # leaves two additional crescent fluid pockets in the ideal CAD section.
        divider = cyl(ri, ch_f, -ch_f).intersect(box(-ri, -dw / 2, -ch_f, 2 * ri, dw, ch_f))
        if divider is None or len(divider.solids()) != 1:
            raise ValueError("pass divider did not form one solid")
        add("pass_divider", divider.solids()[0])

    # 8. Main Flanges, Gaskets & M20x125 Stud Bolts with Hex Nuts
    b_pts = bolt_positions(p)
    bolt_holes_only = [(x, y, p["flange_bolt_hole"] / 2.0) for x, y in b_pts]
    flange_master = drilled_face_extrude(fr, ft, [(0.0, 0.0, ro), *bolt_holes_only])
    if is_bem:
        gt = 4.0 # Installed envelope only. No compression claim.
        add("gasket_front",ring(428,399,gt,1).fuse(web(5,1,gt,True)).solids()[0])
        add("gasket_rear",ring(428,399,gt,length-5).fuse(web(5,length-5,gt,False)).solids()[0])
        add("main_flange_0", flange_master.moved(Location((0,0,-ft-gt))).fuse(ring(429,410,5,-4)).solids()[0])
        add("main_flange_1", flange_master.moved(Location((0,0,length+gt))).fuse(ring(429,410,5,length-1)).solids()[0])
        if b_pts:
            bolt_front_master = _make_stud_bolt_with_nuts(-ft - gt, t, bolt_d=20.0, stud_len=140.0, nut_af=30.0, nut_h=18.0)
            bolt_rear_master = _make_stud_bolt_with_nuts(length - t, length + gt + ft, bolt_d=20.0, stud_len=140.0, nut_af=30.0, nut_h=18.0)
            for i, (bx, by) in enumerate(b_pts):
                add(f"bolt_front_{i:02}", bolt_front_master.moved(Location((bx, by, 0))))
                add(f"bolt_rear_{i:02}", bolt_rear_master.moved(Location((bx, by, 0))))
    else:
        flange_zs = (-ft, length) if p["shell_flange_count"] == 2 else (t, length - t - ft, -ft, length)
        for i, z in enumerate(flange_zs):
            add(f"main_flange_{i}", flange_master.moved(Location((0, 0, z))))

    # 9. Saddles
    sw = p["support_width"]
    z0, z1 = saddle_z_centers(p)
    if p["saddle_type"] == "heavy_120_5rib":
        for i, (zc, is_sliding) in enumerate(((z0, False), (z1, True))):
            add(
                f"saddle_{i}",
                _make_heavy_120_saddle(
                    ro=ro,
                    support_height=p["support_height"],
                    support_width=sw,
                    base_width=p["saddle_base_width"],
                    bolt_span=p["saddle_bolt_span"],
                    pad_width=p["saddle_wear_pad_width"],
                    pad_thick=p["saddle_wear_pad_thickness"],
                    z_center=zc,
                    sliding=is_sliding,
                ),
            )
    else:
        # Legacy simple block saddle: inner radius matches shell OD (zero-volume contact).
        saddle = box(
            -0.6 * p["shell_id"],
            -ro - p["support_height"],
            0,
            1.2 * p["shell_id"],
            p["support_height"] + 0.4 * ro,
            sw,
        ).cut(cyl(ro, sw))
        for i, zc in enumerate((z0, z1)):
            add(f"saddle_{i}", saddle.moved(Location((0, 0, zc - sw / 2))))
    return components


def build_kerosene_cooler(spec: dict):
    from build123d import Compound

    return Compound(label=spec["part"]["name"], children=build_components(spec))

