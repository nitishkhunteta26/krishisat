"""Zone-based action plan & variable-rate prescription.

Turns the within-field stress zones (from `vigor.analyze`) into something a
farmer can act on:

* a **prioritised action per zone**, chosen from the zone's *cause* — moisture-
  stressed zones get an irrigation/drainage action, not blind fertiliser;
* **GPS scouting waypoints** for the worst zones, to walk and ground-truth;
* a **variable-rate nitrogen (VRN) prescription** — a per-zone N rate that puts
  correction only where it is needed, exportable as **GeoJSON** (for GIS / VR
  machinery) and **CSV**.

The strategy is deliberately *corrective and cautious*: it recommends scouting
before dumping inputs on severe zones, because low NDVI can be pest, disease,
waterlogging or poor soil — not always nitrogen.
"""

from __future__ import annotations

import csv
import io
from typing import Any

from .geo import centroid, polygon_area_ha

# Recommended base nitrogen rate (kg N/ha) per crop for a healthy zone.
_N_BASE = {
    "wheat": 120, "rice": 100, "cotton": 90, "maize": 120,
    "soybean": 20, "onion": 110, "sugarcane": 250, "unknown": 100,
}

_PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2, "none": 3}
_SEVERITY = {"severe": 0, "moderate": 1, "mild": 2, "none": 3, "no_data": 4}


def _base_n(crop: str) -> float:
    return float(_N_BASE.get((crop or "unknown").lower(), 100))


def _zone_action(level: str, cause: str) -> tuple[str, str, float]:
    """Map (stress level, cause) → (action text, priority, N-rate multiplier)."""
    if level in ("none", "no_data"):
        return ("Standard management — no extra input needed.", "none", 1.0)

    moisture = "moisture" in cause
    low_vigour = "vigour" in cause

    if moisture and low_vigour:
        return ("Priority: fix moisture (irrigation/drainage) first, then a "
                "corrective nitrogen top-dressing once the crop recovers.",
                "high", 1.2)
    if moisture:
        return ("Check irrigation / drainage here — do NOT add fertiliser until "
                "the moisture problem is corrected.", "medium", 1.0)
    # Low-vigour (nutrient-suspected) zones, graded by severity.
    if level == "severe":
        return ("Priority scout — apply extra nitrogen AND investigate pest, "
                "disease or soil issues; don't rely on fertiliser alone.",
                "high", 1.4)
    if level == "moderate":
        return ("Scout this zone; if nitrogen deficiency is confirmed, apply a "
                "higher top-dressing.", "medium", 1.25)
    return ("Light corrective nitrogen top-dressing.", "low", 1.1)


def build(field: dict[str, Any], vigor: dict[str, Any]) -> dict[str, Any]:
    crop = field["crop"] or "unknown"
    base_n = _base_n(crop)
    area_ha = field["area_ha"] or 0.0

    zones_out: list[dict[str, Any]] = []
    action_area = 0.0
    prescribed_n = 0.0
    managed_area = 0.0

    for z in vigor.get("zones", []):
        if z["stress_level"] == "no_data":
            continue
        lon, lat = centroid(z["geometry"])
        z_area = polygon_area_ha(z["geometry"])
        action, priority, mult = _zone_action(z["stress_level"], z["cause"])
        n_rate = round(base_n * mult, 0)

        prescribed_n += n_rate * z_area
        managed_area += z_area
        if priority != "none":
            action_area += z_area

        zones_out.append({
            "row": z["row"], "col": z["col"],
            "lat": round(lat, 6), "lon": round(lon, 6),
            "ndvi": z["ndvi"], "ndmi": z["ndmi"],
            "stress_level": z["stress_level"], "cause": z["cause"] or "healthy",
            "priority": priority, "action": action,
            "n_rate_kg_ha": n_rate, "area_ha": round(z_area, 3),
        })

    # Scouting waypoints — the zones worth physically checking, worst first.
    scout_zones = [z for z in zones_out if z["priority"] in ("high", "medium")]
    scout_zones.sort(key=lambda z: (_SEVERITY.get(z["stress_level"], 9),
                                    _PRIORITY_ORDER[z["priority"]]))
    scouting = [{
        "n": i + 1, "lat": z["lat"], "lon": z["lon"],
        "stress_level": z["stress_level"], "cause": z["cause"], "action": z["action"],
    } for i, z in enumerate(scout_zones[:6])]

    # Totals — compare targeted VR application against a uniform base dressing.
    standard_n = base_n * area_ha
    # Scale prescribed to the actual field area (managed_area is the raster's
    # in-field coverage, which can differ slightly from the stored area).
    if managed_area > 0:
        prescribed_n *= area_ha / managed_area
        action_area *= area_ha / managed_area
    extra_n = prescribed_n - standard_n

    totals = {
        "base_n_kg_ha": base_n,
        "standard_n_kg": round(standard_n, 0),
        "prescribed_n_kg": round(prescribed_n, 0),
        "extra_n_kg": round(extra_n, 0),
        "area_ha": round(area_ha, 3),
        "action_area_ha": round(action_area, 2),
        "zones_total": len(zones_out),
        "zones_action": sum(1 for z in zones_out if z["priority"] != "none"),
    }

    return {
        "field_id": field["id"], "crop": crop,
        "data_source": vigor.get("data_source", "demo"),
        "grid_size": vigor.get("grid_size", 0), "bbox": vigor.get("bbox", []),
        "strategy": "Corrective variable-rate nitrogen (cause-aware)",
        "totals": totals, "scouting": scouting, "zones": zones_out,
        "summary": _summary(field, totals, scouting),
        "downloads": {
            "geojson": f"/api/fields/{field['id']}/prescription.geojson",
            "csv": f"/api/fields/{field['id']}/prescription.csv",
        },
    }


def _summary(field: dict[str, Any], totals: dict[str, Any],
             scouting: list[dict[str, Any]]) -> str:
    if totals["zones_action"] == 0:
        return ("The field is uniformly healthy — apply your standard "
                f"{totals['base_n_kg_ha']:.0f} kg/ha nitrogen; no zone-specific "
                "action needed.")
    parts = [f"{totals['zones_action']} of {totals['zones_total']} zones "
             f"(~{totals['action_area_ha']:.1f} ha) need attention"]
    if scouting:
        parts.append(f"{len(scouting)} scouting point(s) marked on the map")
    if totals["extra_n_kg"] > 0:
        parts.append(f"a targeted top-dressing adds ≈{totals['extra_n_kg']:.0f} kg N "
                     "only where it's needed")
    return ". ".join(p[0].upper() + p[1:] for p in parts) + ". Scout before applying inputs to severe zones."


# --- exports ----------------------------------------------------------------

def to_geojson(pres: dict[str, Any]) -> dict[str, Any]:
    """A VR-prescription FeatureCollection: one polygon per zone with its N rate."""
    features = []
    for z in pres["zones"]:
        geom_ring = _zone_ring(pres["bbox"], z["row"], z["col"], pres["grid_size"])
        features.append({
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [geom_ring]},
            "properties": {
                "zone": f"{z['row'] + 1}-{z['col'] + 1}",
                "stress_level": z["stress_level"], "cause": z["cause"],
                "ndvi": z["ndvi"], "ndmi": z["ndmi"],
                "priority": z["priority"], "action": z["action"],
                "n_rate_kg_ha": z["n_rate_kg_ha"], "area_ha": z["area_ha"],
            },
        })
    return {
        "type": "FeatureCollection",
        "metadata": {
            "field_id": pres["field_id"], "crop": pres["crop"],
            "strategy": pres["strategy"], "product": "nitrogen",
            "unit": "kg/ha", "source": pres["data_source"],
        },
        "features": features,
    }


def _zone_ring(bbox: list[float], row: int, col: int, grid: int) -> list[list[float]]:
    min_lon, min_lat, max_lon, max_lat = bbox
    dlon = (max_lon - min_lon) / grid
    dlat = (max_lat - min_lat) / grid
    lon0 = min_lon + col * dlon
    lat_top = max_lat - row * dlat
    lat_bot = lat_top - dlat
    return [
        [lon0, lat_bot], [lon0 + dlon, lat_bot],
        [lon0 + dlon, lat_top], [lon0, lat_top], [lon0, lat_bot],
    ]


def to_csv(pres: dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "zone_row", "zone_col", "center_lat", "center_lon", "ndvi", "ndmi",
        "stress_level", "cause", "priority", "n_rate_kg_ha", "area_ha", "action",
    ])
    for z in pres["zones"]:
        writer.writerow([
            z["row"] + 1, z["col"] + 1, z["lat"], z["lon"], z["ndvi"], z["ndmi"],
            z["stress_level"], z["cause"], z["priority"], z["n_rate_kg_ha"],
            z["area_ha"], z["action"],
        ])
    return buf.getvalue()
