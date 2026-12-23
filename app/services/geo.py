"""Geometry helpers — area and bounding box for GeoJSON polygons."""

import math
from typing import Any

_EARTH_RADIUS_M = 6_378_137.0  # WGS-84 equatorial radius


def polygon_area_ha(geometry: dict[str, Any]) -> float:
    """Approximate polygon area in hectares using a spherical excess formula.

    Accurate to well within 1% for field-sized polygons, which is plenty for
    agronomy. Expects a GeoJSON Polygon (outer ring only is used).
    """
    ring = geometry["coordinates"][0]
    if len(ring) < 4:
        return 0.0

    area = 0.0
    for i in range(len(ring) - 1):
        lon1, lat1 = math.radians(ring[i][0]), math.radians(ring[i][1])
        lon2, lat2 = math.radians(ring[i + 1][0]), math.radians(ring[i + 1][1])
        area += (lon2 - lon1) * (2 + math.sin(lat1) + math.sin(lat2))

    area = abs(area * _EARTH_RADIUS_M * _EARTH_RADIUS_M / 2.0)
    return round(area / 10_000.0, 4)  # m^2 -> hectares


def bbox(geometry: dict[str, Any]) -> tuple[float, float, float, float]:
    """Return (min_lon, min_lat, max_lon, max_lat)."""
    ring = geometry["coordinates"][0]
    lons = [pt[0] for pt in ring]
    lats = [pt[1] for pt in ring]
    return min(lons), min(lats), max(lons), max(lats)


def raster_dims(
    box: tuple[float, float, float, float],
    res_m: float = 10.0,
    cap: int = 384,
    floor: int = 32,
) -> tuple[int, int]:
    """Pixel (width, height) to sample a bbox at ~res_m ground resolution."""
    min_lon, min_lat, max_lon, max_lat = box
    mid_lat = math.radians((min_lat + max_lat) / 2)
    dx_m = (max_lon - min_lon) * 111_320 * math.cos(mid_lat)
    dy_m = (max_lat - min_lat) * 110_540
    w = int(min(cap, max(floor, round(dx_m / res_m))))
    h = int(min(cap, max(floor, round(dy_m / res_m))))
    return w, h


def centroid(geometry: dict[str, Any]) -> tuple[float, float]:
    """Return (lon, lat) centroid of the polygon's outer ring."""
    ring = geometry["coordinates"][0][:-1]  # drop repeated closing vertex
    lon = sum(pt[0] for pt in ring) / len(ring)
    lat = sum(pt[1] for pt in ring) / len(ring)
    return lon, lat
