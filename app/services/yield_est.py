"""Satellite yield estimation & benchmarking.

Seasonal NDVI is a well-established proxy for crop biomass and yield: a field's
**peak canopy** (how green it got) and **canopy duration** (how long it stayed
green) together track how much the crop produced. This module turns a field's
NDVI time series into an estimated yield expressed as a fraction of the crop's
attainable potential, then benchmarks it against:

* the **regional average** yield for that crop,
* the **achievable potential** (the yield gap that better management could close),
* **peer fields** of the same crop tracked in this app.

Optical yield estimation is inherently uncertain (no local calibration, cloud
gaps, one sensor), so every estimate carries a **confidence** rating and a range.
It is a planning aid, not a guaranteed harvest figure.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from ..schemas import IndexPoint
from .market import economics_for

# Per-crop yield model:
#   potential    – attainable yield (qtl/ha) under excellent management
#   regional_avg – typical average yield (qtl/ha) for benchmarking
#   peak_ref     – NDVI a well-performing field of this crop reaches at peak
#   cycle_days   – length of the crop cycle
_YIELD = {
    "wheat":     {"potential": 55,   "regional_avg": 32,  "peak_ref": 0.82, "cycle_days": 140},
    "rice":      {"potential": 65,   "regional_avg": 40,  "peak_ref": 0.82, "cycle_days": 135},
    "cotton":    {"potential": 30,   "regional_avg": 18,  "peak_ref": 0.80, "cycle_days": 170},
    "maize":     {"potential": 55,   "regional_avg": 30,  "peak_ref": 0.85, "cycle_days": 110},
    "soybean":   {"potential": 25,   "regional_avg": 12,  "peak_ref": 0.82, "cycle_days": 105},
    "onion":     {"potential": 350,  "regional_avg": 200, "peak_ref": 0.78, "cycle_days": 130},
    "sugarcane": {"potential": 1200, "regional_avg": 800, "peak_ref": 0.85, "cycle_days": 330},
    "unknown":   {"potential": 40,   "regional_avg": 20,  "peak_ref": 0.80, "cycle_days": 130},
}

_HA_PER_ACRE = 0.404686
_BARE = 0.15   # bare-soil NDVI baseline subtracted for the greenness integral


def _cfg(crop: str) -> dict[str, Any]:
    return _YIELD.get((crop or "unknown").lower(), _YIELD["unknown"])


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def season_metrics(series: list[IndexPoint]) -> Optional[dict[str, Any]]:
    valid = [
        (datetime.strptime(p.date, "%Y-%m-%d"), p.ndvi)
        for p in series if p.ndvi is not None and p.ndvi == p.ndvi
    ]
    if not valid:
        return None

    peak_ndvi = max(v for _, v in valid)
    peak_idx = max(range(len(valid)), key=lambda i: valid[i][1])
    peak_date = valid[peak_idx][0].strftime("%Y-%m-%d")

    green = [(d, v) for d, v in valid if v >= 0.40]
    green_days = (green[-1][0] - green[0][0]).days if len(green) >= 2 else 0

    integral = 0.0
    for i in range(1, len(valid)):
        dt = (valid[i][0] - valid[i - 1][0]).days
        a = max(0.0, valid[i - 1][1] - _BARE)
        b = max(0.0, valid[i][1] - _BARE)
        integral += (a + b) / 2.0 * dt

    latest = valid[-1][1]
    captured_peak = peak_idx < len(valid) - 1  # we have observations past the peak
    season_complete = captured_peak and latest < peak_ndvi * 0.85
    in_season = (not season_complete) and peak_ndvi >= 0.40 and latest >= 0.40

    return {
        "peak_ndvi": round(peak_ndvi, 3), "peak_date": peak_date,
        "green_days": green_days, "integral": round(integral, 1),
        "valid_points": len(valid), "captured_peak": captured_peak,
        "in_season": in_season, "season_complete": season_complete,
    }


def estimate(crop: str, m: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Estimate yield (qtl/ha) and confidence from season metrics."""
    cfg = _cfg(crop)
    if not m or (m["peak_ndvi"] or 0) < 0.35:
        return {
            "yield_qtl_ha": 0.0, "attainment": 0.0, "confidence": "none",
            "unc": 0.0,
            "note": "No active crop canopy detected this season yet — cannot "
                    "estimate yield. Check back once the crop greens up.",
        }

    peak_ratio = (m["peak_ndvi"] - 0.20) / (cfg["peak_ref"] - 0.20)
    dur_factor = _clamp(m["green_days"] / (0.75 * cfg["cycle_days"]), 0.0, 1.10)
    attainment = _clamp(0.70 * peak_ratio + 0.30 * dur_factor, 0.05, 1.10)
    yield_ha = cfg["potential"] * attainment

    if m["valid_points"] >= 8 and m["season_complete"]:
        conf, unc, note = "high", 0.12, "Full season captured with good imagery."
    elif m["captured_peak"] or m["valid_points"] >= 6:
        if m["in_season"]:
            conf, unc, note = "medium", 0.20, (
                "Provisional in-season projection — the crop is still growing, so "
                "the final figure may rise if it keeps its canopy.")
        else:
            conf, unc, note = "medium", 0.20, "Peak canopy captured; moderate confidence."
    else:
        conf, unc, note = "low", 0.30, (
            "Few clear observations / peak not yet captured — treat as a rough "
            "early indication only.")

    return {"yield_qtl_ha": yield_ha, "attainment": attainment,
            "confidence": conf, "unc": unc, "note": note}


def build(field: dict[str, Any], series: list[IndexPoint], source: str,
          peers: list[tuple[dict[str, Any], list[IndexPoint]]]) -> dict[str, Any]:
    crop = (field["crop"] or "unknown").lower()
    cfg = _cfg(crop)
    area_ha = field["area_ha"] or 0.0

    m = season_metrics(series)
    est = estimate(crop, m)
    y_ha = est["yield_qtl_ha"]

    metrics = m or {
        "peak_ndvi": None, "peak_date": None, "green_days": 0, "integral": 0.0,
        "valid_points": 0, "captured_peak": False, "in_season": False,
    }

    estimate_out = {
        "yield_qtl_ha": round(y_ha, 1),
        "yield_qtl_acre": round(y_ha * _HA_PER_ACRE, 2),
        "total_qtl": round(y_ha * area_ha, 1),
        "total_tonnes": round(y_ha * area_ha / 10.0, 2),
        "attainment_pct": round(est["attainment"] * 100, 0),
        "range_low_qtl_ha": round(y_ha * (1 - est["unc"]), 1),
        "range_high_qtl_ha": round(y_ha * (1 + est["unc"]), 1),
        "confidence": est["confidence"], "note": est["note"],
    }

    # --- benchmark ---------------------------------------------------------
    regional = cfg["regional_avg"]
    vs_regional = round((y_ha - regional) / regional * 100, 0) if regional and y_ha else None
    yield_gap = round(max(0.0, cfg["potential"] - y_ha), 1)

    peer_yields = []
    for pf, pseries in peers:
        pm = season_metrics(pseries)
        pe = estimate(crop, pm)
        if pe["confidence"] != "none":
            peer_yields.append((pf["id"], pe["yield_qtl_ha"]))
    peers_out = {"count": len(peer_yields), "rank": None, "percentile": None,
                 "peer_avg_qtl_ha": None}
    if peer_yields and est["confidence"] != "none":
        all_y = peer_yields + [(field["id"], y_ha)]
        ranked = sorted(all_y, key=lambda t: t[1], reverse=True)
        rank = next(i for i, (fid, _) in enumerate(ranked) if fid == field["id"]) + 1
        peers_out = {
            "count": len(peer_yields), "rank": rank,
            "percentile": round((len(ranked) - rank) / (len(ranked) - 1) * 100, 0)
            if len(ranked) > 1 else 100.0,
            "peer_avg_qtl_ha": round(sum(v for _, v in peer_yields) / len(peer_yields), 1),
        }

    benchmark = {
        "regional_avg_qtl_ha": float(regional), "vs_regional_pct": vs_regional,
        "potential_qtl_ha": float(cfg["potential"]), "yield_gap_qtl_ha": yield_gap,
        "peers": peers_out,
    }

    revenue = None
    if y_ha:
        revenue = round(y_ha * area_ha * economics_for(crop)["nominal"], 0)

    return {
        "field_id": field["id"], "crop": field["crop"],
        "area_ha": round(area_ha, 3), "area_acre": round(area_ha / _HA_PER_ACRE, 2),
        "data_source": source, "metrics": metrics, "estimate": estimate_out,
        "benchmark": benchmark, "revenue_potential": revenue,
        "summary": _summary(estimate_out, benchmark, crop),
    }


def _summary(est: dict[str, Any], bm: dict[str, Any], crop: str) -> str:
    if est["confidence"] == "none":
        return est["note"]
    parts = [f"Estimated yield ~{est['yield_qtl_acre']:.1f} qtl/acre "
             f"({est['total_tonnes']:.1f} t total), about {est['attainment_pct']:.0f}% "
             "of this crop's potential"]
    if bm["vs_regional_pct"] is not None:
        d = bm["vs_regional_pct"]
        parts.append(f"{'above' if d >= 0 else 'below'} the regional average by "
                     f"{abs(d):.0f}%")
    if bm["yield_gap_qtl_ha"] > 0.5:
        parts.append(f"closing the yield gap could add up to "
                     f"{bm['yield_gap_qtl_ha']:.0f} qtl/ha")
    pr = bm["peers"]
    if pr["count"] and pr["rank"]:
        parts.append(f"ranked {pr['rank']} of {pr['count'] + 1} among your "
                     f"{crop} fields")
    return ". ".join(p[0].upper() + p[1:] for p in parts) + f". Confidence: {est['confidence']}."
