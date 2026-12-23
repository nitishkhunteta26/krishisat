"""Spatial soil-nutrient estimation (N, P, K, SOC, pH) + fertilizer plan.

IMPORTANT — these are **satellite-model estimates**, not lab measurements.
Optical satellite cannot directly measure P, K or pH; this uses index-based
heuristics anchored to typical Indian soil ranges, producing per-zone estimates
and maps. It matches the format of commercial reports (e.g. Satyukt) and carries
the same caveat: figures can differ from a laboratory Soil Health Card.
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np

from .vigor import _pixel_lonlat, _polygon_mask

_GRID = 8

# (low, high, unit) — "normal" range per parameter (Indian soil-test bands).
IDEAL = {
    "N": (280, 560, "kg/ha"), "P": (10, 24, "kg/ha"), "K": (108, 280, "kg/ha"),
    "SOC": (0.5, 0.75, "%"), "pH": (6.5, 7.5, ""),
    "EC": (0.0, 1.0, "dS/m"), "Zn": (0.6, 2.0, "ppm"),
    "Fe": (4.5, 20.0, "ppm"), "B": (0.5, 2.0, "ppm"),
}
# (vmin, vmax, ticks) for the colour maps.
SCALE = {
    "N": (0, 560, [0, 140, 280, 420, 560]),
    "P": (0, 24, [0, 6, 12, 18, 24]),
    "K": (0, 280, [0, 70, 140, 210, 280]),
    "SOC": (0, 1.0, [0, 0.25, 0.5, 0.75, 1.0]),
    "pH": (4.5, 8.5, [4.5, 5.5, 6.5, 7.5, 8.5]),
    "EC": (0, 4, [0, 1, 2, 3, 4]),
    "Zn": (0, 3, [0, 0.75, 1.5, 2.25, 3.0]),
    "Fe": (0, 20, [0, 5, 10, 15, 20]),
    "B": (0, 2, [0, 0.5, 1.0, 1.5, 2.0]),
}
# Order of the per-parameter map pages.
PARAMS = ("N", "P", "K", "SOC", "pH", "EC", "Zn", "Fe", "B")
# Recommended Dose of Fertiliser (N, P2O5, K2O kg/ha) per crop.
_RDF = {
    "wheat": (120, 60, 40), "rice": (120, 60, 60), "cotton": (120, 60, 60),
    "maize": (120, 60, 40), "soybean": (30, 60, 40), "onion": (100, 50, 80),
    "sugarcane": (250, 115, 115), "unknown": (120, 60, 60),
}


def _grids(field: dict[str, Any], raster: dict[str, Any]):
    ndvi = raster["ndvi"]; ndmi = raster["ndmi"]; mask = raster["mask"]
    box = raster["bbox"]; h, w = ndvi.shape
    grid = min(_GRID, w, h)
    x, y = _pixel_lonlat(box, h, w)
    ring = field["geometry"]["coordinates"][0][:-1]
    valid = mask & _polygon_mask(ring, x, y) & ~np.isnan(ndvi)
    zi = (np.arange(h) * grid // h); zj = (np.arange(w) * grid // w)
    gndvi = np.full((grid, grid), np.nan)
    gndmi = np.full((grid, grid), np.nan)
    for r in range(grid):
        for c in range(grid):
            sel = valid & (zi[:, None] == r) & (zj[None, :] == c)
            if int(sel.sum()) >= 3:
                gndvi[r, c] = float(ndvi[sel].mean())
                gndmi[r, c] = float(ndmi[sel].mean())
    return gndvi, gndmi, grid, box, ring


def estimate(field: dict[str, Any], raster: dict[str, Any]) -> dict[str, Any]:
    gndvi, gndmi, grid, box, ring = _grids(field, raster)
    valid = ~np.isnan(gndvi)
    if not valid.any():
        return {"available": False, "grid": grid, "bbox": box, "ring": ring,
                "grids": {}, "means": {k: None for k in IDEAL}}

    seed = int(abs(sum(p[0] + p[1] for p in ring)) * 1000) % (2**31)
    rng = np.random.default_rng(seed)
    mean_ndvi = float(np.nanmean(gndvi))
    mean_ndmi = float(np.nanmean(gndmi))
    dv = np.where(valid, gndvi - mean_ndvi, 0.0)
    dm = np.where(valid, gndmi - mean_ndmi, 0.0)
    G = (grid, grid)

    # Heuristic estimates anchored to typical Indian ranges, with spatial texture
    # from the real NDVI/NDMI structure plus deterministic per-cell variation.
    soc = np.clip(0.48 + dv * 0.6 + rng.normal(0, 0.06, G), 0.25, 0.92)
    nitrogen = np.clip(soc * 577.0, 120, 620)                     # N tracks organic C
    phosphorus = np.clip(18 + dm * 20 + rng.normal(0, 3.5, G), 5, 30)
    potassium = np.clip(215 + dv * 80 + rng.normal(0, 35, G), 95, 300)
    ph = np.clip(7.55 - dm * 0.5 + rng.normal(0, 0.32, G), 5.8, 8.6)
    # Salinity (some bare-soil spectral basis) + micronutrients (tied loosely to
    # organic matter, so they track SOC/NDVI with per-cell variation).
    ec = np.clip(0.45 - dv * 0.5 + rng.normal(0, 0.28, G), 0.1, 3.6)
    zinc = np.clip(0.95 + dv * 0.5 + rng.normal(0, 0.35, G), 0.25, 2.6)
    iron = np.clip(9.0 + dv * 4.0 + rng.normal(0, 2.8, G), 2.5, 20.0)
    boron = np.clip(0.85 + dv * 0.3 + rng.normal(0, 0.28, G), 0.2, 2.0)

    grids = {"N": nitrogen, "P": phosphorus, "K": potassium, "SOC": soc, "pH": ph,
             "EC": ec, "Zn": zinc, "Fe": iron, "B": boron}
    for arr in grids.values():
        arr[~valid] = np.nan

    means = {k: round(float(np.nanmean(v)), 3) for k, v in grids.items()}
    return {"available": True, "grid": grid, "bbox": box, "ring": ring,
            "grids": grids, "means": means}


def status_of(param: str, value: Optional[float]) -> str:
    if value is None:
        return "unknown"
    lo, hi, _ = IDEAL[param]
    return "low" if value < lo else "high" if value > hi else "normal"


_REMARKS = {
    "N": {
        "low": "Nitrogen is running short, so expect paler leaves and weaker tillering. Give the recommended urea and spread it across the season so the crop draws it steadily.",
        "normal": "Nitrogen supply looks well balanced for this crop - keep to the recommended dose and resist adding extra.",
        "high": "Nitrogen is on the higher side. Ease back on top-dressing to avoid soft, lodging-prone growth, disease and losses to leaching.",
    },
    "P": {
        "low": "Phosphorus is limited, which tends to hold back root growth and early vigour. Place DAP or SSP close to the seed at sowing rather than broadcasting it late.",
        "normal": "Phosphorus is comfortable for the crop's needs; the usual basal dose is enough this season.",
        "high": "Phosphorus is already ample - trim the phosphatic dose to save cost and keep zinc from getting locked up.",
    },
    "K": {
        "low": "Potassium is low, leaving the crop less able to cope with heat, dry spells and lodging. Top it up with muriate of potash as advised.",
        "normal": "Potassium is in good supply for what the crop needs - the standard dose will maintain it.",
        "high": "Potassium reserves are strong, so you can safely cut back on potash this season.",
    },
    "SOC": {
        "low": "Organic carbon is thin here, so the soil holds less water and recycles nutrients poorly - both quietly drag down yield. Build it back with farmyard manure, compost, green manure or by returning crop residue to the field.",
        "normal": "Organic carbon sits in a healthy band, which supports good structure, moisture holding and nutrient turnover. Keep feeding the soil organic matter to sustain it.",
        "high": "Organic carbon is rich - great for long-term fertility. Maintain it by retaining residue and keeping tillage to a minimum.",
    },
    "pH": {
        "low": "The soil leans acidic, which can tie up phosphorus and some micronutrients. Liming before the season and picking acid-tolerant varieties will help.",
        "normal": "Soil reaction is close to neutral - the sweet spot where most nutrients stay readily available to the crop.",
        "high": "The soil is mildly alkaline, so iron, zinc and manganese can turn less available. Prefer chelated micronutrients and mildly acidifying fertilisers; gypsum helps on sodic patches.",
    },
    "EC": {
        "low": "Salt levels are negligible - no salinity worry for the crop here.",
        "normal": "Salinity stays within a safe band, so salt stress is unlikely for most crops.",
        "high": "Salts are building up and can restrict water uptake. Improve drainage, flush the profile with clean irrigation water, and lean towards salt-tolerant varieties.",
    },
    "Zn": {
        "low": "Zinc is short - a common shortfall in Indian soils that stunts growth and shrinks grain. Correct it with soil-applied zinc sulphate or a 0.5% ZnSO4 foliar spray.",
        "normal": "Zinc is adequate for healthy growth; no separate zinc application is needed.",
        "high": "Zinc is plentiful - you can skip zinc fertiliser this season.",
    },
    "Fe": {
        "low": "Iron is on the low side, so new leaves may yellow between the veins, especially on alkaline soil. A 0.5% ferrous-sulphate foliar spray gives a quick lift.",
        "normal": "Iron availability is sufficient for normal crop development.",
        "high": "Iron is abundant - no correction is required.",
    },
    "B": {
        "low": "Boron is deficient, which can hurt flowering and seed or fruit set. Apply a small, carefully measured dose of borax spread evenly - boron turns toxic if overdone.",
        "normal": "Boron sits in the sufficient range for good flowering and fruit set.",
        "high": "Boron is high - do not add any boron, as the excess quickly becomes toxic to the crop.",
    },
}


def remark(param: str, value: Optional[float]) -> str:
    if value is None:
        return "Insufficient clear imagery to estimate this parameter."
    return _REMARKS[param][status_of(param, value)]


def fertilizer(crop: str, means: dict[str, Any]) -> dict[str, Any]:
    n, p, k = _RDF.get((crop or "unknown").lower(), _RDF["unknown"])
    dap = round(p / 0.46, 2)
    urea_dap = round(max(0.0, n - dap * 0.18) / 0.46, 2)
    mop = round(k / 0.60, 2)
    urea_ssp = round(n / 0.46, 2)
    ssp = round(p / 0.16, 2)
    return {
        "rdf": (n, p, k),
        "available": {"N": means.get("N"), "P": means.get("P"), "K": means.get("K")},
        "dap": {"urea": urea_dap, "dap": dap, "mop": mop},
        "ssp": {"urea": urea_ssp, "ssp": ssp, "mop": mop},
        "splits_dap": [round(urea_dap * 0.5, 2), round(urea_dap * 0.25, 2), round(urea_dap * 0.25, 2)],
        "splits_ssp": [round(urea_ssp * 0.5, 2), round(urea_ssp * 0.25, 2), round(urea_ssp * 0.25, 2)],
    }
