"""Four quadrants on ONE triangular lattice. Geometry candidate, not shop dimensions."""

from math import ceil, hypot, isfinite, sqrt
from pathlib import Path

import yaml


SAMPLE = Path(__file__).with_name("candidate.yaml")
SIGNS = ((-1, 1), (-1, -1), (1, -1), (1, 1))
FIELDS = set("""
unit tubes pitch od wall length tube_envelope sheet_od sheet_thickness sheet_hole
baffle_od baffle_thickness baffles spacing cut_fraction baffle_hole
lane_width lane_web cut_web edge_web
""".split())


def read_spec(path=SAMPLE):
    p = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    check(p)
    return p


def check(p):
    if not isinstance(p, dict) or set(p) != FIELDS or p["unit"] != "mm":
        raise ValueError("expected complete candidate dimensions in mm")
    for key in FIELDS - {"unit"}:
        x = p[key]
        if type(x) not in (int, float) or not 0 < x <= 1e6 or not isfinite(x):
            raise ValueError(f"invalid {key}")
    n, b = p["tubes"], p["baffles"]
    if type(n) is not int or n % 4 or n > 1000:
        raise ValueError("tubes must be a multiple of four up to 1000")
    if type(b) is not int or b > 100:
        raise ValueError("baffles must be an integer up to 100")
    if not 2 * p["wall"] < p["od"]:
        raise ValueError("tube bore")
    for name in ("sheet_hole", "baffle_hole"):
        if not p["od"] < p[name] < p["pitch"]:
            raise ValueError(name)
    if not 0 < p["cut_fraction"] < 0.5:
        raise ValueError("cut_fraction")
    if p["pitch"] < 1 or p["baffle_od"] > 300 * p["pitch"]:
        raise ValueError("lattice size outside prototype limits")
    span = (b - 1) * p["spacing"] + p["baffle_thickness"]
    if (p["spacing"] <= p["baffle_thickness"]
            or span >= p["length"] - 2 * p["sheet_thickness"]):
        raise ValueError("axial overlap")


def cut_height(p):
    return p["baffle_od"] * (0.5 - p["cut_fraction"])


def sites(p):
    """Return stable lattice addresses, proposed pass, x and y in millimetres."""
    check(p)
    u = p["pitch"] / 2
    lane = (p["lane_width"] + p["sheet_hole"]) / 2 + p["lane_web"]
    radius = min(
        (p["tube_envelope"] - p["od"]) / 2,
        (p["sheet_od"] - p["sheet_hole"]) / 2 - p["edge_web"],
        (p["baffle_od"] - p["baffle_hole"]) / 2 - p["edge_web"],
    )
    candidates = []
    bound = ceil(radius / u)
    for j in range(1, bound + 1):
        y = j * u * sqrt(3)
        if y < lane or abs(y - cut_height(p)) < p["baffle_hole"] / 2 + p["cut_web"]:
            continue
        for i in range(1 if j % 2 else 2, bound + 1, 2):
            q = i * i + 3 * j * j
            if i * u >= lane and sqrt(q) * u <= radius:
                candidates.append((q, j, i))
    count = p["tubes"] // 4
    if len(candidates) < count:
        raise ValueError(f"fixed lattice has {len(candidates)} sites per pass, need {count}")
    # Integer rank avoids a floating point tie across rows at the outer rim.
    chosen = sorted(candidates)[:count]
    return [
        (f"P{k}_{i}_{j}", k, sx * i * u, sy * j * u * sqrt(3))
        for k, (sx, sy) in enumerate(SIGNS, 1) for _, j, i in chosen
    ]


def audit(p, rows):
    """Independent inverse-lattice and clearance tests, including mirror pairing."""
    check(p)
    if len(rows) != p["tubes"]:
        raise ValueError("count")
    pitch = p["pitch"]
    groups = [set() for _ in SIGNS]
    for key, k, x, y in rows:
        if not (isfinite(x) and isfinite(y)):
            raise ValueError("non-finite site")
        if type(k) is not int or k not in (1, 2, 3, 4):
            raise ValueError("pass")
        sx, sy = SIGNS[k - 1]
        if min(sx * x, sy * y) < (p["lane_width"] + p["sheet_hole"]) / 2 + p["lane_web"] - 1e-7:
            raise ValueError(f"lane/pass {key}")
        j = round(2 * y / (sqrt(3) * pitch))
        i = 2 * round(x / pitch - j / 2) + j
        if hypot(x - i * pitch / 2, y - j * sqrt(3) * pitch / 2) > 1e-7:
            raise ValueError(f"off lattice {key}")
        cell = abs(i), abs(j)
        if cell in groups[k - 1]:
            raise ValueError(f"duplicate {key}")
        if key != f"P{k}_{abs(i)}_{abs(j)}":
            raise ValueError(f"address {key}")
        groups[k - 1].add(cell)
        d = 2 * hypot(x, y)
        if d + p["od"] > p["tube_envelope"] + 1e-7:
            raise ValueError(f"envelope {key}")
        for part in ("sheet", "baffle"):
            web = (p[part + "_od"] - d - p[part + "_hole"]) / 2
            if web < p["edge_web"] - 1e-7:
                raise ValueError(f"rim {key}")
        gap = abs(abs(y) - (1 - 2 * p["cut_fraction"]) * p["baffle_od"] / 2)
        if gap < p["cut_web"] + p["baffle_hole"] / 2 - 1e-7:
            raise ValueError(f"cut {key}")
    if any(g != groups[0] for g in groups):
        raise ValueError("unbalanced mirror sets")
