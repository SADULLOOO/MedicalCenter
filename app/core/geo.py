"""Geographic helpers: Tajikistan bounding-box validation + haversine distance."""
from __future__ import annotations

import math

from app.core.config import settings
from app.core.errors import invalid


def validate_tj_coordinates(latitude: float, longitude: float) -> None:
    """Reject coordinates outside Tajikistan's bounding box (TZ / platform spec)."""
    if not (settings.tj_lat_min <= latitude <= settings.tj_lat_max):
        raise invalid(
            f"Latitude {latitude} is outside Tajikistan "
            f"({settings.tj_lat_min}–{settings.tj_lat_max}).",
            code="coordinates_out_of_bounds",
        )
    if not (settings.tj_lon_min <= longitude <= settings.tj_lon_max):
        raise invalid(
            f"Longitude {longitude} is outside Tajikistan "
            f"({settings.tj_lon_min}–{settings.tj_lon_max}).",
            code="coordinates_out_of_bounds",
        )


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in kilometres."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
