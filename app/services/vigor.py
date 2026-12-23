"""Within-field vigour, moisture-stress, growth-trend and stress-zone analysis.

Takes a per-pixel NDVI/NDMI raster over the field bbox (from `SentinelService.
zonal_raster`) plus the NDVI time series, and produces:

* **Crop vigour** — a 0–100 score from mean NDVI, plus canopy uniformity.
* **Moisture stress** — from NDMI (SWIR-based canopy water index).
* **Growth trend** — direction and NDVI rate-of-change per week.
* **Stress zones** — the field split into a grid; each cell classified
  none → mild → moderate → severe, with the likely cause (low vigour /
  moisture) and a GeoJSON polygon so the frontend can map it. Stressed-area
  fraction and the broad location of hotspots (e.g. "north-eastern part") are
  summarised for the farmer.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .analytics import compute_trend

_GRID = 8            # display grid resolution (GRID x GRID zones)
_MIN_ZONE_PIX = 4    # ignore zones with fewer valid pixels than this


# --- pixel geo helpers ------------------------------------------------------

def _pixel_lonlat(box, h, w):
    min_lon, min_lat, max_lon, max_lat = box
    cols = (np.arange(w) + 0.5) / w
    rows = (np.arange(h) + 0.5) / h
    lon = min_lon + cols[None, :] * (max_lon - min_lon)      # (1, w)
    lat = max_lat - rows[:, None] * (max_lat - min_lat)      # (h, 1) — row 0 = north
    return np.broadcast_to(lon, (h, w)), np.broadcast_to(lat, (h, w))


def _polygon_mask(ring, x, y):
    """Vectorised even-odd ray-casting point-in-polygon over 2-D coord arrays."""
    inside = np.zeros(x.shape, dtype=bool)
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        cond = ((yi > y) != (yj > y)) & (
            x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi
        )
        inside ^= cond
        j = i
    return inside


def _zone_polygon(box, gr, gc, grid):
    min_lon, min_lat, max_lon, max_lat = box
    dlon = (max_lon - min_lon) / grid
    dlat = (max_lat - min_lat) / grid
    lon0 = min_lon + gc * dlon
    lat_top = max_lat - gr * dlat           # row 0 = north
    lat_bot = lat_top - dlat
    return {
        "type": "Polygon",
        "coordinates": [[
            [lon0, lat_bot], [lon0 + dlon, lat_bot],
            [lon0 + dlon, lat_top], [lon0, lat_top], [lon0, lat_bot],
        ]],
    }


# --- classification ---------------------------------------------------------

def _clamp(v, lo=0.0, hi=100.0):
    return float(max(lo, min(hi, v)))


def _vigor_rating(score):
    if score >= 75: return "vigorous"
    if score >= 55: return "good"
    if score >= 35: return "moderate"
    if score >= 20: return "poor"
    return "very poor / bare"


def _moisture_status(ndmi):
    if ndmi is None: return "unknown"
    if ndmi >= 0.30: return "well watered"
    if ndmi >= 0.15: return "adequate"
    if ndmi >= 0.00: return "mild moisture stress"
    return "moisture stress"


def _stress_level(deficit, zone_ndvi):
    if zone_ndvi < 0.20 or deficit >= 0.32:
        return "severe"
    if deficit >= 0.18:
        return "moderate"
    if deficit >= 0.08:
        return "mild"
    return "none"


def _hotspot_names(stressed):
    """Describe where the moderate/severe zones sit (rows: N→S, cols: W→E)."""
    if not stressed:
        return []
    rows = np.array([z["gr"] for z in stressed], dtype=float)
    cols = np.array([z["gc"] for z in stressed], dtype=float)
    nr = rows.mean() / (_GRID - 1)
    nc = cols.mean() / (_GRID - 1)
    spread = rows.std() + cols.std()
    if spread > _GRID * 0.30:
        return ["scattered across the field"]
    ns = "northern" if nr < 0.4 else "southern" if nr > 0.6 else ""
    ew = "eastern" if nc > 0.6 else "western" if nc < 0.4 else ""
    where = " ".join(p for p in (ns, ew) if p) or "central"
    return [f"{where} part of the field"]


# --- growth -----------------------------------------------------------------

def _growth(series):
    valid = [p for p in series if p.ndvi is not None and p.ndvi == p.ndvi]
    trend = compute_trend(series)
    rate = None
    direction = "unknown"
    if len(valid) >= 3:
        recent = valid[-6:]
        from datetime import datetime
        t0 = datetime.strptime(recent[0].date, "%Y-%m-%d")
        xs = np.array([(datetime.strptime(p.date, "%Y-%m-%d") - t0).days for p in recent], float)
        ys = np.array([p.ndvi for p in recent], float)
        if xs.max() > xs.min():
            slope = np.polyfit(xs, ys, 1)[0]        # NDVI per day
            rate = round(float(slope) * 7.0, 3)     # per week
            direction = ("increasing" if rate > 0.01
                         else "decreasing" if rate < -0.01 else "flat")
    return {"trend": trend, "rate_per_week": rate, "direction": direction}


# --- main -------------------------------------------------------------------

def analyze(field: dict[str, Any], raster: dict[str, Any], series, source: str) -> dict[str, Any]:
    ndvi = raster["ndvi"]; ndmi = raster["ndmi"]; mask = raster["mask"]
    box = raster["bbox"]; h, w = ndvi.shape
    grid = min(_GRID, w, h)

    x, y = _pixel_lonlat(box, h, w)
    ring = field["geometry"]["coordinates"][0][:-1]
    valid = mask & _polygon_mask(ring, x, y) & ~np.isnan(ndvi)

    growth = _growth(series)
    empty_zone_summary = "No cloud-free pixels available for this field yet."
    if int(valid.sum()) < _MIN_ZONE_PIX:
        return _pack(field, source, grid, box,
                     {"score": 0.0, "mean_ndvi": None, "uniformity": 0.0, "rating": "unknown"},
                     {"mean_ndmi": None, "status": "unknown", "stress_fraction": 0.0, "rating": "unknown"},
                     growth, [], 0.0, [], empty_zone_summary)

    v = ndvi[valid]; m = ndmi[valid]
    mean_ndvi = float(v.mean()); std_ndvi = float(v.std())
    ref = float(max(np.percentile(v, 75), mean_ndvi))       # healthy baseline
    mean_ndmi = float(m.mean())

    vigor = {
        "score": round(_clamp((mean_ndvi - 0.15) / 0.70 * 100), 1),
        "mean_ndvi": round(mean_ndvi, 3),
        "uniformity": round(_clamp(100 - std_ndvi * 250), 1),
        "rating": _vigor_rating(_clamp((mean_ndvi - 0.15) / 0.70 * 100)),
    }
    moist_frac = float((m < 0.10).mean())
    moisture = {
        "mean_ndmi": round(mean_ndmi, 3),
        "status": _moisture_status(mean_ndmi),
        "stress_fraction": round(moist_frac * 100, 1),
        "rating": "stress" if mean_ndmi < 0.0 else "watch" if mean_ndmi < 0.15 else "good",
    }

    # Pixel-level stressed-area fraction (vigour deficit vs healthy baseline).
    deficit_px = (ref - v) / ref
    stressed_fraction = round(float((deficit_px >= 0.18).mean()) * 100, 1)

    # Per-zone aggregation.
    zi = (np.arange(h) * grid // h)
    zj = (np.arange(w) * grid // w)
    zone_row = zi[:, None]; zone_col = zj[None, :]
    zones = []
    stressed_cells = []
    for gr in range(grid):
        for gc in range(grid):
            sel = valid & (zone_row == gr) & (zone_col == gc)
            count = int(sel.sum())
            if count < _MIN_ZONE_PIX:
                level, z_ndvi, z_ndmi, cause = "no_data", None, None, ""
            else:
                z_ndvi = float(ndvi[sel].mean())
                z_ndmi = float(ndmi[sel].mean())
                deficit = (ref - z_ndvi) / ref
                level = _stress_level(deficit, z_ndvi)
                low_moist = z_ndmi < 0.05
                if level != "none" and low_moist:
                    cause = "low vigour & moisture"
                elif level != "none":
                    cause = "low vigour"
                elif low_moist:
                    cause = "moisture stress"
                    level = "mild"
                else:
                    cause = ""
                if level in ("moderate", "severe"):
                    stressed_cells.append({"gr": gr, "gc": gc})
            zones.append({
                "row": gr, "col": gc,
                "geometry": _zone_polygon(box, gr, gc, grid),
                "ndvi": round(z_ndvi, 3) if z_ndvi is not None else None,
                "ndmi": round(z_ndmi, 3) if z_ndmi is not None else None,
                "stress_level": level, "cause": cause,
            })

    hotspots = _hotspot_names(stressed_cells)
    summary = _summary(vigor, moisture, stressed_fraction, hotspots, growth)
    return _pack(field, source, grid, box, vigor, moisture, growth,
                 zones, stressed_fraction, hotspots, summary)


def _summary(vigor, moisture, stressed_fraction, hotspots, growth):
    parts = [f"Crop vigour is {vigor['rating']} (score {vigor['score']}/100)"]
    if vigor["uniformity"] < 70:
        parts.append("the canopy is patchy")
    parts.append(f"moisture is {moisture['status']}")
    if stressed_fraction >= 5:
        if hotspots and hotspots[0].startswith("scattered"):
            loc = ", scattered across the field"
        elif hotspots:
            loc = f", mainly in the {hotspots[0]}"
        else:
            loc = ""
        parts.append(f"about {stressed_fraction:.0f}% of the field shows stress{loc}")
    else:
        parts.append("stress is minimal")
    if growth["direction"] in ("increasing", "decreasing"):
        parts.append(f"greenness is {growth['direction']}")
    return ". ".join(p[0].upper() + p[1:] for p in parts) + "."


def _pack(field, source, grid, box, vigor, moisture, growth,
          zones, stressed_fraction, hotspots, summary):
    return {
        "field_id": field["id"], "data_source": source,
        "grid_size": grid, "bbox": list(box),
        "vigor": vigor, "moisture": moisture, "growth": growth,
        "zones": zones, "stressed_fraction": stressed_fraction,
        "hotspots": hotspots, "summary": summary,
    }
