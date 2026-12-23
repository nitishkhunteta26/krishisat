"""Aggregate every per-field analysis into ONE response for the mobile app.

The web portal loads a field by firing ~15 endpoints in parallel. A phone
shouldn't: each request is a round-trip, a TLS handshake and a battery hit. This
service runs the same analyses server-side and returns them in a single payload,
so the app makes one call per field (and can ask for a subset with `sections=`).

Efficiency: the shared satellite inputs (NDVI series, zonal raster, radar series,
5-year series) are fetched **once** and threaded into the pure analysis
functions, instead of each section re-fetching. The response-cache we added means
a warm field returns in well under a second.

Robustness: each section is isolated — if one analysis fails, its slot carries an
`{"error": ...}` and the rest of the bundle still returns, so one flaky external
API can't blank the whole screen.
"""

from __future__ import annotations

import asyncio
from typing import Any, Iterable, Optional

from .. import database as db
from ..config import get_settings
from .advisory import generate_advisory
from .analytics import build_alerts, classify_ndvi, compute_trend
from .irrigation import build as build_irrigation
from .market import market_report
from .vigor import analyze as analyze_vigor
from .weather import get_weather
from .yield_est import build as build_yield
from . import cropdetect, credit, damage, history, pestrisk, radar, tasks
from . import prescription as rx
from . import scouting as sc

# Section -> which shared satellite inputs it needs.
_NEEDS = {
    "report": {"series"},
    "crop_detection": {"series"},
    "advisory": {"series"},
    "vigor": {"raster", "series"},
    "prescription": {"raster", "series"},
    "radar": {"radar", "series"},
    "damage": {"series", "radar", "raster"},
    "pest_risk": {"series"},
    "yield": {"series"},
    "irrigation": {"series"},
    "history": {"series5y"},
    "credit": {"series5y"},
    "weather": set(),
    "market": set(),
    "scouting": set(),
    "tasks": set(),          # derived: needs no satellite input directly...
}
ALL_SECTIONS = list(_NEEDS.keys())

# ...but "tasks" is computed FROM these other sections, so requesting it pulls
# them in as inputs (they're returned only if the caller also asked for them).
_TASK_INPUTS = {"report", "advisory", "weather", "irrigation",
                "pest_risk", "vigor", "damage", "market", "scouting"}


def parse_sections(raw: Optional[str]) -> list[str]:
    if not raw:
        return list(ALL_SECTIONS)
    wanted = {s.strip() for s in raw.split(",") if s.strip()}
    return [s for s in ALL_SECTIONS if s in wanted] or list(ALL_SECTIONS)


def _health(field: dict[str, Any], series, source: str) -> dict[str, Any]:
    valid = [p for p in series if p.ndvi is not None and p.ndvi == p.ndvi]
    latest = valid[-1] if valid else None
    trend = compute_trend(series)
    return {
        "field_id": field["id"], "field_name": field["name"], "crop": field["crop"],
        "data_source": source,
        "latest_ndvi": latest.ndvi if latest else None,
        "latest_date": latest.date if latest else None,
        "trend": trend, "status": classify_ndvi(latest.ndvi if latest else None),
        "alerts": build_alerts(series, trend),
        "series": [p.model_dump() for p in series],
    }


async def build_bundle(sentinel, field: dict[str, Any], sections: Iterable[str],
                       years: int = 5) -> dict[str, Any]:
    requested = set(sections)
    # "tasks" is derived from other sections — compute those as inputs even if the
    # caller didn't ask for them (they're filtered back out before returning).
    want = requested | (_TASK_INPUTS if "tasks" in requested else set())
    geom = field["geometry"]
    source = sentinel.source
    crop = (field["crop"] or "unknown").lower()

    # --- 1. shared satellite inputs, fetched once, concurrently -------------
    need = set().union(*(_NEEDS[s] for s in want)) if want else set()
    jobs: dict[str, Any] = {}
    if "series" in need:
        jobs["series"] = sentinel.timeseries(geom)
    if "raster" in need:
        jobs["raster"] = sentinel.zonal_raster(geom)
    if "radar" in need:
        jobs["radar"] = sentinel.radar_series(geom)
    if "series5y" in need:
        jobs["series5y"] = sentinel.timeseries(geom, days=years * 365)
    fetched = dict(zip(jobs.keys(), await asyncio.gather(*jobs.values(),
                                                         return_exceptions=True)))

    def got(key):
        v = fetched.get(key)
        return None if isinstance(v, Exception) else v

    series, raster = got("series"), got("raster")
    radar_series, series5y = got("radar"), got("series5y")
    scouting = db.list_scout(field["id"])

    # vigor is shared by vigor/prescription/damage
    vigor = None
    if raster is not None and (want & {"vigor", "prescription", "damage"}):
        try:
            vigor = analyze_vigor(field, raster, series or [], source)
        except Exception as exc:  # noqa: BLE001
            vigor = {"error": str(exc)}

    out: dict[str, Any] = {}

    def run(name, fn):
        if name not in want:
            return
        try:
            out[name] = fn()
        except Exception as exc:  # noqa: BLE001
            out[name] = {"error": str(exc)}

    # --- 2. pure / CPU-bound sections --------------------------------------
    run("report", lambda: _health(field, series or [], source))
    run("advisory", lambda: generate_advisory(field, series or [], source))
    run("crop_detection", lambda: cropdetect.detect(field, series or [], source))
    run("vigor", lambda: vigor)
    run("prescription", lambda: rx.build(field, vigor or {}))
    run("radar", lambda: radar.analyze(field, radar_series or [], series or [], source))
    run("scouting", lambda: [sc.serialize(o) for o in scouting])

    if want & {"history", "credit"}:
        hist = history.build(field, series5y or [], source, years)
        run("history", lambda: hist)
        run("credit", lambda: credit.assess(
            field, hist, damage.count_events(series5y or [], crop), source))
    run("damage", lambda: damage.assess(
        field, series or [], radar_series or [], vigor or {}, source))

    # --- 3. sections that do their own external I/O (concurrent) -----------
    async def _pest():
        return await pestrisk.build(field, series or [], source, scouting)

    async def _yield():
        peers = [f for f in db.list_fields()
                 if f["id"] != field["id"] and (f["crop"] or "").lower() == crop][:6]
        pser = await asyncio.gather(*[sentinel.timeseries(p["geometry"]) for p in peers]) \
            if peers else []
        return build_yield(field, series or [], source, list(zip(peers, pser)))

    coros: dict[str, Any] = {}
    if "weather" in want:
        coros["weather"] = get_weather(field)
    if "irrigation" in want:
        coros["irrigation"] = build_irrigation(field, series or [], source, "loam", "surface", None)
    if "market" in want:
        coros["market"] = market_report(field)
    if "pest_risk" in want:
        coros["pest_risk"] = _pest()
    if "yield" in want:
        coros["yield"] = _yield()

    if coros:
        results = await asyncio.gather(*coros.values(), return_exceptions=True)
        for name, res in zip(coros.keys(), results):
            out[name] = {"error": str(res)} if isinstance(res, Exception) else res

    # --- 4. derived: tasks, built from the sections computed above ----------
    if "tasks" in requested:
        try:
            out["tasks"] = await tasks.generate(field, out, source)
        except Exception as exc:  # noqa: BLE001
            out["tasks"] = {"error": str(exc)}

    # Return only what the caller asked for (task inputs were computed silently).
    emit = {k: v for k, v in out.items() if k in requested}
    return {
        "field": {k: field.get(k) for k in
                  ("id", "name", "crop", "season", "geometry", "area_ha", "owner",
                   "notes", "phone", "seed_variety", "sowing_date", "device_id",
                   "created_at")},   # fcm_token intentionally excluded (write-only)
        "data_source": source,
        "isBeta": get_settings().is_beta,
        "sections_returned": [s for s in ALL_SECTIONS if s in emit],
        **emit,
    }


async def build_summary(sentinel, user_id: Optional[int] = None) -> list[dict[str, Any]]:
    """Lightweight field list + latest health, for the app's home screen."""
    fields = db.list_fields(user_id)
    if not fields:
        return []
    all_series = await asyncio.gather(
        *[sentinel.timeseries(f["geometry"]) for f in fields],
        return_exceptions=True,
    )
    rows = []
    for f, series in zip(fields, all_series):
        series = [] if isinstance(series, Exception) else series
        valid = [p for p in series if p.ndvi is not None and p.ndvi == p.ndvi]
        latest = valid[-1] if valid else None
        rows.append({
            "id": f["id"], "name": f["name"], "crop": f["crop"], "season": f["season"],
            "area_ha": f["area_ha"], "owner": f["owner"],
            "seed_variety": f.get("seed_variety", ""),
            "sowing_date": f.get("sowing_date", ""),
            "latest_ndvi": latest.ndvi if latest else None,
            "latest_date": latest.date if latest else None,
            "status": classify_ndvi(latest.ndvi if latest else None),
            "trend": compute_trend(series),
        })
    return rows
