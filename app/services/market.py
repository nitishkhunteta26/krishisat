"""Mandi (market) prices + profit calculator.

* **Prices** — daily Agmarknet mandi prices via data.gov.in when an API key is
  configured, otherwise synthetic-but-realistic demo prices so the feature works
  out of the box. Prices are ₹ per quintal (100 kg).
* **Profit** — revenue (yield × area × price) minus cost, with per-hectare and
  per-acre profit, break-even price, ROI and an MSP comparison.

Economics defaults (typical Indian yields/costs and 2024-25 MSP/FRP) are a
starting point the farmer can override in the UI.
"""

from __future__ import annotations

import random
from typing import Any, Optional

import httpx

from ..branding import get_brand
from ..config import get_settings
from . import cache
from .geo import centroid

_HA_PER_ACRE = 0.404686

# crop -> Agmarknet commodity name used for the price query.
_COMMODITY = {
    "wheat": "Wheat", "rice": "Rice", "cotton": "Cotton", "maize": "Maize",
    "soybean": "Soyabean", "onion": "Onion", "sugarcane": "Sugarcane",
}

# Per-crop economics: typical yield (qtl/ha), cultivation cost (₹/ha),
# MSP/FRP (₹/qtl, 2024-25; None where no support price), nominal market price.
_ECON = {
    "wheat":     {"yield": 32,  "cost": 40_000,  "msp": 2275, "nominal": 2400},
    "rice":      {"yield": 40,  "cost": 55_000,  "msp": 2300, "nominal": 2500},
    "cotton":    {"yield": 18,  "cost": 55_000,  "msp": 7121, "nominal": 7300},
    "maize":     {"yield": 30,  "cost": 35_000,  "msp": 2225, "nominal": 2100},
    "soybean":   {"yield": 12,  "cost": 30_000,  "msp": 4892, "nominal": 4600},
    "onion":     {"yield": 200, "cost": 80_000,  "msp": None, "nominal": 1600},
    "sugarcane": {"yield": 800, "cost": 120_000, "msp": 340,  "nominal": 350},
    "unknown":   {"yield": 20,  "cost": 40_000,  "msp": None, "nominal": 2000},
}

_state_cache: dict[str, Optional[str]] = {}


def economics_for(crop: str) -> dict[str, Any]:
    return _ECON.get((crop or "unknown").lower(), _ECON["unknown"])


# --- state detection (reverse geocode) --------------------------------------

async def _detect_state(lat: float, lon: float) -> Optional[str]:
    key = f"{lat:.2f},{lon:.2f}"
    if key in _state_cache:
        return _state_cache[key]
    # A field never moves — cache the reverse-geocode on disk for a month.
    ckey = {"lat": round(lat, 2), "lon": round(lon, 2)}
    hit = cache.load_json("geo-state", ckey, get_settings().cache_ttl_geo)
    if hit is not None:
        _state_cache[key] = hit.get("state")
        return _state_cache[key]
    state = None
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            resp = await client.get(
                "https://nominatim.openstreetmap.org/reverse",
                params={"lat": lat, "lon": lon, "format": "json", "zoom": 5},
                headers={"User-Agent": get_brand().user_agent},
            )
            resp.raise_for_status()
            state = resp.json().get("address", {}).get("state")
    except Exception as exc:  # noqa: BLE001
        print(f"[market] state lookup failed: {exc}")
    if state:
        cache.save_json("geo-state", ckey, {"state": state})
    _state_cache[key] = state
    return state


# --- prices -----------------------------------------------------------------

async def get_prices(commodity: Optional[str], state: Optional[str],
                     seed_key: str) -> tuple[list[dict[str, Any]], str]:
    settings = get_settings()
    if commodity and settings.mandi_live:
        # Cache the OUTCOME — live prices or the demo fallback — so a slow/flaky
        # data.gov.in response is only paid once, not on every field open.
        ckey = {"commodity": commodity, "state": state}
        hit = cache.load_json("mandi", ckey, settings.cache_ttl_market)
        if isinstance(hit, dict) and "recs" in hit:
            return hit["recs"], hit["src"]

        recs = None
        try:
            recs = await _agmarknet(settings, commodity, state)
        except Exception as exc:  # noqa: BLE001
            print(f"[market] agmarknet query failed, using demo: {exc}")
        src, out = ("agmarknet", recs) if recs else ("demo", _demo_prices(commodity, state, seed_key))
        cache.save_json("mandi", ckey, {"recs": out, "src": src})
        return out, src
    return _demo_prices(commodity, state, seed_key), "demo"


async def _agmarknet(settings, commodity: str, state: Optional[str]) -> list[dict[str, Any]]:
    params = {
        "api-key": settings.data_gov_api_key,
        "format": "json",
        "limit": 50,
        "filters[commodity]": commodity,
    }
    if state:
        params["filters[state]"] = state
    # data.gov.in is often slow; keep it snappy — a miss just yields demo prices.
    async with httpx.AsyncClient(timeout=8) as client:
        resp = await client.get(settings.data_gov_mandi_url, params=params)
        resp.raise_for_status()
        data = resp.json()
    if state and not data.get("records"):  # retry nationwide once
        params.pop("filters[state]")
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(settings.data_gov_mandi_url, params=params)
            resp.raise_for_status()
            data = resp.json()

    out = []
    for r in data.get("records", []):
        try:
            out.append({
                "market": r.get("market", "—"),
                "state": r.get("state", ""),
                "district": r.get("district", ""),
                "variety": r.get("variety", ""),
                "min_price": float(r.get("min_price") or 0),
                "max_price": float(r.get("max_price") or 0),
                "modal_price": float(r.get("modal_price") or 0),
                "date": r.get("arrival_date", ""),
            })
        except (TypeError, ValueError):
            continue
    out = [r for r in out if r["modal_price"] > 0]
    out.sort(key=lambda r: r["date"], reverse=True)
    return out[:20]


def _demo_prices(commodity: Optional[str], state: Optional[str],
                 seed_key: str) -> list[dict[str, Any]]:
    # Map the display commodity back to a nominal price.
    crop = next((c for c, name in _COMMODITY.items() if name == commodity), None)
    base = _ECON.get(crop, _ECON["unknown"])["nominal"] if crop else 2000
    rng = random.Random(hash((seed_key, commodity)) & 0xFFFFFFFF)

    markets = [
        ("Ludhiana", "Punjab"), ("Khanna", "Punjab"), ("Nashik", "Maharashtra"),
        ("Indore", "Madhya Pradesh"), ("Guntur", "Andhra Pradesh"),
        ("Karnal", "Haryana"), ("Rajkot", "Gujarat"), ("Erode", "Tamil Nadu"),
    ]
    if state:  # surface the field's state first
        markets.sort(key=lambda m: 0 if m[1] == state else 1)

    today = "2026-07-13"
    out = []
    for market, st in markets[:6]:
        modal = round(base * rng.uniform(0.88, 1.12) / 5) * 5
        spread = round(modal * rng.uniform(0.04, 0.10) / 5) * 5
        out.append({
            "market": market, "state": st, "district": market, "variety": "Local",
            "min_price": float(modal - spread), "max_price": float(modal + spread),
            "modal_price": float(modal), "date": today,
        })
    return out


# --- profit -----------------------------------------------------------------

def compute_profit(area_ha: float, yield_qtl_ha: float, price: float,
                   cost_ha: float, msp: Optional[float]) -> dict[str, Any]:
    revenue = yield_qtl_ha * area_ha * price
    cost = cost_ha * area_ha
    profit = revenue - cost
    per_ha = profit / area_ha if area_ha else 0.0
    breakeven = cost_ha / yield_qtl_ha if yield_qtl_ha else 0.0
    roi = (profit / cost * 100) if cost else 0.0

    vs_msp = None
    if msp:
        if price >= msp:
            vs_msp = f"Modal price is above MSP (₹{msp:,.0f}/qtl) by ₹{price - msp:,.0f}."
        else:
            vs_msp = (f"Modal price is ₹{msp - price:,.0f}/qtl below MSP "
                      f"(₹{msp:,.0f}) — consider selling to a government procurement centre.")

    return {
        "price_used": round(price, 2),
        "revenue": round(revenue, 0),
        "cost": round(cost, 0),
        "profit": round(profit, 0),
        "profit_per_ha": round(per_ha, 0),
        "profit_per_acre": round(per_ha * _HA_PER_ACRE, 0),
        "breakeven_price": round(breakeven, 0),
        "roi_pct": round(roi, 1),
        "vs_msp": vs_msp,
    }


def _price_stats(prices: list[dict[str, Any]]) -> dict[str, Any]:
    if not prices:
        return {"modal_avg": None, "modal_min": None, "modal_max": None,
                "best_market": None, "latest_date": None, "count": 0}
    modals = [p["modal_price"] for p in prices]
    best = max(prices, key=lambda p: p["modal_price"])
    return {
        "modal_avg": round(sum(modals) / len(modals), 0),
        "modal_min": round(min(modals), 0),
        "modal_max": round(max(modals), 0),
        "best_market": f"{best['market']} (₹{best['modal_price']:,.0f})",
        "latest_date": prices[0]["date"],
        "count": len(prices),
    }


async def market_report(field: dict[str, Any]) -> dict[str, Any]:
    crop = (field["crop"] or "unknown").lower()
    commodity = _COMMODITY.get(crop)
    area_ha = field["area_ha"] or 0.0
    econ = economics_for(crop)

    lon, lat = centroid(field["geometry"])
    state = await _detect_state(lat, lon)
    prices, source = await get_prices(commodity, state, seed_key=str(field["id"]))
    stats = _price_stats(prices)

    price = stats["modal_avg"] or econ["nominal"]
    profit = compute_profit(area_ha, econ["yield"], price, econ["cost"], econ["msp"])

    return {
        "field_id": field["id"], "crop": field["crop"], "commodity": commodity,
        "area_ha": round(area_ha, 3), "area_acre": round(area_ha / _HA_PER_ACRE, 2),
        "data_source": source, "state": state, "prices": prices,
        "price_stats": stats,
        "economics": {"yield_qtl_ha": econ["yield"], "cost_ha": econ["cost"],
                      "msp": econ["msp"]},
        "profit": profit,
        "summary": _summary(field, commodity, stats, profit, source),
    }


def _summary(field, commodity, stats, profit, source):
    if not commodity:
        return ("Set a specific crop for this field to see mandi prices and a "
                "profit estimate.")
    src = "" if source == "agmarknet" else " (demo prices — add a data.gov.in key for live)"
    where = f" across {stats['count']} markets" if stats["count"] else ""
    price_bit = (f"{commodity} is averaging ₹{stats['modal_avg']:,.0f}/qtl{where}{src}. "
                 if stats["modal_avg"] else "")
    if profit["profit"] >= 0:
        money = (f"At this price the field could net about ₹{profit['profit']:,.0f} "
                 f"(₹{profit['profit_per_acre']:,.0f}/acre, {profit['roi_pct']:.0f}% ROI).")
    else:
        money = (f"At this price the field would run a loss of ₹{-profit['profit']:,.0f} "
                 f"— break-even needs ₹{profit['breakeven_price']:,.0f}/qtl.")
    return price_bit + money
