"""Satellite-driven crop advisory.

Turns a field's NDVI/NDWI history into stage-aware, crop-specific agronomic
recommendations. The pipeline is:

    NDVI curve ─► detect emergence ─► days-after-emergence (DAE)
              ─► map DAE to a phenological stage (per-crop calendar)
              ─► compare observed NDVI vs. the vigour expected at that stage
              ─► emit prioritised irrigation / nutrition / pest / harvest advice

This is decision-support built on optical vegetation indices, not a prescription.
It complements (does not replace) field scouting and local agronomy advice.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from ..schemas import AdvisoryItem, IndexPoint
from .analytics import compute_trend

# NDVI below this is treated as bare soil / pre-sowing / post-harvest.
_BARE_NDVI = 0.25
# Tolerance when comparing observed NDVI to the stage's expected value.
_VIGOR_TOL = 0.12

# --- Per-crop phenology calendars -------------------------------------------
# Each stage: name, `until` = upper bound in days-after-emergence (DAE),
# `ndvi` = typical mean NDVI at that stage, `water` = irrigation sensitivity.
# `n` = nitrogen top-dressing windows (dae, message).
# `pest` = scouting windows (from_dae, to_dae, message).

_GENERIC = {
    "cycle_days": 130,
    "stages": [
        {"name": "Early growth / establishment", "until": 30, "ndvi": 0.35, "water": "moderate"},
        {"name": "Active vegetative growth", "until": 70, "ndvi": 0.65, "water": "high"},
        {"name": "Reproductive / peak canopy", "until": 100, "ndvi": 0.75, "water": "high"},
        {"name": "Maturity / senescence", "until": 9999, "ndvi": 0.40, "water": "low"},
    ],
    "n": [(30, "nitrogen top-dressing during active vegetative growth")],
    "pest": [(30, 95, "scout regularly for pests and disease around peak canopy")],
}

_PROFILES: dict[str, dict[str, Any]] = {
    "wheat": {
        "cycle_days": 140,
        "stages": [
            {"name": "Germination & seedling", "until": 20, "ndvi": 0.30, "water": "moderate"},
            {"name": "Tillering", "until": 45, "ndvi": 0.55, "water": "high"},
            {"name": "Stem elongation / booting", "until": 70, "ndvi": 0.78, "water": "critical"},
            {"name": "Heading & flowering", "until": 95, "ndvi": 0.80, "water": "critical"},
            {"name": "Grain filling", "until": 120, "ndvi": 0.55, "water": "moderate"},
            {"name": "Maturity & harvest", "until": 9999, "ndvi": 0.30, "water": "low"},
        ],
        "n": [
            (21, "first nitrogen top-dressing at active tillering (crown-root stage)"),
            (45, "second nitrogen dose at stem elongation for grain yield"),
        ],
        "pest": [
            (25, 70, "watch for aphids and yellow/brown rust in cool, humid spells"),
            (70, 110, "scout for rust and armyworm through heading and grain fill"),
        ],
    },
    "rice": {
        "cycle_days": 135,
        "stages": [
            {"name": "Seedling / transplant recovery", "until": 25, "ndvi": 0.35, "water": "critical"},
            {"name": "Tillering", "until": 55, "ndvi": 0.60, "water": "critical"},
            {"name": "Panicle initiation / booting", "until": 85, "ndvi": 0.80, "water": "critical"},
            {"name": "Flowering", "until": 105, "ndvi": 0.78, "water": "critical"},
            {"name": "Grain filling / ripening", "until": 125, "ndvi": 0.55, "water": "moderate"},
            {"name": "Maturity & harvest", "until": 9999, "ndvi": 0.30, "water": "low"},
        ],
        "n": [
            (20, "basal + early nitrogen at active tillering"),
            (50, "nitrogen at panicle initiation — the key yield-forming dose"),
        ],
        "pest": [
            (20, 60, "scout for stem borer and leaf folder during tillering"),
            (60, 110, "watch for brown planthopper and blast/BLB in humid canopy"),
        ],
    },
    "cotton": {
        "cycle_days": 170,
        "stages": [
            {"name": "Emergence / seedling", "until": 25, "ndvi": 0.30, "water": "moderate"},
            {"name": "Squaring (vegetative)", "until": 65, "ndvi": 0.60, "water": "high"},
            {"name": "Flowering", "until": 110, "ndvi": 0.78, "water": "critical"},
            {"name": "Boll development", "until": 150, "ndvi": 0.70, "water": "high"},
            {"name": "Boll opening / maturity", "until": 9999, "ndvi": 0.40, "water": "low"},
        ],
        "n": [
            (30, "nitrogen at squaring to build the fruiting frame"),
            (65, "split nitrogen at peak flowering"),
        ],
        "pest": [
            (35, 130, "monitor for pink bollworm, whitefly and jassids — use pheromone traps"),
        ],
    },
    "maize": {
        "cycle_days": 110,
        "stages": [
            {"name": "Emergence (VE–V4)", "until": 20, "ndvi": 0.30, "water": "moderate"},
            {"name": "Vegetative (V4–V12)", "until": 45, "ndvi": 0.65, "water": "high"},
            {"name": "Tasseling & silking", "until": 70, "ndvi": 0.82, "water": "critical"},
            {"name": "Grain filling", "until": 95, "ndvi": 0.60, "water": "high"},
            {"name": "Maturity", "until": 9999, "ndvi": 0.35, "water": "low"},
        ],
        "n": [
            (20, "nitrogen top-dressing at knee-high (V6–V8)"),
            (45, "nitrogen before tasseling — most water/N sensitive stage"),
        ],
        "pest": [
            (15, 60, "scout for fall armyworm in the whorl — act early on egg masses"),
        ],
    },
    "soybean": {
        "cycle_days": 105,
        "stages": [
            {"name": "Emergence / seedling", "until": 20, "ndvi": 0.30, "water": "moderate"},
            {"name": "Vegetative", "until": 45, "ndvi": 0.65, "water": "high"},
            {"name": "Flowering (R1–R2)", "until": 70, "ndvi": 0.80, "water": "critical"},
            {"name": "Pod fill (R3–R6)", "until": 95, "ndvi": 0.65, "water": "critical"},
            {"name": "Maturity", "until": 9999, "ndvi": 0.35, "water": "low"},
        ],
        "n": [],  # legume — fixes its own N; flag if nodulation looks poor
        "pest": [
            (25, 85, "watch for girdle beetle, semilooper and rust in humid weather"),
        ],
    },
    "onion": {
        "cycle_days": 130,
        "stages": [
            {"name": "Establishment", "until": 30, "ndvi": 0.30, "water": "high"},
            {"name": "Vegetative / leaf growth", "until": 75, "ndvi": 0.60, "water": "high"},
            {"name": "Bulb development", "until": 110, "ndvi": 0.55, "water": "high"},
            {"name": "Bulb maturity / neck-fall", "until": 9999, "ndvi": 0.30, "water": "low"},
        ],
        "n": [
            (30, "nitrogen during leaf growth"),
            (60, "final nitrogen before bulbing — stop N once bulbs form"),
        ],
        "pest": [
            (25, 100, "scout for thrips and purple blotch; maintain gentle, even moisture"),
        ],
    },
    "sugarcane": {
        "cycle_days": 330,
        "stages": [
            {"name": "Germination", "until": 45, "ndvi": 0.30, "water": "high"},
            {"name": "Tillering", "until": 120, "ndvi": 0.60, "water": "high"},
            {"name": "Grand growth", "until": 270, "ndvi": 0.82, "water": "critical"},
            {"name": "Maturity / ripening", "until": 9999, "ndvi": 0.55, "water": "low"},
        ],
        "n": [
            (60, "nitrogen during tillering"),
            (120, "final nitrogen before grand-growth; then earth-up"),
        ],
        "pest": [
            (45, 250, "monitor for early-shoot / top borer and woolly aphid"),
        ],
    },
}
_PROFILES["unknown"] = _GENERIC


def _profile(crop: str) -> dict[str, Any]:
    return _PROFILES.get((crop or "").lower(), _GENERIC)


def _valid(series: list[IndexPoint]) -> list[IndexPoint]:
    # Reject both missing (None) and NaN (fully-masked bucket) readings.
    return [p for p in series if p.ndvi is not None and not math.isnan(p.ndvi)]


def _estimate_emergence(series: list[IndexPoint]) -> Optional[datetime]:
    """Emergence = the most recent green-up (NDVI crossing 0.3 while rising)."""
    pts = _valid(series)
    crossings: list[datetime] = []
    for i in range(1, len(pts)):
        if pts[i - 1].ndvi < 0.30 <= pts[i].ndvi:  # type: ignore[operator]
            crossings.append(datetime.strptime(pts[i].date, "%Y-%m-%d"))
    return crossings[-1] if crossings else None


# Typical days from sowing/planting to emergence, per crop. Used to convert a
# farmer-recorded sowing date into the emergence date the stage model expects.
_GERMINATION_DAYS = {
    "wheat": 7, "rice": 7, "cotton": 8, "maize": 6,
    "soybean": 6, "onion": 10, "sugarcane": 25, "unknown": 7,
}


def emergence_for(
    field: dict[str, Any], series: list[IndexPoint]
) -> tuple[Optional[datetime], str]:
    """Emergence date + where it came from.

    A farmer-recorded `sowing_date` is ground truth and beats the NDVI guess, so
    it wins when it is plausible. We fall back to the satellite estimate if it is
    missing, unparseable, in the future, or so old it belongs to a past season
    (otherwise a stale date would peg the crop at an impossible growth stage).
    """
    raw = (field.get("sowing_date") or "").strip()
    if raw:
        try:
            sown = datetime.strptime(raw, "%Y-%m-%d")
        except ValueError:
            sown = None
        if sown is not None:
            today = datetime.now(timezone.utc).replace(tzinfo=None)
            crop = (field.get("crop") or "unknown").lower()
            germ = _GERMINATION_DAYS.get(crop, 7)
            emergence = sown + timedelta(days=germ)
            cycle = _profile(crop)["cycle_days"]
            age = (today - emergence).days
            # Plausible: sown in the past, and still within ~one season of it.
            if sown <= today and age <= cycle + 90:
                return emergence, "sowing_date"
    return _estimate_emergence(series), "ndvi"


def _stage_for(profile: dict[str, Any], dae: int) -> dict[str, Any]:
    for stage in profile["stages"]:
        if dae <= stage["until"]:
            return stage
    return profile["stages"][-1]


def _vigor(observed: float, expected: float) -> str:
    diff = observed - expected
    if diff > _VIGOR_TOL:
        return "above"
    if diff < -_VIGOR_TOL:
        return "below"
    return "on_track"


def _water_advice(demand: str, vigor: str, trend: str) -> AdvisoryItem:
    stressed = vigor == "below" or trend == "declining"
    if demand in ("critical", "high") and stressed:
        return AdvisoryItem(
            category="irrigation", priority="high",
            title="Possible water stress — irrigate soon",
            detail=(
                "The crop is in a water-sensitive stage and its greenness is "
                "below par / declining. Check soil moisture and irrigate unless "
                "rain is expected. Water stress now directly costs yield."
            ),
        )
    if demand == "critical":
        return AdvisoryItem(
            category="irrigation", priority="medium",
            title="Keep moisture steady (critical stage)",
            detail="This is a peak water-demand stage. Maintain the irrigation "
                   "schedule and avoid any moisture deficit.",
        )
    if demand == "high":
        return AdvisoryItem(
            category="irrigation", priority="info",
            title="Maintain irrigation schedule",
            detail="Vigour is on track for a high-demand stage. Continue regular "
                   "irrigation and monitor after hot, dry spells.",
        )
    return AdvisoryItem(
        category="irrigation", priority="info",
        title="Low water demand — ease off irrigation",
        detail="Water need is low at this stage. Avoid over-irrigation, which "
               "can delay maturity and encourage disease.",
    )


def generate_advisory(
    field: dict[str, Any], series: list[IndexPoint], source: str
) -> dict[str, Any]:
    profile = _profile(field["crop"])
    pts = _valid(series)
    trend = compute_trend(series)
    items: list[AdvisoryItem] = []

    if not pts:
        return {
            "field_id": field["id"], "crop": field["crop"], "season": field["season"],
            "data_source": source, "growth_stage": "unknown",
            "days_after_emergence": None, "emergence_date": None,
            "emergence_source": "unknown",
            "seed_variety": field.get("seed_variety") or "",
            "sowing_date": field.get("sowing_date") or "",
            "expected_ndvi": None, "observed_ndvi": None, "vigor": "unknown",
            "summary": "No cloud-free imagery yet — cannot generate advice.",
            "items": [AdvisoryItem(
                category="general", priority="info",
                title="Waiting for a clear satellite pass",
                detail="Sentinel-2 revisits every ~5 days; cloud cover can delay a "
                       "usable image, especially during the monsoon.").model_dump()],
        }

    latest = pts[-1]
    emergence, emergence_source = emergence_for(field, series)
    today = datetime.now(timezone.utc).replace(tzinfo=None)

    # --- Bare / pre-sowing / post-harvest -----------------------------------
    if latest.ndvi < _BARE_NDVI:  # type: ignore[operator]
        items.append(AdvisoryItem(
            category="growth", priority="medium",
            title="Field reads as bare (no active crop)",
            detail="Crop greenness is at bare-soil level. If you have just sown, ensure good "
                   "moisture for germination. If this is post-harvest, plan residue "
                   "management and land preparation for the next season.",
        ))
        summary = "Field appears bare — pre-sowing or post-harvest. No standing crop detected."
        return _pack(field, source, "Fallow / pre-sowing or post-harvest",
                     None, emergence, None, latest.ndvi, "unknown", summary, items,
                     emergence_source)

    # --- Growth stage from DAE ----------------------------------------------
    dae: Optional[int] = None
    if emergence is not None:
        dae = max(0, (today - emergence).days)
        stage = _stage_for(profile, dae)
    else:
        # Green across the whole window — infer a mid/late stage from vigour.
        stage = _stage_for(profile, profile["stages"][1]["until"])
    expected = stage["ndvi"]
    vigor = _vigor(latest.ndvi, expected)  # type: ignore[arg-type]

    stage_line = stage["name"] + (f" (~{dae} days after emergence)" if dae is not None else "")
    items.append(AdvisoryItem(
        category="growth",
        priority="high" if vigor == "below" else "info",
        title=f"Growth stage: {stage['name']}",
        detail=(
            f"Estimated stage: {stage_line}. Observed greenness {latest.ndvi:.2f} vs. "
            f"~{expected:.2f} typical here → vigour is {vigor.replace('_', ' ')}. "
            + {
                "above": "Canopy is ahead of the curve — a healthy sign.",
                "on_track": "Canopy development is on track.",
                "below": "Canopy is thinner than expected — investigate the cause "
                         "(water, nutrients, pests, or a patchy stand).",
            }[vigor]
        ),
    ))

    # --- Irrigation ----------------------------------------------------------
    items.append(_water_advice(stage["water"], vigor, trend))

    # --- Nutrition (nitrogen top-dressing windows) --------------------------
    if dae is not None:
        for win_dae, msg in profile.get("n", []):
            if abs(dae - win_dae) <= 7:
                pr = "high" if vigor == "below" else "medium"
                items.append(AdvisoryItem(
                    category="nutrition", priority=pr,
                    title="Nitrogen top-dressing window is open",
                    detail=f"Around day {win_dae}: {msg}. "
                           + ("Low vigour suggests the crop will respond well — "
                              "apply and irrigate lightly to dissolve." if vigor == "below"
                              else "Apply per soil test and irrigate lightly after."),
                ))
                break
    if vigor == "below" and stage["water"] in ("high", "critical") and field["crop"] != "unknown":
        if not any(i.category == "nutrition" for i in items):
            items.append(AdvisoryItem(
                category="nutrition", priority="medium",
                title="Check for nutrient deficiency",
                detail="Below-expected greenness in a fast-growing stage can signal "
                       "nitrogen (or sulphur/zinc) deficiency. Inspect leaf colour and "
                       "consider a soil/tissue test before top-dressing.",
            ))

    # --- Pest & disease ------------------------------------------------------
    if dae is not None:
        for lo, hi, msg in profile.get("pest", []):
            if lo <= dae <= hi:
                items.append(AdvisoryItem(
                    category="pest_disease", priority="medium",
                    title="Pest & disease watch",
                    detail=f"At this stage: {msg}.",
                ))
                break
    # Sudden NDVI drop = possible pest outbreak, disease, lodging, or hail.
    if len(pts) >= 2 and (pts[-2].ndvi - latest.ndvi) > 0.15:  # type: ignore[operator]
        drop = pts[-2].ndvi - latest.ndvi  # type: ignore[operator]
        harvesting = dae is not None and dae >= profile["cycle_days"] - 15
        if not harvesting:
            items.append(AdvisoryItem(
                category="pest_disease", priority="high",
                title="Sudden greenness drop — scout the field now",
                detail=f"Greenness fell {drop:.2f} since the last check, unexpected for this "
                       "stage. Walk the field to rule out pest attack, disease, lodging, "
                       "waterlogging, or grazing/animal damage.",
            ))
    if field["season"] == "kharif" and stage["water"] in ("high", "critical"):
        items.append(AdvisoryItem(
            category="pest_disease", priority="info",
            title="Monsoon disease pressure",
            detail="Warm, humid Kharif conditions with a closed canopy favour fungal "
                   "and bacterial disease. Ensure drainage and scout leaf undersides.",
        ))

    # --- Harvest -------------------------------------------------------------
    if dae is not None and dae >= profile["cycle_days"] - 20:
        if trend == "declining" and latest.ndvi < expected + 0.05:
            items.append(AdvisoryItem(
                category="harvest", priority="medium",
                title="Approaching harvest",
                detail="The crop is near the end of its cycle and greenness is "
                       "declining as it matures. Plan harvest logistics and stop "
                       "irrigation at the right time to aid dry-down.",
            ))

    order = {"high": 0, "medium": 1, "info": 2}
    items.sort(key=lambda i: order[i.priority])
    summary = _summary(stage["name"], vigor, trend, items)
    return _pack(field, source, stage["name"], dae, emergence,
                 expected, latest.ndvi, vigor, summary, items, emergence_source)


def _summary(stage: str, vigor: str, trend: str, items: list[AdvisoryItem]) -> str:
    highs = [i for i in items if i.priority == "high"]
    lead = {
        "above": "Crop is vigorous and ahead of schedule.",
        "on_track": "Crop is developing normally.",
        "below": "Crop vigour is below par for this stage.",
        "unknown": "Crop status is uncertain.",
    }[vigor]
    tail = f" {len(highs)} priority action(s) flagged below." if highs else " No urgent action needed."
    return f"{stage}. {lead}{tail}"


def _pack(field, source, stage, dae, emergence, expected, observed, vigor, summary, items,
          emergence_source="ndvi"):
    return {
        "field_id": field["id"], "crop": field["crop"], "season": field["season"],
        "data_source": source, "growth_stage": stage,
        "days_after_emergence": dae,
        "emergence_date": emergence.strftime("%Y-%m-%d") if emergence else None,
        # "sowing_date" = derived from the farmer's recorded sowing date (exact);
        # "ndvi" = inferred from the satellite green-up curve (estimate).
        "emergence_source": emergence_source if emergence else "unknown",
        "seed_variety": field.get("seed_variety") or "",
        "sowing_date": field.get("sowing_date") or "",
        "expected_ndvi": round(expected, 2) if expected is not None else None,
        "observed_ndvi": round(observed, 2) if observed is not None else None,
        "vigor": vigor,
        "summary": summary,
        "items": [i.model_dump() for i in items],
    }
