"""ISO 273:1979 clearance-hole diameters, in millimetres.

Fine, medium, and coarse are the three series. The diameters below are the
published table, not a formula. A nominal that is absent is rejected.
"""

from __future__ import annotations


# (fine, medium, coarse). Confirmed against the published series for the
# sizes this checker accepts. M1, M1.2, M1.4, and nominals above M64 are
# omitted on purpose.
_HOLES_MM: dict[str, tuple[float, float, float]] = {
    "M1.6": (1.7, 1.8, 2.0),
    "M2": (2.2, 2.4, 2.6),
    "M2.5": (2.7, 2.9, 3.1),
    "M3": (3.2, 3.4, 3.6),
    "M3.5": (3.7, 3.9, 4.2),
    "M4": (4.3, 4.5, 4.8),
    "M5": (5.3, 5.5, 5.8),
    "M6": (6.4, 6.6, 7.0),
    "M8": (8.4, 9.0, 10.0),
    "M10": (10.5, 11.0, 12.0),
    "M12": (13.0, 13.5, 14.5),
    "M14": (15.0, 15.5, 16.5),
    "M16": (17.0, 17.5, 18.5),
    "M18": (19.0, 20.0, 21.0),
    "M20": (21.0, 22.0, 24.0),
    "M22": (23.0, 24.0, 26.0),
    "M24": (25.0, 26.0, 28.0),
    "M27": (28.0, 30.0, 32.0),
    "M30": (31.0, 33.0, 35.0),
    "M33": (34.0, 36.0, 38.0),
    "M36": (37.0, 39.0, 42.0),
    "M39": (40.0, 42.0, 45.0),
    "M42": (43.0, 45.0, 48.0),
    "M45": (46.0, 48.0, 52.0),
    "M48": (50.0, 52.0, 56.0),
    "M52": (54.0, 56.0, 62.0),
    "M56": (58.0, 62.0, 66.0),
    "M60": (62.0, 66.0, 70.0),
    "M64": (66.0, 70.0, 74.0),
}

_SERIES = {"fine": 0, "medium": 1, "coarse": 2}


def clearance_diameter_mm(nominal: str, series: str) -> float:
    """Return the ISO 273 hole diameter for a nominal and a series.

    ``nominal`` is ``M10``. ``series`` is ``fine``, ``medium``, or ``coarse``.
    """
    if not isinstance(nominal, str) or not nominal:
        raise ValueError(f"ISO 273 nominal must be a string such as 'M10', got {nominal!r}")
    key = nominal[0].upper() + nominal[1:] if nominal[0] in {"M", "m"} else nominal
    if series not in _SERIES:
        names = ", ".join(_SERIES)
        raise ValueError(f"ISO 273 series must be one of {names}, got {series!r}")
    row = _HOLES_MM.get(key)
    if row is None:
        raise ValueError(
            f"ISO 273 nominal {nominal!r} is not in this checker's table; "
            "the diameter is not guessed"
        )
    return row[_SERIES[series]]
