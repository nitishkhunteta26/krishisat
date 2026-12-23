"""Weather & agro-met forecast via Open-Meteo (free, no API key).

Fetches a 7-day forecast + recent history for a field's location and derives
farmer-actionable agro-meteorology:

* **Irrigation guidance** — a soil-water balance from crop ET (Kc × ET₀) minus
  effective rainfall, netted against the coming days' forecast rain.
* **Spray window** — the next stretch of hours that are rain-free, low-wind and
  not too hot, so agro-chemicals stay on the leaf and don't drift.
* **Disease risk** — a warm-and-humid (leaf-wetness) proxy for fungal pressure.
* **Growing Degree Days** — heat accumulation driving crop development.
* **Alerts** — heavy rain / heat / frost / high wind / dry spell warnings.

Open-Meteo already returns FAO-56 Penman-Monteith ET₀, so the water balance
rests on a solid reference-evapotranspiration figure.
"""

from __future__ import annotations

from typing import Any, Optional

import httpx

from ..config import get_settings
from . import cache
from .geo import centroid

_EFF_RAIN = 0.8  # fraction of rainfall that is effective (rest runs off / drains)

# Mid-season crop coefficient (Kc) and GDD base temperature (°C) per crop.
_KC = {
    "wheat": 1.15, "rice": 1.20, "cotton": 1.15, "maize": 1.20,
    "soybean": 1.15, "onion": 1.05, "sugarcane": 1.25, "unknown": 1.00,
}
_GDD_BASE = {
    "wheat": 5, "rice": 10, "cotton": 15, "maize": 10,
    "soybean": 10, "onion": 5, "sugarcane": 12, "unknown": 10,
}

# WMO weather codes → (emoji, description).
_WMO = {
    0: ("☀️", "Clear sky"), 1: ("🌤️", "Mainly clear"), 2: ("⛅", "Partly cloudy"),
    3: ("☁️", "Overcast"), 45: ("🌫️", "Fog"), 48: ("🌫️", "Rime fog"),
    51: ("🌦️", "Light drizzle"), 53: ("🌦️", "Drizzle"), 55: ("🌦️", "Heavy drizzle"),
    61: ("🌧️", "Light rain"), 63: ("🌧️", "Rain"), 65: ("🌧️", "Heavy rain"),
    66: ("🌧️", "Freezing rain"), 67: ("🌧️", "Freezing rain"),
    71: ("🌨️", "Light snow"), 73: ("🌨️", "Snow"), 75: ("🌨️", "Heavy snow"),
    80: ("🌦️", "Rain showers"), 81: ("🌦️", "Rain showers"), 82: ("⛈️", "Violent showers"),
    95: ("⛈️", "Thunderstorm"), 96: ("⛈️", "Thunderstorm w/ hail"),
    99: ("⛈️", "Severe thunderstorm"),
}


def _wmo(code: Optional[int]) -> tuple[str, str]:
    return _WMO.get(int(code) if code is not None else -1, ("🌡️", "—"))


async def get_weather(field: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    lon, lat = centroid(field["geometry"])
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "daily": ",".join([
            "temperature_2m_max", "temperature_2m_min", "precipitation_sum",
            "precipitation_probability_max", "et0_fao_evapotranspiration",
            "wind_speed_10m_max", "weather_code",
        ]),
        "hourly": ",".join([
            "precipitation", "wind_speed_10m", "relative_humidity_2m", "temperature_2m",
        ]),
        "current": ",".join([
            "temperature_2m", "relative_humidity_2m", "wind_speed_10m",
            "weather_code", "precipitation",
        ]),
        "past_days": 7,
        "forecast_days": 7,
        "timezone": "auto",
    }
    # Forecasts refresh hourly — cache so repeated field views are instant.
    ckey = {"lat": round(lat, 3), "lon": round(lon, 3)}
    data = cache.load_json("om-weather", ckey, settings.cache_ttl_weather)
    try:
        if data is None:
            async with httpx.AsyncClient(timeout=25) as client:
                resp = await client.get(settings.open_meteo_url, params=params)
                resp.raise_for_status()
                data = resp.json()
            cache.save_json("om-weather", ckey, data)
    except Exception as exc:  # noqa: BLE001
        print(f"[weather] fetch failed: {exc}")
        return {
            "field_id": field["id"], "available": False, "lat": lat, "lon": lon,
            "timezone": "", "current": None, "forecast": [], "water_balance": None,
            "spray_window": None, "disease_risk": None, "gdd": None, "alerts": [],
            "summary": "Weather data is unavailable right now — check the "
                       "internet connection and try again.",
        }

    return _build(field, lat, lon, data)


# --- parsing / agro-met -----------------------------------------------------

def _build(field: dict[str, Any], lat: float, lon: float, data: dict) -> dict[str, Any]:
    crop = (field["crop"] or "unknown").lower()
    kc = _KC.get(crop, 1.0)
    base_t = _GDD_BASE.get(crop, 10)

    cur = data.get("current", {})
    icon, desc = _wmo(cur.get("weather_code"))
    current = {
        "time": cur.get("time", ""),
        "temp_c": cur.get("temperature_2m", 0.0),
        "humidity": int(cur.get("relative_humidity_2m", 0)),
        "wind_kph": cur.get("wind_speed_10m", 0.0),
        "precip_mm": cur.get("precipitation", 0.0),
        "icon": icon, "description": desc,
    }

    daily = data["daily"]
    dates = daily["time"]
    today = (cur.get("time", "") or dates[7])[:10]
    ti = dates.index(today) if today in dates else 7

    forecast = []
    for i in range(ti, min(ti + 7, len(dates))):
        di, dd = _wmo(daily["weather_code"][i])
        forecast.append({
            "date": dates[i],
            "tmax": daily["temperature_2m_max"][i],
            "tmin": daily["temperature_2m_min"][i],
            "rain_mm": round(daily["precipitation_sum"][i] or 0.0, 1),
            "rain_prob": daily["precipitation_probability_max"][i],
            "et0": daily["et0_fao_evapotranspiration"][i],
            "wind_max": daily["wind_speed_10m_max"][i],
            "icon": di, "description": dd,
        })

    water = _water_balance(daily, ti, kc)
    gdd = _gdd(daily, ti, base_t)
    spray = _spray_window(data.get("hourly", {}), current["time"])
    disease = _disease_risk(data.get("hourly", {}), current["time"])
    alerts = _alerts(forecast, water)
    summary = _summary(current, forecast, water, spray)

    return {
        "field_id": field["id"], "available": True, "lat": lat, "lon": lon,
        "timezone": data.get("timezone", ""), "current": current,
        "forecast": forecast, "water_balance": water, "spray_window": spray,
        "disease_risk": disease, "gdd": gdd, "alerts": alerts, "summary": summary,
    }


def _water_balance(daily: dict, ti: int, kc: float) -> dict:
    et0 = daily["et0_fao_evapotranspiration"]
    rain = daily["precipitation_sum"]
    past = range(max(0, ti - 7), ti)
    etc = sum((et0[i] or 0.0) * kc for i in past)
    rain_past = sum((rain[i] or 0.0) for i in past) * _EFF_RAIN
    rain_fc = sum((rain[i] or 0.0) for i in range(ti, min(ti + 3, len(rain)))) * _EFF_RAIN
    net = etc - rain_past - rain_fc

    if rain_fc >= max(etc - rain_past, 0) * 0.8 and rain_fc > 8:
        status, rec = "surplus", (
            f"~{rain_fc:.0f} mm of rain is expected in the next 3 days — "
            "hold irrigation and let the rain do the work.")
    elif net > 15:
        status, rec = "deficit", (
            f"Soil-water deficit ≈ {net:.0f} mm. Irrigate about {net:.0f} mm "
            "(unless rain arrives) to avoid water stress.")
    elif net > 5:
        status, rec = "adequate", (
            f"Mild deficit (~{net:.0f} mm). Monitor; irrigate lightly if the "
            "next few days stay dry and hot.")
    else:
        status, rec = "adequate", "Soil moisture looks adequate — no irrigation needed now."

    return {
        "crop_kc": kc, "etc_mm": round(etc, 1), "rain_mm": round(rain_past, 1),
        "rain_forecast_mm": round(rain_fc, 1), "net_need_mm": round(max(net, 0), 1),
        "status": status, "recommendation": rec,
    }


def _gdd(daily: dict, ti: int, base_t: float) -> dict:
    tmax = daily["temperature_2m_max"]
    tmin = daily["temperature_2m_min"]
    total = 0.0
    for i in range(max(0, ti - 7), ti):
        mean = ((tmax[i] or 0.0) + (tmin[i] or 0.0)) / 2.0
        total += max(0.0, mean - base_t)
    return {
        "base_temp": float(base_t),
        "accumulated_7d": round(total, 1),
        "detail": f"{total:.0f} growing degree-days accumulated over the last 7 "
                  f"days (base {base_t:.0f} °C) — the heat driving crop development.",
    }


def _future_hours(hourly: dict, now_iso: str, span: int) -> list[int]:
    times = hourly.get("time", [])
    idx = [i for i, t in enumerate(times) if t >= now_iso]
    return idx[:span]


def _spray_window(hourly: dict, now_iso: str) -> dict:
    if not hourly:
        return {"found": False, "start": None, "end": None,
                "detail": "Hourly data unavailable."}
    rain = hourly["precipitation"]; wind = hourly["wind_speed_10m"]
    temp = hourly["temperature_2m"]; times = hourly["time"]

    def good(i: int) -> bool:
        return (rain[i] or 0) < 0.1 and (wind[i] or 0) < 15 and 10 <= (temp[i] or 0) <= 34

    run_start = None
    for i in _future_hours(hourly, now_iso, 48):
        if good(i):
            if run_start is None:
                run_start = i
            elif times[i] and i - run_start + 1 >= 2:
                # A ≥2-hour clear block found — good enough to report.
                return {
                    "found": True, "start": times[run_start], "end": times[i],
                    "detail": f"Rain-free, low-wind window from {times[run_start][11:16]} "
                              f"on {times[run_start][:10]} — good for spraying.",
                }
        else:
            run_start = None
    return {"found": False, "start": None, "end": None,
            "detail": "No good spraying window in the next 48 h (rain or high wind). "
                      "Wait for calmer, dry conditions."}


def _disease_risk(hourly: dict, now_iso: str) -> dict:
    if not hourly:
        return {"level": "low", "detail": "Hourly data unavailable."}
    hum = hourly["relative_humidity_2m"]; temp = hourly["temperature_2m"]
    rain = hourly["precipitation"]
    wet = 0
    for i in _future_hours(hourly, now_iso, 72):
        leaf_wet = (hum[i] or 0) >= 85 or (rain[i] or 0) > 0.2
        if leaf_wet and 12 <= (temp[i] or 0) <= 32:
            wet += 1
    if wet >= 30:
        level, msg = "high", "Prolonged warm, humid, leaf-wet conditions ahead — high "
        msg += "fungal/bacterial disease pressure. Scout closely; consider a protectant."
    elif wet >= 15:
        level, msg = "moderate", "Some warm-humid spells ahead — moderate disease risk. "
        msg += "Keep scouting leaf undersides and ensure good drainage/airflow."
    else:
        level, msg = "low", "Dry/less-humid conditions keep disease pressure low for now."
    return {"level": level, "detail": msg}


def _alerts(forecast: list[dict], water: dict) -> list[dict]:
    alerts: list[dict] = []
    rain3 = sum(d["rain_mm"] for d in forecast[:3])
    rain7 = sum(d["rain_mm"] for d in forecast)
    if any(d["rain_mm"] > 40 for d in forecast) or rain3 > 75:
        alerts.append({"type": "heavy_rain", "severity": "warning",
                       "title": "Heavy rain expected",
                       "detail": f"Up to {max(d['rain_mm'] for d in forecast):.0f} mm/day "
                                 "forecast. Ensure field drainage; delay fertiliser/spray "
                                 "and any irrigation."})
    if any(d["tmax"] >= 40 for d in forecast):
        alerts.append({"type": "heat", "severity": "warning",
                       "title": "Heat stress likely",
                       "detail": "Daytime highs ≥ 40 °C ahead. Irrigate to cool the crop; "
                                 "avoid midday spraying."})
    if any(d["tmin"] <= 2 for d in forecast):
        alerts.append({"type": "frost", "severity": "warning",
                       "title": "Frost risk",
                       "detail": "Night temperatures near/below freezing. Light evening "
                                 "irrigation and smoke can reduce frost damage."})
    if any((d["wind_max"] or 0) >= 40 for d in forecast):
        alerts.append({"type": "wind", "severity": "watch",
                       "title": "Strong winds",
                       "detail": "Gusty winds ahead — risk of lodging; do not spray."})
    if rain7 < 5 and water["status"] == "deficit":
        alerts.append({"type": "dry_spell", "severity": "watch",
                       "title": "Dry spell",
                       "detail": "Little rain expected this week with a soil-water deficit "
                                 "— plan irrigation to avoid stress."})
    return alerts


def _summary(current: dict, forecast: list[dict], water: dict, spray: dict) -> str:
    parts = [f"{current['temp_c']:.0f} °C, {current['description'].lower()}"]
    rain3 = sum(d["rain_mm"] for d in forecast[:3])
    if rain3 >= 1:
        parts.append(f"{rain3:.0f} mm rain expected in 3 days")
    parts.append(water["recommendation"].rstrip("."))
    if spray["found"] and spray["start"]:
        parts.append(f"spray window {spray['start'][:10]} {spray['start'][11:16]}")
    return ". ".join(p[0].upper() + p[1:] for p in parts) + "."
