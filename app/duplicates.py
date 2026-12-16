"""Duplicate sighting rule (FR-08): one alert per sighting, not one per scan.

A scan is a duplicate if an earlier scan that sent alerts has the same species, about the same place and is inside
the time window. It is still stored (duplicate_of is set) but creates no alert rows.

Only MASKED positions are compared, because the public role cannot read exact ones. A masked position is the centre
of a 0.1 degree cell (about 11 km), so with a radius of 1 km the rule means "the same cell": two photos 200 m apart
across a cell edge are not duplicates, and two photos 10 km apart in one cell are. A radius of 15 km or more also
joins neighbouring cells.

Scans without a location are compared with each other only. A scan with a location never matches one without.
"""

import math

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def find_duplicate(candidates, masked, window_minutes, radius_km):
    """Id of the oldest earlier scan that makes this one a duplicate, or None.
    candidates: {id, age_seconds, lat, lon} of earlier alert-sending scans of the same species (lat and lon are None
    without a location). masked: (lat, lon) of the new scan, or None. A window of 0 turns the filter off."""
    if window_minutes <= 0:
        return None
    limit = window_minutes * 60.0
    for cand in sorted(candidates, key=lambda c: (-c["age_seconds"], c["id"])):      # oldest first
        if not (0 <= cand["age_seconds"] <= limit):
            continue
        no_location = cand["lat"] is None and cand["lon"] is None
        has_location = cand["lat"] is not None and cand["lon"] is not None
        if masked is None:
            if no_location:
                return cand["id"]
        elif has_location and haversine_km(masked[0], masked[1], cand["lat"], cand["lon"]) <= radius_km:
            return cand["id"]
    return None
