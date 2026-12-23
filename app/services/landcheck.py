"""Reject field boundaries drawn over built-up land or water.

Detector: **ESA WorldCover 10 m** (v200, 2021) — a validated global land-cover
map with an explicit Built-up class. We read the pixels inside the drawn polygon
and compute the fraction classified as built-up; if most of the plot is
buildings, the save is rejected. That is a direct measurement of the thing we
care about, not a proxy.

Why not a vegetation index? Four were measured against live imagery first and
all failed in both directions: fallow cropland and rooftops are spectrally
alike, and urban tree cover looks like a crop canopy. Peak NDVI passed Old Delhi
(0.64) and Gurugram (0.67); single-date NDBI called bare paddy 93% "built-up".
WorldCover separates the same sites cleanly — open countryside in Punjab,
Haryana, UP, MP, Maharashtra, AP and Gujarat measured 0.0-2.9% built-up, while
Delhi, Mumbai, Bengaluru and Kolkata centres measured 74-98%. The default
threshold of 50% sits in the middle of that gap.

Data is read straight from the ESA open-data bucket over HTTP range requests
(only the few KB covering the field), so there is no local dataset to ship.

Failure policy: this check must never be the reason a real farmer cannot save a
field. Any error — bucket unreachable, tile missing, unreadable window — ALLOWS
the save (`checked=False`), and `allow_non_farmland` overrides a wrong verdict.
"""

from __future__ import annotations

import asyncio
import math
import os
from typing import Any

from ..config import get_settings
from . import cache

# ESA WorldCover class codes we care about.
_BUILT_UP = 50
_WATER = 80
_CLASS_NAMES = {
    10: "tree cover", 20: "shrubland", 30: "grassland", 40: "cropland",
    50: "built-up", 60: "bare / sparse", 70: "snow & ice", 80: "water",
    90: "wetland", 95: "mangroves", 100: "moss & lichen",
}

_BUCKET = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com"
           "/v200/2021/map/ESA_WorldCover_10m_2021_v200_{ns}{ew}_Map.tif")


def _tile_url(lon: float, lat: float) -> str:
    """WorldCover ships 3x3 degree tiles named by their SW corner."""
    tlat = int(math.floor(lat / 3.0) * 3)
    tlon = int(math.floor(lon / 3.0) * 3)
    ns = f"{'N' if tlat >= 0 else 'S'}{abs(tlat):02d}"
    ew = f"{'E' if tlon >= 0 else 'W'}{abs(tlon):03d}"
    return _BUCKET.format(ns=ns, ew=ew)


def _bounds(geometry: dict[str, Any]) -> tuple[float, float, float, float]:
    xs, ys = [], []
    for ring in geometry.get("coordinates", []):
        for x, y in ring:
            xs.append(float(x))
            ys.append(float(y))
    return min(xs), min(ys), max(xs), max(ys)


def _classify(geometry: dict[str, Any]) -> dict[str, Any]:
    """Blocking read of the WorldCover pixels inside the polygon."""
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.windows import from_bounds

    # Anonymous, and don't let GDAL list the whole bucket.
    os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("CPL_VSIL_CURL_USE_HEAD", "NO")

    minx, miny, maxx, maxy = _bounds(geometry)
    url = _tile_url((minx + maxx) / 2, (miny + maxy) / 2)

    with rasterio.open(f"/vsicurl/{url}") as ds:
        window = from_bounds(minx, miny, maxx, maxy, ds.transform)
        data = ds.read(1, window=window)
        transform = ds.window_transform(window)

    if data.size == 0:
        return {}
    # Restrict to the drawn polygon, not its bounding box — a farmer's plot is
    # rarely rectangular and the bbox can swallow a neighbouring road or house.
    try:
        inside = ~geometry_mask([geometry], out_shape=data.shape,
                                transform=transform, invert=False)
        pixels = data[inside] if inside.any() else data.ravel()
    except Exception:  # noqa: BLE001 — degenerate geometry: fall back to bbox
        pixels = data.ravel()

    pixels = pixels[pixels > 0]           # 0 = no data
    if pixels.size == 0:
        return {}
    values, counts = np.unique(pixels, return_counts=True)
    total = int(counts.sum())
    shares = {int(v): float(c) / total for v, c in zip(values, counts)}
    dominant = int(values[counts.argmax()])
    return {"shares": shares, "pixels": total, "dominant": dominant}


async def assess(geometry: dict[str, Any]) -> dict[str, Any]:
    """Decide whether a drawn boundary is usable farmland.

    Returns {checked, is_farmland, built_pct, water_pct, dominant, reason}.
    `checked=False` means we could not judge — callers must allow the save.
    """
    s = get_settings()
    out: dict[str, Any] = {"checked": False, "is_farmland": True, "built_pct": None,
                           "water_pct": None, "dominant": None, "reason": ""}
    if not s.landcheck_enabled:
        out["reason"] = "check disabled"
        return out

    key = {"geom": geometry, "v": "worldcover-v200"}
    stats = cache.load_json("landcover", key, s.cache_ttl_geo)
    if stats is None:
        try:
            # rasterio/GDAL is blocking; keep it off the event loop.
            stats = await asyncio.wait_for(
                asyncio.to_thread(_classify, geometry), timeout=s.landcheck_timeout)
        except Exception as exc:  # noqa: BLE001 — never block a save on our outage
            out["reason"] = f"land-cover unavailable ({type(exc).__name__})"
            return out
        if stats:
            cache.save_json("landcover", key, stats)

    if not stats or not stats.get("pixels"):
        out["reason"] = "no land-cover pixels for this area"
        return out

    shares = {int(k): v for k, v in stats["shares"].items()}
    built = shares.get(_BUILT_UP, 0.0)
    water = shares.get(_WATER, 0.0)
    dominant = _CLASS_NAMES.get(stats["dominant"], "unknown")
    out.update(checked=True, built_pct=round(built * 100, 1),
               water_pct=round(water * 100, 1), dominant=dominant,
               is_farmland=(built < s.landcheck_max_built_fraction
                            and water < s.landcheck_max_water_fraction))
    out["reason"] = (f"{out['built_pct']}% built-up, {out['water_pct']}% water, "
                     f"mostly {dominant}")
    return out


def rejection_message(a: dict[str, Any]) -> str:
    built, water = a.get("built_pct") or 0, a.get("water_pct") or 0
    if water > built:
        return (f"About {water:.0f}% of the area you selected is water. "
                "Please draw the boundary around your crop area instead.")
    return (f"About {built:.0f}% of the area you selected is buildings or other "
            "built-up land, not a crop field. Please redraw the boundary around "
            "your farm.")
