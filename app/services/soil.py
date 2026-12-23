"""Satellite-derived soil-health indicators for the report.

Grounded in what optical + radar data can actually support:

* **Soil moisture** — from the FAO water-balance depletion, canopy NDMI and
  radar VV. (Good confidence.)
* **Nitrogen status (indication)** — canopy vigour vs. what's expected for the
  crop's stage; low greenness on a growing crop hints at N deficiency.
  (Indicative — chlorophyll ≈ N link.)
* **Organic-matter (productivity proxy)** — a coarse band from season-long
  greenness. (Rough estimate only.)
* **Spatial variability** — the stress-zone fraction / canopy uniformity, which
  reveals soil-driven management zones. (Good confidence.)

Phosphorus, potassium, pH, EC and micronutrients are **not** remotely sensible
and are reported as "lab test required" — pointing to the govt Soil Health Card.
"""

from __future__ import annotations

from typing import Any, Optional


def _band(v: float, cuts: list[tuple[float, str]]) -> str:
    for thresh, label in cuts:
        if v >= thresh:
            return label
    return cuts[-1][1]


def compute(field: dict[str, Any], vigor: dict[str, Any], radar: dict[str, Any],
            irrigation: dict[str, Any], advisory: dict[str, Any]) -> dict[str, Any]:
    # --- soil moisture ------------------------------------------------------
    depl = None
    if irrigation.get("available") and irrigation.get("current"):
        depl = irrigation["current"].get("depletion_pct")
    ndmi = (vigor.get("moisture") or {}).get("mean_ndmi")
    if depl is not None:
        if depl < 30:
            moisture = ("Adequate", f"~{depl:.0f}% of available water used")
        elif depl < 55:
            moisture = ("Moderate", f"~{depl:.0f}% depleted — monitor")
        else:
            moisture = ("Low / dry", f"~{depl:.0f}% depleted — irrigation due")
    elif ndmi is not None:
        moisture = (("Adequate" if ndmi >= 0.15 else "Low"), f"NDMI {ndmi:.2f}")
    else:
        moisture = ("Unknown", "no clear data")

    # --- nitrogen indication (from canopy vigour) ---------------------------
    vig = advisory.get("vigor", "unknown")
    n_map = {
        "above": ("Good", "canopy greener than expected — nitrogen sufficient"),
        "on_track": ("Adequate", "canopy vigour on track for the growth stage"),
        "below": ("Possibly deficient", "canopy below par — consider a nitrogen top-dressing "
                  "and confirm with a leaf-colour chart / soil test"),
        "unknown": ("Unknown", "insufficient canopy to assess"),
    }
    n_status = n_map.get(vig, n_map["unknown"])

    # --- organic-matter productivity proxy ----------------------------------
    mean_ndvi = (vigor.get("vigor") or {}).get("mean_ndvi")
    if mean_ndvi is not None and mean_ndvi >= 0.2:
        om_band = _band(mean_ndvi, [(0.6, "High"), (0.4, "Medium"), (0.0, "Low")])
        om = (om_band, f"from season greenness (mean {mean_ndvi:.2f}) — indicative only")
    else:
        om = ("Unknown", "needs a vegetated season / bare-soil scene")

    # --- spatial variability ------------------------------------------------
    stressed = vigor.get("stressed_fraction", 0.0)
    uniformity = (vigor.get("vigor") or {}).get("uniformity")
    hotspots = vigor.get("hotspots") or []
    if stressed >= 5:
        loc = f" ({hotspots[0].replace(' part of the field', '')})" if hotspots else ""
        variability = (f"~{stressed:.0f}% underperforms{loc}",
                       "manage these zones separately (variable-rate inputs)")
    else:
        variability = ("Field is fairly uniform", "no strong soil-driven zones detected")

    return {
        "moisture": {"status": moisture[0], "detail": moisture[1]},
        "nitrogen": {"status": n_status[0], "detail": n_status[1]},
        "organic_matter": {"status": om[0], "detail": om[1]},
        "variability": {"status": variability[0], "detail": variability[1]},
        "uniformity_pct": uniformity,
        "lab_required": ["Phosphorus (P)", "Potassium (K)", "Soil pH",
                         "Electrical conductivity (EC)", "Micronutrients (Zn, Fe, B)"],
    }
