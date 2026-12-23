"""Multi-year season archive.

Sentinel-2 has imaged every field since 2015, so a field's NDVI record holds
years of growing seasons. This module walks a long series, cuts it into
**discrete seasons** (green-up -> peak -> senescence), and reports each one:
when it was sown, how high the canopy peaked, how long it stayed green, and the
yield that implies. That gives year-over-year comparison, a best/worst season,
and the track record that underpins benchmarking (and, later, credit scoring).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from ..schemas import IndexPoint
from .yield_est import _cfg, estimate

_GREEN_ON = 0.35    # NDVI at which a crop is clearly up
_GREEN_OFF = 0.30   # falls back below this -> harvested / senesced
_MIN_PEAK = 0.40    # ignore weed flushes / noise
_MIN_DAYS = 45      # a real season lasts at least this long


def _label(peak: datetime) -> tuple[str, str]:
    """Indian season label from the peak month."""
    m, y = peak.month, peak.year
    if 7 <= m <= 11:
        return f"Kharif {y}", "kharif"
    if m == 12:
        return f"Rabi {y}-{str(y + 1)[2:]}", "rabi"
    if 1 <= m <= 4:
        return f"Rabi {y - 1}-{str(y)[2:]}", "rabi"
    return f"Zaid {y}", "zaid"


def _season(pts: list[tuple[datetime, float]], crop: str,
            ongoing: bool) -> dict[str, Any]:
    peak_dt, peak_ndvi = max(pts, key=lambda t: t[1])
    start, end = pts[0][0], pts[-1][0]
    green = [d for d, v in pts if v >= 0.40]
    green_days = (green[-1] - green[0]).days if len(green) >= 2 else 0

    # Cumulative greenness (NDVI-days above bare soil) - a biomass proxy.
    integral = 0.0
    for i in range(1, len(pts)):
        dt = (pts[i][0] - pts[i - 1][0]).days
        a = max(0.0, pts[i - 1][1] - 0.15)
        b = max(0.0, pts[i][1] - 0.15)
        integral += (a + b) / 2 * dt

    est = estimate(crop, {
        "peak_ndvi": peak_ndvi, "green_days": green_days,
        "valid_points": len(pts), "captured_peak": not ongoing,
        "season_complete": not ongoing, "in_season": ongoing,
    })
    label, season = _label(peak_dt)
    return {
        "label": label, "season": season,
        "start": start.strftime("%Y-%m-%d"),
        "peak_date": peak_dt.strftime("%Y-%m-%d"),
        "end": end.strftime("%Y-%m-%d"),
        "peak_ndvi": round(peak_ndvi, 3),
        "duration_days": (end - start).days,
        "green_days": green_days,
        "integral": round(integral, 1),
        "yield_qtl_ha": round(est["yield_qtl_ha"], 1),
        "ongoing": ongoing,
    }


def segment(series: list[IndexPoint], crop: str) -> list[dict[str, Any]]:
    valid = [
        (datetime.strptime(p.date, "%Y-%m-%d"), float(p.ndvi))
        for p in series if p.ndvi is not None and p.ndvi == p.ndvi
    ]
    seasons: list[dict[str, Any]] = []
    run: list[tuple[datetime, float]] = []
    active = False

    for dt, v in valid:
        if not active:
            if v >= _GREEN_ON:
                active, run = True, [(dt, v)]
        else:
            run.append((dt, v))
            if v < _GREEN_OFF:
                peak = max(r[1] for r in run)
                if peak >= _MIN_PEAK and (run[-1][0] - run[0][0]).days >= _MIN_DAYS:
                    seasons.append(_season(run, crop, ongoing=False))
                active, run = False, []

    if active and run:  # a season still in progress
        peak = max(r[1] for r in run)
        if peak >= _MIN_PEAK:
            seasons.append(_season(run, crop, ongoing=True))
    return seasons


def build(field: dict[str, Any], series: list[IndexPoint], source: str,
          years: int) -> dict[str, Any]:
    crop = (field["crop"] or "unknown").lower()
    seasons = segment(series, crop)
    cfg = _cfg(crop)

    done = [s for s in seasons if not s["ongoing"] and s["yield_qtl_ha"] > 0]
    best = max(done, key=lambda s: s["yield_qtl_ha"]) if done else None
    worst = min(done, key=lambda s: s["yield_qtl_ha"]) if done else None
    avg_yield = round(sum(s["yield_qtl_ha"] for s in done) / len(done), 1) if done else None
    avg_peak = round(sum(s["peak_ndvi"] for s in done) / len(done), 3) if done else None

    current = next((s for s in seasons if s["ongoing"]), None)
    vs_avg: Optional[float] = None
    if current and avg_yield:
        vs_avg = round((current["yield_qtl_ha"] - avg_yield) / avg_yield * 100, 0)

    return {
        "field_id": field["id"], "crop": field["crop"], "data_source": source,
        "years": years, "points": len([p for p in series if p.ndvi is not None]),
        "seasons": list(reversed(seasons)),   # newest first
        "seasons_found": len(seasons),
        "avg_yield_qtl_ha": avg_yield,
        "avg_peak_ndvi": avg_peak,
        "regional_avg_qtl_ha": float(cfg["regional_avg"]),
        "best": best["label"] if best else None,
        "best_yield": best["yield_qtl_ha"] if best else None,
        "worst": worst["label"] if worst else None,
        "worst_yield": worst["yield_qtl_ha"] if worst else None,
        "current_vs_avg_pct": vs_avg,
        "summary": _summary(seasons, done, avg_yield, best, worst, current, vs_avg),
    }


def _summary(seasons, done, avg_yield, best, worst, current, vs_avg) -> str:
    if not seasons:
        return ("No complete growing season found in the archive yet - the field "
                "may be fallow, or needs a longer history window.")
    parts = [f"{len(seasons)} season(s) on record"]
    if avg_yield:
        parts.append(f"averaging {avg_yield} qtl/ha")
    if best and worst and best["label"] != worst["label"]:
        parts.append(f"best was {best['label']} ({best['yield_qtl_ha']} qtl/ha), "
                     f"weakest {worst['label']} ({worst['yield_qtl_ha']})")
    if current:
        if vs_avg is not None:
            direction = "above" if vs_avg >= 0 else "below"
            parts.append(f"the current season is tracking {abs(vs_avg):.0f}% "
                         f"{direction} your own average")
        else:
            parts.append("a season is currently in progress")
    return ". ".join(p[0].upper() + p[1:] for p in parts) + "."
