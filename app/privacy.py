"""Location rules, pure functions. A location is used only when the user approved it for that scan. The exact point
is stored in its own column and never returned. Alerts and public views use the masked grid point.
"""

import math

TRUE_VALUES = {"1", "true", "yes", "on"}


class LocationError(ValueError):
    pass


def parse_flag(value):
    """True only for an explicit yes. Missing or anything else is False."""
    return value is not None and str(value).strip().lower() in TRUE_VALUES


def parse_location(lat, lon):
    """Return (lat, lon) as floats, or None if both are missing. Raises LocationError for bad values."""
    missing = [v is None or str(v).strip() == "" for v in (lat, lon)]
    if all(missing):
        return None
    if any(missing):
        raise LocationError("lat and lon must be given together")
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        raise LocationError("lat and lon must be numbers")
    if not (math.isfinite(la) and math.isfinite(lo)) or not (-90 <= la <= 90) or not (-180 <= lo <= 180):
        raise LocationError("lat must be within -90..90 and lon within -180..180")
    return la, lo


def mask_point(lat, lon, degrees):
    """Centre of the grid cell of size `degrees` that contains the point. 0.1 degrees is about 11 km."""
    if degrees <= 0:
        raise ValueError("MASK_DEGREES must be positive")

    def snap(x, lo, hi):
        cell = math.floor((x - lo) / degrees)
        centre = lo + (cell + 0.5) * degrees
        return round(min(max(centre, lo), hi), 6)

    return snap(lat, -90.0, 90.0), snap(lon, -180.0, 180.0)


def usable_location(gps_approved, lat, lon):
    """The location to use for one scan, or None. Coordinates are ignored unless gps_approved is true."""
    if not gps_approved:
        return None
    return parse_location(lat, lon)
