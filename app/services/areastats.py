"""Land-cover breakdown for an arbitrary area drawn on the map, plus a
planning-grade estimate of how many holdings that cropland represents.

Source: ESA WorldCover 10 m (v200) — the same dataset the farmland check uses,
read straight from the ESA open-data bucket over HTTP range requests.

Two different qualities of number come out of this, and they are labelled as
such in the response:

* **Measured** — the land-cover split and therefore the cropland *area*. This is
  a direct pixel count against a validated map.
* **Estimated** — `holdings`, which is cropland area divided by the average
  operational holding size for the state (Agriculture Census 2015-16). It is an
  order-of-magnitude planning figure, NOT a count of farms: it cannot see where
  one farmer works several plots or several farmers share one. Reasonable at
  district scale, rough at village scale.

Counting actual parcels needs field-boundary delineation (a multi-temporal
segmentation model) — segmentation of a single NDVI scene was tried and traces
roads, not field bunds, because neighbouring plots carry the same crop at the
same growth stage.
"""

from __future__ import annotations

import asyncio
import math
import os
from typing import Any, Optional

from ..config import get_settings
from . import cache
from .geo import bbox, centroid, polygon_area_ha

_CLASS_NAMES = {
    10: "tree_cover", 20: "shrubland", 30: "grassland", 40: "cropland",
    50: "built_up", 60: "bare", 70: "snow_ice", 80: "water",
    90: "wetland", 95: "mangroves", 100: "moss_lichen",
}
_TILE_DEG = 3
_BUCKET = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com"
           "/v200/2021/map/ESA_WorldCover_10m_2021_v200_{ns}{ew}_Map.tif")

# Average operational holding size, hectares — Agriculture Census 2015-16.
# Used only to turn measured cropland area into an indicative holding count.
_HOLDING_HA = {
    "punjab": 3.62, "haryana": 2.22, "rajasthan": 2.73, "gujarat": 1.92,
    "madhya pradesh": 1.78, "maharashtra": 1.34, "karnataka": 1.55,
    "andhra pradesh": 0.94, "telangana": 1.00, "tamil nadu": 0.75,
    "kerala": 0.18, "odisha": 0.95, "west bengal": 0.76, "bihar": 0.39,
    "uttar pradesh": 0.73, "jharkhand": 1.03, "chhattisgarh": 1.36,
    "assam": 1.10, "himachal pradesh": 0.95, "uttarakhand": 0.89,
    "jammu and kashmir": 0.62, "goa": 1.03, "tripura": 0.42,
    "manipur": 1.16, "meghalaya": 1.16, "nagaland": 5.06, "mizoram": 1.14,
    "arunachal pradesh": 3.34, "sikkim": 1.29,
}
_HOLDING_INDIA = 1.08


def _tile_name(tlon: int, tlat: int) -> str:
    ns = f"{'N' if tlat >= 0 else 'S'}{abs(tlat):02d}"
    ew = f"{'E' if tlon >= 0 else 'W'}{abs(tlon):03d}"
    return _BUCKET.format(ns=ns, ew=ew)


def _tiles_for(minx: float, miny: float, maxx: float, maxy: float) -> list[str]:
    """WorldCover ships 3x3 degree tiles; a big selection can span several."""
    urls = []
    tlat = int(math.floor(miny / _TILE_DEG) * _TILE_DEG)
    while tlat <= maxy:
        tlon = int(math.floor(minx / _TILE_DEG) * _TILE_DEG)
        while tlon <= maxx:
            urls.append(_tile_name(tlon, tlat))
            tlon += _TILE_DEG
        tlat += _TILE_DEG
    return urls


def _count_classes(geometry: dict[str, Any], max_px: int) -> dict[str, int]:
    """Blocking: pixel count per WorldCover class inside the polygon.

    Reads decimated so a large selection stays bounded in memory; the same
    decimation factor is used for every tile, so counts stay comparable and the
    resulting proportions are unbiased. Nearest-neighbour (rasterio's default)
    keeps class codes intact.
    """
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.windows import from_bounds

    os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("CPL_VSIL_CURL_USE_HEAD", "NO")

    minx, miny, maxx, maxy = bbox(geometry)
    # WorldCover is a 1/12000-degree grid; work out one decimation factor.
    full_w = max(1, int(round((maxx - minx) * 12000)))
    full_h = max(1, int(round((maxy - miny) * 12000)))
    step = max(1, math.ceil(math.sqrt(full_w * full_h / max_px)))

    totals: dict[int, int] = {}
    for url in _tiles_for(minx, miny, maxx, maxy):
        try:
            with rasterio.open(f"/vsicurl/{url}") as ds:
                # Clip the request to what this tile actually covers.
                b = ds.bounds
                cx0, cy0 = max(minx, b.left), max(miny, b.bottom)
                cx1, cy1 = min(maxx, b.right), min(maxy, b.top)
                if cx0 >= cx1 or cy0 >= cy1:
                    continue
                win = from_bounds(cx0, cy0, cx1, cy1, ds.transform)
                out_h = max(1, int(win.height // step))
                out_w = max(1, int(win.width // step))
                data = ds.read(1, window=win, out_shape=(out_h, out_w))
                transform = ds.window_transform(win) * rasterio.Affine.scale(
                    win.width / out_w, win.height / out_h)
        except Exception:  # noqa: BLE001 — a missing ocean tile is normal
            continue
        if data.size == 0:
            continue
        try:
            inside = ~geometry_mask([geometry], out_shape=data.shape,
                                    transform=transform, invert=False)
            pixels = data[inside]
        except Exception:  # noqa: BLE001 — degenerate geometry: use the window
            pixels = data.ravel()
        pixels = pixels[pixels > 0]
        if pixels.size == 0:
            continue
        vals, counts = np.unique(pixels, return_counts=True)
        for v, c in zip(vals, counts):
            totals[int(v)] = totals.get(int(v), 0) + int(c)
    return {str(k): v for k, v in totals.items()}


async def summarize(geometry: dict[str, Any],
                    state: Optional[str] = None) -> dict[str, Any]:
    """Land-cover breakdown + cropland area + indicative holding count."""
    s = get_settings()
    area_ha = polygon_area_ha(geometry)
    if area_ha <= 0:
        raise ValueError("Selected area is empty")
    if area_ha > s.area_summary_max_ha:
        raise ValueError(
            f"Selected area is {area_ha / 100:,.0f} km2 - please select "
            f"{s.area_summary_max_ha / 100:,.0f} km2 or less")

    key = {"geom": geometry, "v": "worldcover-v200", "px": s.area_summary_max_pixels}
    counts = cache.load_json("area-landcover", key, s.cache_ttl_geo)
    if counts is None:
        counts = await asyncio.wait_for(
            asyncio.to_thread(_count_classes, geometry, s.area_summary_max_pixels),
            timeout=s.area_summary_timeout)
        cache.save_json("area-landcover", key, counts)

    total_px = sum(counts.values())
    if not total_px:
        raise RuntimeError("No land-cover data covers the selected area")

    breakdown = []
    cropland_ha = 0.0
    for code_s, px in sorted(counts.items(), key=lambda kv: -kv[1]):
        code = int(code_s)
        share = px / total_px
        ha = round(area_ha * share, 1)
        if code == 40:
            cropland_ha = ha
        breakdown.append({
            "class": _CLASS_NAMES.get(code, f"class_{code}"),
            "code": code, "percent": round(share * 100, 1), "area_ha": ha,
        })

    # State average holding, else the national figure.
    if not state:
        lon, lat = centroid(geometry)
        from .market import _detect_state
        try:
            state = await _detect_state(lat, lon)
        except Exception:  # noqa: BLE001 — geocoder is optional
            state = None
    key_state = (state or "").strip().lower()
    avg = _HOLDING_HA.get(key_state)
    basis = f"{state} average" if avg else "India average"
    avg = avg or _HOLDING_INDIA

    return {
        "area_ha": round(area_ha, 1),
        "area_km2": round(area_ha / 100, 2),
        "state": state,
        "measured": {
            "cropland_ha": cropland_ha,
            "cropland_percent": round(100 * cropland_ha / area_ha, 1) if area_ha else 0,
            "land_cover": breakdown,
        },
        "estimated": {
            "holdings": int(round(cropland_ha / avg)) if avg else None,
            "avg_holding_ha": avg,
            "basis": basis,
            "note": "Cropland area divided by the average operational holding "
                    "size (Agriculture Census 2015-16). An indicative planning "
                    "figure, not a count of farms or farmers.",
        },
        "source": "ESA WorldCover 10 m (v200, 2021)",
    }
