"""Crop-type detection from the satellite NDVI phenology signature.

Every crop leaves a characteristic fingerprint in the NDVI time series — the
**season** it grows in, **how high** the canopy peaks, **when** it peaks, and
**how long** it stays green. This module extracts those features from a field's
NDVI series and scores them against per-crop signatures to rank the likely crop.

It is a suggestion, not a label: Kharif cereals (rice / maize / soybean) have
overlapping signatures, and a confident call needs a full, mostly cloud-free
season. Confidence reflects both the data quality and how cleanly the top
candidate separates from the rest.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Optional

from ..schemas import IndexPoint
from .yield_est import season_metrics

# Per-crop NDVI phenology signature (India):
#   season, typical peak NDVI, peak day-of-year window, green-season length days.
_SIG = {
    "wheat":     {"season": "rabi",      "peak": 0.82, "doy": (20, 70),   "cycle": (110, 155), "long": False},
    "rice":      {"season": "kharif",    "peak": 0.82, "doy": (225, 275), "cycle": (100, 145), "long": False},
    "cotton":    {"season": "kharif",    "peak": 0.77, "doy": (245, 310), "cycle": (150, 195), "long": False},
    "maize":     {"season": "kharif",    "peak": 0.85, "doy": (225, 270), "cycle": (85, 120),  "long": False},
    "soybean":   {"season": "kharif",    "peak": 0.82, "doy": (225, 260), "cycle": (90, 120),  "long": False},
    "onion":     {"season": "rabi",      "peak": 0.64, "doy": (35, 100),  "cycle": (110, 150), "long": False},
    "sugarcane": {"season": "perennial", "peak": 0.85, "doy": (150, 320), "cycle": (280, 365), "long": True},
}


def _circ(a: float, b: float) -> float:
    d = abs(a - b) % 365
    return min(d, 365 - d)


def _doy_score(doy: int, window: tuple[int, int]) -> float:
    lo, hi = window
    inside = (lo <= doy <= hi) if lo <= hi else (doy >= lo or doy <= hi)
    if inside:
        return 1.0
    d = min(_circ(doy, lo), _circ(doy, hi))
    return math.exp(-((d / 30.0) ** 2))


def _peak_score(peak: float, target: float) -> float:
    return math.exp(-(((peak - target) ** 2) / (2 * 0.09 ** 2)))


def _cycle_score(green_days: int, window: tuple[int, int]) -> float:
    lo, hi = window
    if green_days <= 0:
        return 0.5  # unknown → neutral
    if lo <= green_days <= hi:
        return 1.0
    d = lo - green_days if green_days < lo else green_days - hi
    return math.exp(-((d / 45.0) ** 2))


def _season_from_doy(doy: int, long_season: bool) -> str:
    if long_season:
        return "perennial"
    if 200 <= doy <= 330:
        return "kharif"
    if doy >= 335 or doy <= 90:
        return "rabi"
    return "zaid"


def detect(field: dict[str, Any], series: list[IndexPoint], source: str) -> dict[str, Any]:
    base = {"field_id": field["id"], "current_crop": field["crop"] or "unknown",
            "data_source": source}
    m = season_metrics(series)
    if not m or (m["peak_ndvi"] or 0) < 0.35:
        return {**base, "available": False, "peak_ndvi": m["peak_ndvi"] if m else None,
                "peak_date": m["peak_date"] if m else None, "season_inferred": "unknown",
                "green_days": 0, "valid_points": m["valid_points"] if m else 0,
                "best": None, "best_confidence": "none", "candidates": [],
                "summary": "Not enough crop canopy in the imagery yet to detect a "
                           "crop — check back once the field greens up over a season."}

    peak_ndvi = m["peak_ndvi"]
    peak_dt = datetime.strptime(m["peak_date"], "%Y-%m-%d")
    peak_doy = peak_dt.timetuple().tm_yday
    valid = [p for p in series if p.ndvi is not None and p.ndvi == p.ndvi]
    latest_dt = datetime.strptime(valid[-1].date, "%Y-%m-%d") if valid else peak_dt
    peak_recency_days = (latest_dt - peak_dt).days
    green_days = m["green_days"]
    long_season = green_days >= 250
    season_inf = _season_from_doy(peak_doy, long_season)

    candidates = []
    for crop, sig in _SIG.items():
        s_doy = _doy_score(peak_doy, sig["doy"])
        s_peak = _peak_score(peak_ndvi, sig["peak"])
        s_cycle = _cycle_score(green_days, sig["cycle"])
        s_season = 1.0 if sig["season"] in (season_inf, "perennial") or season_inf == sig["season"] else 0.55
        if sig["long"] and long_season:
            s_season = 1.0  # a year-round green field is a strong perennial signal
        score = 0.40 * s_doy + 0.32 * s_peak + 0.13 * s_season + 0.15 * s_cycle
        candidates.append({"crop": crop, "score": round(score, 3),
                           "_doy": s_doy, "_peak": s_peak})

    candidates.sort(key=lambda c: c["score"], reverse=True)

    # Confidence from data quality + separation between the top two candidates.
    top, second = candidates[0], candidates[1]
    sep = top["score"] - second["score"]
    good_data = m["valid_points"] >= 8 and m["captured_peak"]
    if top["score"] >= 0.75 and sep >= 0.12 and good_data:
        best_conf = "high"
    elif top["score"] >= 0.6 and (sep >= 0.06 or good_data):
        best_conf = "medium"
    else:
        best_conf = "low"

    out = []
    for c in candidates[:4]:
        out.append({"crop": c["crop"], "score": c["score"],
                    "confidence": _cand_conf(c["score"], best_conf, c is top),
                    "reasons": _reasons(c, peak_ndvi, peak_doy, m["peak_date"],
                                        green_days, season_inf)})

    return {**base, "available": True, "peak_ndvi": peak_ndvi, "peak_date": m["peak_date"],
            "season_inferred": season_inf, "green_days": green_days,
            "valid_points": m["valid_points"], "best": top["crop"],
            "best_confidence": best_conf, "candidates": out,
            "summary": _summary(field, top, best_conf, season_inf, m["peak_date"],
                                peak_recency_days)}


def _cand_conf(score: float, best_conf: str, is_top: bool) -> str:
    if is_top:
        return best_conf if best_conf != "none" else "low"
    return "high" if score >= 0.7 else "medium" if score >= 0.5 else "low"


def _reasons(c, peak_ndvi, peak_doy, peak_date, green_days, season_inf) -> list[str]:
    sig = _SIG[c["crop"]]
    r = []
    month = datetime.strptime(peak_date, "%Y-%m-%d").strftime("%b")
    if c["_doy"] >= 0.8:
        r.append(f"peaks in {month} — matches this crop's {sig['season']} timing")
    elif c["_doy"] < 0.4:
        r.append(f"peak timing ({month}) is off for this crop")
    if c["_peak"] >= 0.7:
        r.append(f"peak greenness {peak_ndvi:.2f} ≈ its typical {sig['peak']:.2f}")
    elif c["_peak"] < 0.4:
        r.append(f"peak greenness {peak_ndvi:.2f} unlike its typical {sig['peak']:.2f}")
    if sig["long"] and green_days >= 250:
        r.append("stays green much of the year — a perennial signature")
    return r or ["partial phenology match"]


def _summary(field, top, conf, season_inf, peak_date, recency_days) -> str:
    month = datetime.strptime(peak_date, "%Y-%m-%d").strftime("%B")
    lead = (f"Signature suggests **{top['crop']}** ({conf} confidence) — a "
            f"{season_inf} crop peaking around {month}")
    cur = (field["crop"] or "unknown").lower()
    if cur == "unknown":
        tail = ". Your field has no crop set — apply this if it looks right."
    elif cur == top["crop"]:
        tail = f". This matches your label ({cur}). ✓"
    else:
        tail = f". Your field is labelled '{cur}' — review if this differs."
    if recency_days > 75:
        tail += (f" Note: this peak was ~{recency_days} days ago, so it likely "
                 "reflects the previous season's crop; a newly-sown crop may not "
                 "have developed enough to detect yet.")
    return lead + tail
