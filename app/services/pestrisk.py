"""Pest & disease early-warning models.

Predictive, not reactive: for each threat relevant to the field's crop it scores
how favourable the coming days are, then escalates on other evidence:

* **Weather model** — hourly temperature + leaf-wetness (RH ≥ 90 % or rain) or
  humidity/dryness, over the forecast. Fungal diseases also count **infection
  periods** (≥ ~8 h of continuous leaf wetness in the optimal temperature band).
* **Growth-stage susceptibility** — each threat has a susceptible window (days
  after emergence); risk is down-weighted outside it.
* **NDVI anomaly** — a declining/stressed canopy amplifies risk (an early symptom).
* **Scouting confirmation** — a matching pest/disease logged on the ground in the
  last two weeks escalates the threat to at least *high* (closes the loop).

Output per threat: a risk level, the driving factors, the forecast favourable
days, and a preventive action. This is decision-support built on agro-met
heuristics, not a validated forecast — pair with scouting.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from ..config import get_settings
from ..schemas import IndexPoint
from . import cache
from .advisory import emergence_for
from . import treatments
from .analytics import compute_trend
from .geo import centroid

_MIN_WET_HOURS = 8      # continuous leaf-wet hours = one fungal infection period
_FUTURE_HOURS = 120     # look 5 days ahead

# Per-crop threat catalogue. temp = optimal (min,max) °C; stage = susceptible
# (DAE min,max); one of wet / humid / dry drives the favourability rule.
_THREATS: dict[str, list[dict[str, Any]]] = {
    "wheat": [
        {"key": "rust", "name": "Yellow / brown rust", "type": "disease", "icon": "🍂",
         "temp": (8, 22), "wet": True, "stage": (40, 115),
         "action": "Scout for orange-brown pustules on leaves. If found in cool, dewy "
                   "weather, apply a triazole fungicide; use resistant varieties next season."},
        {"key": "aphid", "name": "Aphids", "type": "pest", "icon": "🐛",
         "temp": (12, 26), "humid": 55, "stage": (25, 110),
         "action": "Check leaf undersides and ears for colonies. Conserve ladybird "
                   "beetles; spray only if the economic threshold is crossed."},
    ],
    "rice": [
        {"key": "blast", "name": "Rice blast", "type": "disease", "icon": "🌾",
         "temp": (18, 28), "wet": True, "stage": (20, 100),
         "action": "Look for spindle-shaped lesions with grey centres. Avoid excess "
                   "nitrogen; apply tricyclazole if lesions appear under wet conditions."},
        {"key": "bph", "name": "Brown planthopper", "type": "pest", "icon": "🦗",
         "temp": (25, 33), "humid": 70, "stage": (40, 110),
         "action": "Part the canopy at the base to spot hoppers / hopperburn. Drain the "
                   "field periodically; avoid sprays that flare BPH."},
    ],
    "cotton": [
        {"key": "pbw", "name": "Pink bollworm", "type": "pest", "icon": "🐛",
         "temp": (20, 35), "stage": (60, 160),
         "action": "Set pheromone traps; check rosette flowers and green bolls. Follow "
                   "refuge planting and timely, clean picking."},
        {"key": "whitefly", "name": "Whitefly", "type": "pest", "icon": "🦟",
         "temp": (28, 42), "dry": True, "stage": (35, 150),
         "action": "Use yellow sticky traps. Favoured by hot, dry spells; avoid "
                   "pyrethroid overuse which triggers whitefly resurgence."},
    ],
    "maize": [
        {"key": "faw", "name": "Fall armyworm", "type": "pest", "icon": "🐛",
         "temp": (20, 32), "stage": (8, 70),
         "action": "Scout whorls for window-pane feeding and egg masses. Treat early "
                   "(whorl stage); hand-pick / crush egg masses where feasible."},
        {"key": "mlb", "name": "Maydis leaf blight", "type": "disease", "icon": "🍂",
         "temp": (20, 32), "wet": True, "stage": (30, 95),
         "action": "Look for tan, cigar-shaped lesions. Under prolonged wetness apply a "
                   "protectant fungicide; ensure crop-residue management."},
    ],
    "soybean": [
        {"key": "rust", "name": "Soybean rust", "type": "disease", "icon": "🍂",
         "temp": (15, 28), "wet": True, "stage": (30, 95),
         "action": "Inspect lower leaves for tan pustules. Scout weekly in humid spells; "
                   "apply fungicide at first sign near flowering."},
        {"key": "girdle", "name": "Girdle beetle / semilooper", "type": "pest", "icon": "🐛",
         "temp": (24, 32), "humid": 65, "stage": (20, 80),
         "action": "Watch for girdling cuts on stems and defoliation. Remove affected "
                   "shoots; spray if defoliation exceeds threshold."},
    ],
    "onion": [
        {"key": "thrips", "name": "Onion thrips", "type": "pest", "icon": "🦟",
         "temp": (25, 38), "dry": True, "stage": (25, 110),
         "action": "Check leaf axils for silvery streaks / tiny thrips. Favoured by hot, "
                   "dry weather; use blue sticky traps and rotate insecticides."},
        {"key": "purple_blotch", "name": "Purple blotch", "type": "disease", "icon": "🍂",
         "temp": (20, 30), "wet": True, "stage": (30, 110),
         "action": "Look for purplish lesions with concentric rings. Apply mancozeb under "
                   "humid conditions; ensure good drainage."},
    ],
    "sugarcane": [
        {"key": "borer", "name": "Early-shoot / top borer", "type": "pest", "icon": "🐛",
         "temp": (25, 36), "stage": (30, 210),
         "action": "Watch for dead-hearts. Detrash, release Trichogramma, and remove "
                   "affected shoots."},
        {"key": "red_rot", "name": "Red rot", "type": "disease", "icon": "🍂",
         "temp": (25, 32), "wet": True, "stage": (60, 300),
         "action": "Split canes to check for reddened pith with white patches. Rogue out "
                   "infected clumps; plant resistant setts."},
    ],
    "unknown": [
        {"key": "fungal", "name": "Fungal disease", "type": "disease", "icon": "🍂",
         "temp": (15, 30), "wet": True, "stage": (0, 400),
         "action": "Prolonged leaf wetness favours fungal disease. Scout for lesions and "
                   "ensure canopy airflow / drainage."},
        {"key": "chewing", "name": "Chewing / sucking pests", "type": "pest", "icon": "🐛",
         "temp": (20, 34), "humid": 55, "stage": (0, 400),
         "action": "Scout regularly for feeding damage and colonies; act early at "
                   "economic threshold."},
    ],
}

_LEVELS = [(70, "severe"), (45, "high"), (20, "moderate"), (0, "low")]


def _level(score: float) -> str:
    for thresh, label in _LEVELS:
        if score >= thresh:
            return label
    return "low"


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


async def _fetch_hourly(lat: float, lon: float) -> Optional[dict[str, Any]]:
    settings = get_settings()
    ckey = {"lat": round(lat, 3), "lon": round(lon, 3)}
    hit = cache.load_json("om-hourly", ckey, settings.cache_ttl_weather)
    if hit is not None:
        return hit

    params = {
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "hourly": "temperature_2m,relative_humidity_2m,precipitation",
        "current": "temperature_2m", "forecast_days": 7, "timezone": "auto",
    }
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            resp = await client.get(settings.open_meteo_url, params=params)
            resp.raise_for_status()
            d = resp.json()
        out = {"now": d["current"]["time"], "time": d["hourly"]["time"],
               "temp": d["hourly"]["temperature_2m"],
               "rh": d["hourly"]["relative_humidity_2m"],
               "rain": d["hourly"]["precipitation"]}
        cache.save_json("om-hourly", ckey, out)
        return out
    except Exception as exc:  # noqa: BLE001
        print(f"[pestrisk] weather fetch failed: {exc}")
        return None


def _stage_weight(dae: Optional[int], window: tuple[int, int]) -> float:
    if dae is None:
        return 0.6
    return 1.0 if window[0] <= dae <= window[1] else 0.35


def _score_threat(threat: dict[str, Any], hourly: dict[str, Any], future: list[int]
                  ) -> tuple[float, int, dict[str, int]]:
    lo, hi = threat["temp"]
    fav_hours = 0
    infection_periods = 0
    run = 0
    per_day: dict[str, int] = {}
    for i in future:
        t = hourly["temp"][i]
        rh = hourly["rh"][i]
        rain = hourly["rain"][i] or 0
        in_temp = t is not None and lo <= t <= hi
        if threat.get("wet"):
            fav = in_temp and (rh is not None and rh >= 90 or rain > 0.1)
        elif threat.get("humid"):
            fav = in_temp and rh is not None and rh >= threat["humid"]
        elif threat.get("dry"):
            fav = in_temp and rh is not None and rh < 50
        else:  # temperature-driven (degree-day style) pests
            fav = in_temp
        if fav:
            fav_hours += 1
            run += 1
            if threat.get("wet") and run == _MIN_WET_HOURS:
                infection_periods += 1
            day = hourly["time"][i][:10]
            per_day[day] = per_day.get(day, 0) + 1
        else:
            run = 0

    frac = fav_hours / len(future) if future else 0.0
    base = frac * 100
    if threat.get("wet"):
        base = min(100.0, base + infection_periods * 15)
    return base, infection_periods, per_day


def _drivers(threat, base, infections, dae, in_window, ndvi_status, scouted_days) -> list[str]:
    drivers: list[str] = []
    if base >= 45:
        cond = ("prolonged leaf-wetness" if threat.get("wet")
                else "warm humid" if threat.get("humid")
                else "hot dry" if threat.get("dry") else "warm")
        drivers.append(f"{cond} conditions ahead strongly favour this threat")
    elif base >= 20:
        drivers.append("some favourable weather in the forecast")
    else:
        drivers.append("weather is largely unfavourable right now")
    if threat.get("wet") and infections:
        drivers.append(f"{infections} leaf-wetness infection period(s) forecast")
    if in_window:
        drivers.append("crop is in the susceptible growth stage")
    elif dae is not None:
        drivers.append("crop not currently in the most susceptible stage")
    if ndvi_status != "normal":
        drivers.append(f"canopy stress detected ({ndvi_status})")
    if scouted_days is not None:
        drivers.append(f"confirmed on the ground {scouted_days} day(s) ago")
    return drivers


async def build(field: dict[str, Any], series: list[IndexPoint], source: str,
                scouting: list[dict[str, Any]]) -> dict[str, Any]:
    crop = (field["crop"] or "unknown").lower()
    threats_cfg = _THREATS.get(crop, _THREATS["unknown"])
    lon, lat = centroid(field["geometry"])
    base = {"field_id": field["id"], "crop": field["crop"], "data_source": source}

    hourly = await _fetch_hourly(lat, lon)
    if not hourly:
        return {**base, "available": False, "dae": None, "ndvi_status": "unknown",
                "overall_level": "low", "threats": [],
                "summary": "Weather data unavailable — cannot assess pest/disease risk now.",
                "assumptions": ""}

    future = [i for i, t in enumerate(hourly["time"]) if t >= hourly["now"]][:_FUTURE_HOURS]

    # Growth stage (DAE) and NDVI-anomaly amplifier. Prefers the farmer's
    # recorded sowing date over the NDVI-inferred green-up.
    emergence, _src = emergence_for(field, series)
    today = datetime.now(timezone.utc).replace(tzinfo=None)
    dae = (today - emergence).days if emergence else None
    trend = compute_trend(series)
    valid = [p for p in series if p.ndvi is not None and p.ndvi == p.ndvi]
    latest = valid[-1].ndvi if valid else None
    if trend == "declining":
        ndvi_status, ndvi_factor = "greenness declining", 1.25
    elif latest is not None and latest < 0.30 and (dae or 0) > 25:
        ndvi_status, ndvi_factor = "low canopy vigour", 1.15
    else:
        ndvi_status, ndvi_factor = "normal", 1.0

    # Recent on-the-ground confirmations, by threat type.
    def _recent_scout(threat_type: str) -> Optional[int]:
        best = None
        for o in scouting:
            if o.get("category") != threat_type:
                continue
            try:
                d = (today - datetime.strptime(o["created_at"][:10], "%Y-%m-%d")).days
            except (ValueError, KeyError):
                continue
            if d <= 14 and (best is None or d < best):
                best = d
        return best

    threats_out = []
    for cfg in threats_cfg:
        base_score, infections, per_day = _score_threat(cfg, hourly, future)
        in_window = dae is not None and cfg["stage"][0] <= dae <= cfg["stage"][1]
        stage_w = _stage_weight(dae, cfg["stage"])
        score = base_score * stage_w * ndvi_factor
        scouted = _recent_scout(cfg["type"])
        if scouted is not None:
            score = max(score, 65)
        score = _clamp(score, 0, 100)
        fav_days = sorted(d for d, c in per_day.items() if c >= 6)
        threats_out.append({
            "key": cfg["key"], "name": cfg["name"], "type": cfg["type"], "icon": cfg["icon"],
            "risk_level": _level(score), "score": round(score, 0),
            "drivers": _drivers(cfg, base_score, infections, dae, in_window, ndvi_status, scouted),
            "favorable_days": fav_days, "action": cfg["action"],
            # What to actually do about it — thresholds first, chemicals last.
            "treatment": treatments.for_threat(crop, cfg["key"]),
        })

    threats_out.sort(key=lambda t: t["score"], reverse=True)
    overall = threats_out[0]["risk_level"] if threats_out else "low"
    return {
        **base, "available": True, "dae": dae, "ndvi_status": ndvi_status,
        "overall_level": overall, "threats": threats_out,
        "summary": _summary(threats_out, crop),
        "assumptions": "Agro-met heuristics from the 5-day forecast, weighted by growth "
                       "stage, greenness trend and recent scouting. Decision-support, not a "
                       "validated forecast — always confirm by scouting.",
    }


def _summary(threats: list[dict[str, Any]], crop: str) -> str:
    if not threats:
        return "No specific threats modelled for this crop."
    top = threats[0]
    high = [t for t in threats if t["risk_level"] in ("high", "severe")]
    if top["risk_level"] in ("high", "severe"):
        when = f" — favourable {', '.join(top['favorable_days'][:3])}" if top["favorable_days"] else ""
        return (f"{top['risk_level'].capitalize()} risk of {top['name'].lower()}{when}. "
                f"{len(high)} threat(s) elevated — scout and be ready to act.")
    if top["risk_level"] == "moderate":
        return f"Moderate risk of {top['name'].lower()} building — keep scouting."
    return "Low pest & disease pressure forecast. Routine scouting is enough."
