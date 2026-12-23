"""Crop damage assessment for insurance claims (PMFBY / Sat2Claim style).

Satellite is **timestamped, independent evidence** of crop loss: nobody can
back-date a Sentinel-2 scene. This module scans the recent record for a damage
event and assembles the proof:

* **Sudden NDVI collapse** between two passes — the signature of hail, lodging,
  pest/disease wipe-out, grazing or flooding (as opposed to the slow, expected
  decline of ripening).
* **Radar cross-check** — a matching VV collapse means standing water, which
  distinguishes *flooding* from other causes (and Sentinel-1 sees through the
  monsoon cloud that hides the optical view).
* **Affected area** — the share of the field's zones now below a healthy baseline.

Harvest is explicitly excluded: a drop late in the crop cycle, after a normal
peak, is ripening — not damage. Reporting that as a claim would be wrong.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from ..schemas import IndexPoint

_WINDOW_DAYS = 120      # how far back to look for an event
_MIN_DROP = 0.15        # NDVI fall between passes that counts as a shock
_FLOOD_VV = -16.0       # VV (dB) below this = likely standing water
# A healthy crop sits near its seasonal peak. If NDVI has already fallen well
# below the peak, the crop is ripening/senescing and a further drop is harvest,
# not damage. This ratio is label-independent (doesn't trust the crop's stated
# cycle length, which is often wrong for the season actually in the ground).
_SENESCING = 0.75


def _valid(series: list[IndexPoint]):
    return [p for p in series if p.ndvi is not None and p.ndvi == p.ndvi]


def _severity(drop: float, area_pct: float) -> str:
    if drop >= 0.30 or area_pct >= 60:
        return "severe"
    if drop >= 0.22 or area_pct >= 35:
        return "moderate"
    return "minor"


def _radar_flood_near(radar: list[dict[str, Any]], when: datetime,
                      window: int = 20) -> Optional[dict[str, Any]]:
    """A low-VV radar pass within +/- `window` days of the event = standing water."""
    best = None
    for p in radar:
        vv = p.get("vv_db")
        if vv is None:
            continue
        try:
            d = datetime.strptime(p["date"], "%Y-%m-%d")
        except (ValueError, KeyError):
            continue
        if abs((d - when).days) <= window and vv < _FLOOD_VV:
            if best is None or vv < best["vv_db"]:
                best = {"date": p["date"], "vv_db": vv}
    return best


_LOSS_DROP = 0.20  # a real loss event is bigger than routine NDVI wobble


def count_events(series: list[IndexPoint], crop: str) -> list[dict[str, Any]]:
    """Damage-like NDVI collapses across the *whole* record (not just the recent
    window), used for the multi-year risk history.

    Stricter than `assess`: a genuine crop loss must be a large drop that does
    **not rebound** at the next pass. A dip that recovers straight away was a
    cloud edge or sensor noise, not a lost crop — counting those would unfairly
    mark a good field as high-risk.
    """
    from .history import segment

    pts = _valid(series)
    seasons = segment(series, crop)
    events: list[dict[str, Any]] = []

    for i in range(1, len(pts)):
        prev, cur = pts[i - 1], pts[i]
        drop = prev.ndvi - cur.ndvi
        if drop < _LOSS_DROP:
            continue
        when = datetime.strptime(prev.date, "%Y-%m-%d")
        peak = None
        for s in seasons:
            if (datetime.strptime(s["start"], "%Y-%m-%d") <= when
                    <= datetime.strptime(s["end"], "%Y-%m-%d")):
                peak = s["peak_ndvi"]
                break
        if peak is None or prev.ndvi < _SENESCING * peak:
            continue  # senescing / not in a season -> ripening, not damage

        # Persistence: if the canopy bounces back next pass, it wasn't a loss.
        if i + 1 < len(pts):
            if pts[i + 1].ndvi > cur.ndvi + drop * 0.5:
                continue

        events.append({"date": cur.date, "drop": round(drop, 3)})
    return events


def assess(field: dict[str, Any], series: list[IndexPoint],
           radar: list[dict[str, Any]], vigor: dict[str, Any],
           source: str) -> dict[str, Any]:
    from .history import segment  # local import avoids a cycle

    crop = (field["crop"] or "unknown").lower()
    area_ha = field["area_ha"] or 0.0
    pts = _valid(series)
    base = {"field_id": field["id"], "crop": field["crop"], "data_source": source,
            "area_ha": round(area_ha, 3)}

    today = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = today - timedelta(days=_WINDOW_DAYS)
    recent = [p for p in pts if datetime.strptime(p.date, "%Y-%m-%d") >= cutoff]
    if len(recent) < 2:
        return {**base, "detected": False, "event": None, "evidence": [],
                "summary": "Not enough recent cloud-free imagery to assess damage."}

    # Which growing season is each date in, and how high did that season peak?
    seasons = segment(series, crop)

    def _season_peak(when: datetime) -> Optional[float]:
        for s in seasons:
            start = datetime.strptime(s["start"], "%Y-%m-%d")
            end = datetime.strptime(s["end"], "%Y-%m-%d")
            if start <= when <= end:
                return s["peak_ndvi"]
        return None

    # Biggest single-pass NDVI collapse in the window.
    worst = None
    for i in range(1, len(recent)):
        prev, cur = recent[i - 1], recent[i]
        drop = prev.ndvi - cur.ndvi
        if drop < _MIN_DROP:
            continue
        when = datetime.strptime(cur.date, "%Y-%m-%d")

        # Harvest/ripening filter: if the canopy had already fallen well below
        # that season's peak, the crop was senescing — this is a harvest, not a
        # loss of standing crop.
        peak = _season_peak(datetime.strptime(prev.date, "%Y-%m-%d"))
        if peak and prev.ndvi < _SENESCING * peak:
            continue

        if worst is None or drop > worst["drop"]:
            worst = {"drop": drop, "before": prev, "after": cur, "when": when}

    if worst is None:
        return {**base, "detected": False, "event": None, "evidence": [],
                "summary": "No damage event detected. Crop greenness shows no abnormal collapse "
                           "in the last 120 days (any decline is consistent with normal "
                           "ripening)."}

    flood = _radar_flood_near(radar, worst["when"])
    area_pct = float(vigor.get("stressed_fraction") or 0.0)
    severity = _severity(worst["drop"], area_pct)

    if flood:
        kind = "Flooding / waterlogging"
        cause = ("Sentinel-1 radar shows a collapse in backscatter "
                 f"({flood['vv_db']:.1f} dB on {flood['date']}), the signature of "
                 "standing water over the field.")
    else:
        kind = "Sudden crop loss"
        cause = ("Optical imagery shows an abrupt loss of canopy not explained by "
                 "the crop's growth stage - consistent with hail, lodging, pest or "
                 "disease damage, or grazing.")

    evidence = [
        f"Greenness fell from {worst['before'].ndvi:.2f} ({worst['before'].date}) to "
        f"{worst['after'].ndvi:.2f} ({worst['after'].date}) - a drop of {worst['drop']:.2f}.",
        cause,
        f"Approximately {area_pct:.0f}% of the field area is currently below a "
        f"healthy canopy baseline (~{area_ha * area_pct / 100:.2f} ha of "
        f"{area_ha:.2f} ha).",
        "Imagery is from the EU Copernicus programme (Sentinel-2 optical, "
        "Sentinel-1 radar); acquisition dates are fixed at capture and cannot be "
        "altered after the fact.",
    ]

    event = {
        "date": worst["after"].date,
        "type": kind,
        "severity": severity,
        "ndvi_before": round(worst["before"].ndvi, 3),
        "ndvi_after": round(worst["after"].ndvi, 3),
        "ndvi_drop": round(worst["drop"], 3),
        "date_before": worst["before"].date,
        "affected_pct": round(area_pct, 0),
        "affected_ha": round(area_ha * area_pct / 100, 2),
        "flood_detected": bool(flood),
        "flood_vv_db": flood["vv_db"] if flood else None,
    }
    return {
        **base, "detected": True, "event": event, "evidence": evidence,
        "summary": (f"{severity.capitalize()} damage detected on {event['date']}: "
                    f"{kind.lower()}. Greenness dropped {event['ndvi_drop']:.2f} and "
                    f"~{event['affected_pct']:.0f}% of the field "
                    f"({event['affected_ha']:.2f} ha) is affected."),
    }
