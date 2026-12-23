"""Farm Productivity & Credit-Readiness assessment (Sat2Credit / Sparta style).

WHAT THIS IS: a score built purely from the field's **multi-year satellite
record** — how much the land actually produces, how *consistently*, how often it
is cropped, which way it is trending, and its history of crop-loss events. Those
are exactly the things a lender wants to know about the *land* when a farmer
applies for a Kisan Credit Card (KCC) crop loan.

WHAT THIS IS NOT: a credit score. It contains **no financial data** — no
repayment history, no bank records, no income, no CIBIL. It cannot say whether a
bank should lend, or how much. It is *supporting evidence about the field* to
accompany an application, alongside the lender's own underwriting.

The loan figure shown is the **Scale-of-Finance entitlement** (what a farmer of
this crop and this area may apply for under KCC norms) — not a prediction of
what any bank will sanction.
"""

from __future__ import annotations

from statistics import mean, pstdev
from typing import Any, Optional

# Indicative Scale of Finance (Rs/ha) — set by each district's technical
# committee, so these are ballpark figures for the entitlement calculation.
_SOF = {
    "wheat": 45_000, "rice": 55_000, "cotton": 65_000, "maize": 40_000,
    "soybean": 40_000, "onion": 90_000, "sugarcane": 120_000, "unknown": 50_000,
}
# KCC limit = Scale of Finance x area, + 10% post-harvest/household
# + 20% farm-asset maintenance.
_KCC_UPLIFT = 1.30

_GRADES = [(80, "A", "Strong"), (65, "B", "Good"),
           (50, "C", "Moderate"), (0, "D", "Limited")]


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _grade(score: float) -> tuple[str, str]:
    for cut, letter, label in _GRADES:
        if score >= cut:
            return letter, label
    return "D", "Limited"


def assess(field: dict[str, Any], hist: dict[str, Any],
           events: list[dict[str, Any]], source: str) -> dict[str, Any]:
    crop = (field["crop"] or "unknown").lower()
    area_ha = field["area_ha"] or 0.0
    seasons = [s for s in hist["seasons"] if not s["ongoing"]]
    years = hist["years"]
    regional = hist["regional_avg_qtl_ha"] or 1.0

    base = {
        "field_id": field["id"], "crop": field["crop"], "data_source": source,
        "area_ha": round(area_ha, 3), "years_analysed": years,
        "seasons_analysed": len(seasons),
    }

    # Need a real track record before saying anything.
    if len(seasons) < 2:
        return {**base, "available": False, "score": 0.0, "grade": "-",
                "grade_label": "Insufficient record", "components": [],
                "avg_yield_qtl_ha": None, "yield_vs_regional_pct": None,
                "cropping_intensity": None, "damage_events": len(events),
                "sof_per_ha": float(_SOF.get(crop, _SOF["unknown"])),
                "crop_loan_value": 0.0, "kcc_entitlement": 0.0,
                "summary": ("Not enough cropping history yet — at least two "
                            "completed seasons are needed before the land's "
                            "productivity can be assessed."),
                }

    yields = [s["yield_qtl_ha"] for s in seasons]
    avg_yield = mean(yields)

    # 1. Productivity — output vs the regional benchmark for this crop.
    ratio = avg_yield / regional if regional else 0.0
    productivity = _clamp(ratio / 1.5 * 100)

    # 2. Consistency — low year-to-year variance = lower lending risk.
    cv = (pstdev(yields) / avg_yield) if avg_yield else 1.0
    consistency = _clamp(100 - cv * 250)

    # 3. Cropping intensity — 2 seasons/year (double-cropped) is full marks.
    per_year = len(seasons) / max(years, 1)
    intensity = _clamp(per_year / 2.0 * 100)

    # 4. Trend — is the land improving or degrading? (older -> newer)
    chron = list(reversed(seasons))  # hist.seasons is newest-first
    if len(chron) >= 4:
        half = len(chron) // 2
        early, late = mean(y["yield_qtl_ha"] for y in chron[:half]), \
            mean(y["yield_qtl_ha"] for y in chron[half:])
        delta = (late - early) / early * 100 if early else 0.0
        trend_score = _clamp(50 + delta * 3)
        trend_dir = "improving" if delta > 3 else "declining" if delta < -3 else "stable"
    else:
        trend_score, trend_dir, delta = 50.0, "too short to judge", 0.0

    # 5. Risk — history of crop-loss events (flood, hail, pest wipe-out).
    risk = _clamp(100 - 25 * len(events))

    score = (0.35 * productivity + 0.25 * consistency + 0.20 * intensity
             + 0.10 * trend_score + 0.10 * risk)
    letter, label = _grade(score)

    components = [
        {"name": "Productivity", "weight": 35, "score": round(productivity, 0),
         "detail": f"Averages {avg_yield:.1f} qtl/ha vs a regional {regional:.0f} "
                   f"({(ratio - 1) * 100:+.0f}%)."},
        {"name": "Consistency", "weight": 25, "score": round(consistency, 0),
         "detail": f"Year-to-year yield varies by {cv * 100:.0f}% — "
                   + ("very steady." if cv < 0.12 else "moderately steady."
                      if cv < 0.25 else "volatile, which raises lending risk.")},
        {"name": "Cropping intensity", "weight": 20, "score": round(intensity, 0),
         "detail": f"{len(seasons)} seasons in {years} years "
                   f"({per_year:.1f}/year) — "
                   + ("double-cropped." if per_year >= 1.7 else
                      "single-cropped; land idle part of the year."
                      if per_year >= 0.8 else "often fallow.")},
        {"name": "Trend", "weight": 10, "score": round(trend_score, 0),
         "detail": f"Productivity is {trend_dir}"
                   + (f" ({delta:+.0f}% recent vs earlier seasons)."
                      if len(chron) >= 4 else ".")},
        {"name": "Loss history", "weight": 10, "score": round(risk, 0),
         "detail": (f"{len(events)} crop-loss event(s) detected in the record."
                    if events else "No crop-loss events detected in the record.")},
    ]

    sof = float(_SOF.get(crop, _SOF["unknown"]))
    crop_loan = sof * area_ha
    kcc = crop_loan * _KCC_UPLIFT

    return {
        **base, "available": True,
        "score": round(score, 1), "grade": letter, "grade_label": label,
        "components": components,
        "avg_yield_qtl_ha": round(avg_yield, 1),
        "yield_vs_regional_pct": round((ratio - 1) * 100, 0),
        "cropping_intensity": round(per_year, 2),
        "damage_events": len(events),
        "sof_per_ha": sof,
        "crop_loan_value": round(crop_loan, 0),
        "kcc_entitlement": round(kcc, 0),
        "summary": _summary(letter, label, score, avg_yield, regional, per_year, kcc),
    }


def _summary(letter, label, score, avg_yield, regional, per_year, kcc) -> str:
    vs = (avg_yield / regional - 1) * 100 if regional else 0
    return (
        f"Grade {letter} ({label}) - {score:.0f}/100. This land yields "
        f"{avg_yield:.1f} qtl/ha ({vs:+.0f}% vs the regional average) across "
        f"{per_year:.1f} season(s) a year. Under KCC Scale-of-Finance norms a "
        f"farmer of this crop and area may apply for around Rs {kcc:,.0f}. "
        "This assesses the LAND from satellite history only - the bank still "
        "does its own credit checks."
    )
