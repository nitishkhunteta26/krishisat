"""Sentinel-1 radar analysis — all-weather vegetation, flood & soil-moisture.

C-band SAR sees through cloud and works day or night, so it fills the gaps when
optical (Sentinel-2) NDVI is cloud-blocked — critical during the monsoon.

From the VV/VH backscatter + RVI series it derives:

* **RVI status** — an all-weather greenness proxy (Radar Vegetation Index).
* **Flood / waterlogging** — open water reflects radar away from the sensor, so a
  sharply low VV flags standing water in the field.
* **Soil-moisture trend** — VV rises with surface wetness (strongest on bare /
  sparse canopy).
* **Cloud-gap fill** — how many radar passes landed on dates optical missed.
"""

from __future__ import annotations

from statistics import median
from typing import Any, Optional


def _rvi_status(rvi: float) -> str:
    if rvi >= 0.65:
        return "dense canopy"
    if rvi >= 0.45:
        return "good canopy"
    if rvi >= 0.30:
        return "moderate canopy"
    if rvi >= 0.15:
        return "sparse / early"
    return "bare / water"


def _num(v: Optional[float]) -> bool:
    return v is not None and v == v


def analyze(field: dict[str, Any], radar: list[dict[str, Any]],
            ndvi_series: list[Any], source: str) -> dict[str, Any]:
    valid = [p for p in radar if _num(p.get("rvi"))]
    base = {"field_id": field["id"], "data_source": source}
    if not valid:
        return {**base, "available": False, "series": [], "latest": None,
                "rvi_status": "unknown", "flood": None, "soil_moisture": None,
                "cloud_gap_fill": 0,
                "summary": "No all-weather observations available yet.",
                "note": ""}

    latest = valid[-1]
    rvi = latest["rvi"]
    vv = latest.get("vv_db")

    # --- flood / waterlogging: very low VV vs the recent baseline -----------
    recent_vv = [p["vv_db"] for p in valid[-6:-1] if _num(p.get("vv_db"))]
    baseline = median(recent_vv) if recent_vv else vv
    flood = None
    if _num(vv):
        drop = (baseline - vv) if _num(baseline) else 0.0
        if vv < -16 and drop > 3:
            flood = {"detected": True,
                     "detail": f"Surface reflectance dropped to {vv:.1f} dB "
                               f"({drop:.1f} dB below the recent baseline) — likely "
                               "standing water / waterlogging. Check field drainage."}
        else:
            flood = {"detected": False,
                     "detail": "No standing-water signature — backscatter is normal."}

    # --- soil-moisture trend from VV (recent vs prior) ----------------------
    soil = None
    vvs = [p["vv_db"] for p in valid if _num(p.get("vv_db"))]
    if len(vvs) >= 4:
        recent = sum(vvs[-3:]) / 3
        prior = sum(vvs[-6:-3]) / len(vvs[-6:-3]) if len(vvs) >= 6 else sum(vvs[:-3]) / len(vvs[:-3])
        d = recent - prior
        trend = "wetter" if d > 1.0 else "drier" if d < -1.0 else "stable"
        soil = {"trend": trend,
                "detail": {
                    "wetter": "Surface reflectance is rising — surface soil is getting wetter "
                              "(rain/irrigation); most reliable on bare or sparse fields.",
                    "drier": "Surface reflectance is falling — surface soil is drying out.",
                    "stable": "Surface soil moisture looks steady.",
                }[trend]}

    # --- cloud-gap fill: radar passes on dates optical had no clear NDVI -----
    optical_dates = {p.date for p in ndvi_series if getattr(p, "ndvi", None) is not None and p.ndvi == p.ndvi}
    gap_fill = sum(1 for p in valid[-8:] if p["date"] not in optical_dates)

    return {
        **base, "available": True, "series": valid, "latest": latest,
        "rvi_status": _rvi_status(rvi),
        "flood": flood, "soil_moisture": soil, "cloud_gap_fill": gap_fill,
        "summary": _summary(latest, rvi, flood, soil, gap_fill),
        "note": "All-weather imagery sees through cloud and works day or night, so it "
                "keeps monitoring the field through the monsoon when optical imagery "
                "is unavailable, giving an all-weather greenness reading.",
    }


def _summary(latest, rvi, flood, soil, gap_fill) -> str:
    if flood and flood["detected"]:
        return ("⚠ Possible waterlogging detected — " + flood["detail"])
    parts = [f"All-weather greenness {rvi:.2f} ({_rvi_status(rvi)}) as of {latest['date']}"]
    if soil and soil["trend"] != "stable":
        parts.append(f"surface soil trending {soil['trend']}")
    if gap_fill:
        parts.append(f"{gap_fill} recent all-weather check(s) covered cloudy gaps")
    return ". ".join(p[0].upper() + p[1:] for p in parts) + "."
