"""Irrigation scheduler — a FAO-56 root-zone soil-water balance.

Tracks the root-zone water **deficit** (Dr, mm) day by day and tells the farmer
*when* to irrigate next and *how much*:

    Dr(today) = Dr(yesterday) + ETc − effective_rain           (clamped 0..TAW)
    ETc       = Kc × ET₀                                        (crop water use)
    irrigate when Dr ≥ RAW = p × TAW  → refill to field capacity

The crop coefficient **Kc is driven by the satellite NDVI** (Kc ≈ 1.15·NDVI +
0.15, capped per crop), so the schedule follows the actual observed canopy.
ET₀ (FAO-56 Penman-Monteith) and rainfall come from Open-Meteo. Total/Readily
Available Water depend on the chosen **soil type** and the NDVI-scaled **root
depth**; the recommended volume accounts for the **irrigation method**'s
efficiency.

Past irrigation is unknown, so the current deficit is reconstructed rain-fed
from ~2 weeks back (assuming a full profile then); the farmer can override it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from ..config import get_settings
from ..schemas import IndexPoint
from . import cache
from .geo import centroid

_EFF_RAIN = 0.8
_ROOT_MIN = 0.15  # m — seedling root depth

# Plant-available water capacity by soil texture (mm of water per m of soil).
_SOIL = {
    "sand": 70, "sandy_loam": 120, "loam": 160, "clay_loam": 180, "clay": 200,
}
# Application efficiency by method (net ÷ efficiency = gross to pump).
_METHOD = {"drip": 0.90, "sprinkler": 0.75, "surface": 0.60}

# Per-crop: Kc cap, max root depth (m), allowable depletion fraction p.
_CROP = {
    "wheat":     {"kc_max": 1.15, "root": 1.2, "p": 0.55},
    "rice":      {"kc_max": 1.20, "root": 0.5, "p": 0.20},
    "cotton":    {"kc_max": 1.20, "root": 1.2, "p": 0.65},
    "maize":     {"kc_max": 1.20, "root": 1.0, "p": 0.55},
    "soybean":   {"kc_max": 1.15, "root": 0.9, "p": 0.50},
    "onion":     {"kc_max": 1.05, "root": 0.4, "p": 0.30},
    "sugarcane": {"kc_max": 1.25, "root": 1.5, "p": 0.65},
    "unknown":   {"kc_max": 1.10, "root": 1.0, "p": 0.50},
}


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _ndvi_interpolator(series: list[IndexPoint]):
    pts = [
        (datetime.strptime(p.date, "%Y-%m-%d").toordinal(), float(p.ndvi))
        for p in series if p.ndvi is not None and p.ndvi == p.ndvi
    ]

    def at(ordinal: int) -> float:
        if not pts:
            return 0.30
        if ordinal <= pts[0][0]:
            return pts[0][1]
        if ordinal >= pts[-1][0]:
            return pts[-1][1]
        for i in range(1, len(pts)):
            if ordinal <= pts[i][0]:
                (x0, y0), (x1, y1) = pts[i - 1], pts[i]
                f = (ordinal - x0) / (x1 - x0) if x1 > x0 else 0.0
                return y0 + (y1 - y0) * f
        return pts[-1][1]

    return at, (pts[-1][1] if pts else None)


async def _fetch_daily(lat: float, lon: float) -> Optional[dict[str, Any]]:
    settings = get_settings()
    ckey = {"lat": round(lat, 3), "lon": round(lon, 3)}
    hit = cache.load_json("om-daily", ckey, settings.cache_ttl_weather)
    if hit is not None:
        return hit

    params = {
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "daily": "precipitation_sum,et0_fao_evapotranspiration",
        "past_days": 14, "forecast_days": 7, "timezone": "auto",
    }
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            resp = await client.get(settings.open_meteo_url, params=params)
            resp.raise_for_status()
            d = resp.json()["daily"]
        out = {"time": d["time"], "et0": d["et0_fao_evapotranspiration"],
               "rain": d["precipitation_sum"]}
        cache.save_json("om-daily", ckey, out)
        return out
    except Exception as exc:  # noqa: BLE001
        print(f"[irrigation] weather fetch failed: {exc}")
        return None


def _zone_params(ndvi: float, cfg: dict, awc: float) -> tuple[float, float, float, float]:
    """Return (Kc, root_depth_m, TAW_mm, RAW_mm) for a given NDVI."""
    kc = _clamp(1.15 * ndvi + 0.15, 0.15, cfg["kc_max"])
    root = _ROOT_MIN + (cfg["root"] - _ROOT_MIN) * _clamp(ndvi / 0.70, 0.0, 1.0)
    taw = awc * root
    raw = cfg["p"] * taw
    return kc, root, taw, raw


async def build(field: dict[str, Any], series: list[IndexPoint], source: str,
                soil: str, method: str, deplete: Optional[float]) -> dict[str, Any]:
    crop = (field["crop"] or "unknown").lower()
    cfg = _CROP.get(crop, _CROP["unknown"])
    awc = _SOIL.get(soil, _SOIL["loam"])
    eff = _METHOD.get(method, _METHOD["surface"])
    area_ha = field["area_ha"] or 0.0

    lon, lat = centroid(field["geometry"])
    daily = await _fetch_daily(lat, lon)
    base = {"field_id": field["id"], "crop": field["crop"], "area_ha": round(area_ha, 3),
            "data_source": source}
    if not daily:
        return {**base, "available": False, "params": None, "current": None,
                "next_irrigation": None, "schedule": [], "interval_days": None,
                "summary": "Weather data unavailable — cannot build a schedule now.",
                "assumptions": ""}

    at, _ = _ndvi_interpolator(series)
    dates, et0, rain = daily["time"], daily["et0"], daily["rain"]
    ti = len(dates) - 7  # index of "today" (forecast window is today .. +6)

    # --- reconstruct current deficit rain-fed over the past window ----------
    dr = 0.0
    for i in range(ti):
        ordi = datetime.strptime(dates[i], "%Y-%m-%d").toordinal()
        kc, _root, taw, _raw = _zone_params(at(ordi), cfg, awc)
        dr = _clamp(dr + kc * (et0[i] or 0) - (rain[i] or 0) * _EFF_RAIN, 0.0, taw)

    ord_t = datetime.strptime(dates[ti], "%Y-%m-%d").toordinal()
    ndvi_t = at(ord_t)
    kc_t, root_t, taw_t, raw_t = _zone_params(ndvi_t, cfg, awc)
    if deplete is not None:
        dr = _clamp(deplete / 100.0 * taw_t, 0.0, taw_t)
    etc_t = kc_t * (et0[ti] or 0)

    status = ("irrigate_now" if dr >= raw_t else "due_soon" if dr >= 0.6 * raw_t
              else "adequate" if dr >= 0.3 * raw_t else "well_watered")

    # --- project forward, scheduling irrigations at the RAW trigger ---------
    schedule: list[dict[str, Any]] = []
    next_irr: Optional[dict[str, Any]] = None
    dr_proj = dr
    for i in range(ti, len(dates)):
        ordi = datetime.strptime(dates[i], "%Y-%m-%d").toordinal()
        kc, _root, taw, raw = _zone_params(at(ordi), cfg, awc)
        etc = kc * (et0[i] or 0)
        dr_proj = dr_proj + etc - (rain[i] or 0) * _EFF_RAIN
        dr_proj = min(max(dr_proj, 0.0), taw)
        irrigate = dr_proj >= raw
        net = round(dr_proj, 1) if irrigate else 0.0
        if irrigate and next_irr is None:
            gross = net / eff
            next_irr = {
                "date": dates[i], "days_from_now": i - ti,
                "net_mm": net, "gross_mm": round(gross, 1),
                "volume_m3": round(gross * area_ha * 10.0, 1),  # 1 mm·ha = 10 m³
            }
        schedule.append({
            "date": dates[i], "et0": round(et0[i] or 0, 2),
            "etc_mm": round(etc, 2), "rain_mm": round(rain[i] or 0, 1),
            "deficit_mm": round(dr_proj, 1), "irrigate": irrigate, "net_mm": net,
        })
        if irrigate:
            dr_proj = 0.0

    params = {
        "soil": soil, "awc_mm_m": float(awc), "method": method, "efficiency": eff,
        "depletion_fraction": cfg["p"], "root_depth_m": round(root_t, 2),
        "kc_today": round(kc_t, 2), "taw_mm": round(taw_t, 1), "raw_mm": round(raw_t, 1),
    }
    current = {
        "deficit_mm": round(dr, 1),
        "depletion_pct": round(dr / taw_t * 100, 0) if taw_t else 0,
        "raw_used_pct": round(dr / raw_t * 100, 0) if raw_t else 0,
        "status": status, "ndvi_today": round(ndvi_t, 3) if ndvi_t else None,
        "etc_today_mm": round(etc_t, 2),
        "daily_demand_m3": round(etc_t * area_ha * 10.0, 1),
    }
    interval = round(raw_t / etc_t, 1) if etc_t > 0 else None

    return {
        **base, "available": True, "params": params, "current": current,
        "next_irrigation": next_irr, "schedule": schedule, "interval_days": interval,
        "summary": _summary(crop, current, next_irr, interval),
        "assumptions": _assumptions(crop, soil, method, deplete),
    }


def _summary(crop, current, next_irr, interval) -> str:
    if current["status"] == "irrigate_now":
        lead = (f"Irrigate now — soil-water deficit is {current['deficit_mm']:.0f} mm "
                f"({current['raw_used_pct']:.0f}% of readily-available water used)")
    else:
        lead = (f"Soil-water deficit ≈ {current['deficit_mm']:.0f} mm "
                f"({current['raw_used_pct']:.0f}% of readily-available water)")
    parts = [lead]
    if next_irr:
        when = "today" if next_irr["days_from_now"] == 0 else f"in {next_irr['days_from_now']} day(s)"
        parts.append(f"next irrigation {when} ({next_irr['date']}): apply "
                     f"~{next_irr['gross_mm']:.0f} mm ({next_irr['volume_m3']:.0f} m³)")
    else:
        parts.append("no irrigation needed in the next 7 days (rain/soil moisture cover demand)")
    parts.append(f"crop is using ~{current['etc_today_mm']:.1f} mm/day")
    if interval:
        parts.append(f"typical interval ~{interval:.0f} days")
    return ". ".join(p[0].upper() + p[1:] for p in parts) + "."


def _assumptions(crop, soil, method, deplete) -> str:
    base = (f"Soil: {soil.replace('_', ' ')}; method: {method}; Kc from crop "
            "greenness. ")
    base += ("Current deficit was set from your input. " if deplete is not None
             else "Current deficit is reconstructed rain-fed assuming a full profile "
                  "~2 weeks ago — set it manually if you know your soil moisture. ")
    if crop == "rice":
        base += ("Note: paddy rice is normally kept ponded (a few cm of standing "
                 "water), not scheduled on a deficit basis — treat this as indicative.")
    return base
