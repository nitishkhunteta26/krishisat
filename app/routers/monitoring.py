"""Crop-health monitoring endpoints (NDVI time series, reports, imagery)."""

import asyncio
import json
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response, status

from .. import database as db
from ..schemas import (
    Advisory, CreditReport, CropDetection, DamageReport, FieldHistory, HealthReport,
    IrrigationSchedule, MarketReport, PestRisk, Prescription, RadarReport,
    TasksReport, VigorMap, WeatherReport, YieldReport,
)
from ..services.advisory import generate_advisory
from ..services.analytics import build_alerts, classify_ndvi, compute_trend
from ..services import credit, cropdetect, damage, history
from ..services import nutrients, report_pdf, soil_maps
from ..services.geo import centroid
from ..services.auth import normalize_phone
from ..services.irrigation import build as build_irrigation
from ..services.market import market_report
from ..services import pestrisk
from ..services import prescription as rx
from ..services import radar
from ..services.sentinel import SentinelService
from ..services.vigor import analyze as analyze_vigor
from ..services.weather import get_weather
from ..services.yield_est import build as build_yield

from ..services import bundle as bundle_svc

router = APIRouter(prefix="/api", tags=["monitoring"])


def _pdf_lang(field_id: int) -> str:
    """The language of the farmer who owns this field (PDFs carry no ?lang)."""
    from ..services import i18n
    try:
        return i18n.normalize(db.get_field_language(field_id))
    except Exception:  # noqa: BLE001 — never fail a report over this
        return i18n.DEFAULT_LANG


_sentinel = SentinelService()


@router.get("/fields-summary")
async def fields_summary(
    phone: Optional[str] = Query(
        None, description="A farmer's mobile number — returns their fields. "
        "Omit for the public/demo fields."),
) -> list[dict]:
    """All fields with their latest health — one call for the app's home screen."""
    user_id = None
    if phone:
        norm = normalize_phone(phone)
        user = db.get_user_by_phone(norm) if norm else None
        if not user:
            return []
        user_id = user["id"]
    return await bundle_svc.build_summary(_sentinel, user_id)


@router.get("/fields/{field_id}/bundle")
async def field_bundle(
    field_id: int,
    sections: Optional[str] = Query(
        None, description="Comma list to fetch a subset, e.g. "
        "'report,weather,advisory'. Omit for everything."),
    years: int = Query(5, ge=2, le=10),
) -> dict:
    """Every analysis for a field in one payload (mobile app). See
    `GET /api/mobile-sections` for the section list."""
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    return await bundle_svc.build_bundle(
        _sentinel, field, bundle_svc.parse_sections(sections), years)


@router.get("/mobile-sections")
async def mobile_sections() -> dict:
    return {"sections": bundle_svc.ALL_SECTIONS}


@router.get("/fields/{field_id}/tasks", response_model=TasksReport)
async def field_tasks(field_id: int) -> TasksReport:
    """Actionable tasks for the farmer ("what to do now"), derived from the
    field's current analyses + scouting observations, with tasks the farmer has
    already ticked off suppressed, and optionally polished by an AI model."""
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    bundle = await bundle_svc.build_bundle(
        _sentinel, field, ["tasks"], years=5)
    return TasksReport(**bundle["tasks"])


@router.post("/fields/{field_id}/tasks/{task_id}/complete")
async def complete_task(field_id: int, task_id: str) -> dict:
    """Mark a task done. It won't be re-suggested for a while (see
    tasks_suppress_hours). Idempotent."""
    if not db.get_field(field_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    db.complete_task(field_id, task_id)
    return {"field_id": field_id, "task_id": task_id, "done": True}


@router.delete("/fields/{field_id}/tasks/{task_id}/complete")
async def uncomplete_task(field_id: int, task_id: str) -> dict:
    """Un-mark a completed task (it becomes active again if still relevant)."""
    if not db.get_field(field_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    db.uncomplete_task(field_id, task_id)
    return {"field_id": field_id, "task_id": task_id, "done": False}


@router.get("/status")
async def status_check() -> dict:
    return {
        "data_source": _sentinel.source,
        "live_mode": _sentinel.source == "copernicus",
        "field_count": db.count_fields(),
    }


@router.get("/fields/{field_id}/report", response_model=HealthReport)
async def field_report(field_id: int) -> HealthReport:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")

    series = await _sentinel.timeseries(field["geometry"])
    valid = [p for p in series if p.ndvi is not None and p.ndvi == p.ndvi]
    latest = valid[-1] if valid else None
    trend = compute_trend(series)

    return HealthReport(
        field_id=field["id"],
        field_name=field["name"],
        crop=field["crop"],
        data_source=_sentinel.source,  # type: ignore[arg-type]
        latest_ndvi=latest.ndvi if latest else None,
        latest_date=latest.date if latest else None,
        trend=trend,  # type: ignore[arg-type]
        status=classify_ndvi(latest.ndvi if latest else None),  # type: ignore[arg-type]
        alerts=build_alerts(series, trend),
        series=series,
    )


@router.get("/fields/{field_id}/advisory", response_model=Advisory)
async def field_advisory(field_id: int) -> Advisory:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")

    series = await _sentinel.timeseries(field["geometry"])
    data = generate_advisory(field, series, _sentinel.source)
    return Advisory(**data)


@router.get("/fields/{field_id}/vigor-map", response_model=VigorMap)
async def field_vigor_map(field_id: int) -> VigorMap:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")

    # Time series (for growth trend) + per-pixel raster (for spatial stress).
    series = await _sentinel.timeseries(field["geometry"])
    raster = await _sentinel.zonal_raster(field["geometry"])
    data = analyze_vigor(field, raster, series, _sentinel.source)
    return VigorMap(**data)


@router.get("/fields/{field_id}/weather", response_model=WeatherReport)
async def field_weather(field_id: int) -> WeatherReport:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    data = await get_weather(field)
    return WeatherReport(**data)


@router.get("/fields/{field_id}/report.pdf")
async def field_report_pdf(field_id: int) -> Response:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")

    geom = field["geometry"]
    series = await _sentinel.timeseries(geom)
    raster = await _sentinel.zonal_raster(geom)
    source = _sentinel.source

    advisory = generate_advisory(field, series, source)
    cropdet = cropdetect.detect(field, series, source)
    valid = [p for p in series if p.ndvi is not None and p.ndvi == p.ndvi]
    latest = valid[-1] if valid else None
    health = {
        "latest_ndvi": latest.ndvi if latest else None,
        "latest_date": latest.date if latest else None,
        "status": classify_ndvi(latest.ndvi if latest else None),
        "trend": compute_trend(series),
    }

    # Spatial nutrient estimates + per-nutrient maps + fertilizer plan.
    est = nutrients.estimate(field, raster)
    maps = soil_maps.render_all(est, latest.date if latest else "", nutrients.SCALE) \
        if est["available"] else {}
    fert = nutrients.fertilizer(field["crop"] or "unknown", est["means"])

    pdf_bytes = await report_pdf.render_localized(
        report_pdf.build, field, {
            "source": source, "centroid": centroid(geom), "health": health,
            "advisory": advisory, "cropdet": cropdet,
            "nutrients": est, "maps": maps, "fert": fert,
        }, _pdf_lang(field_id))
    safe = "".join(c if c.isalnum() else "_" for c in field["name"])[:40] or "field"
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="soil_health_{safe}.pdf"'},
    )


async def _damage_ctx(field_id: int):
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    geom = field["geometry"]
    series = await _sentinel.timeseries(geom)
    raster, radar_series = await asyncio.gather(
        _sentinel.zonal_raster(geom), _sentinel.radar_series(geom),
    )
    vigor = analyze_vigor(field, raster, series, _sentinel.source)
    dmg = damage.assess(field, series, radar_series, vigor, _sentinel.source)
    return field, series, raster, vigor, dmg


@router.get("/fields/{field_id}/damage", response_model=DamageReport)
async def field_damage(field_id: int) -> DamageReport:
    _f, _s, _r, _v, dmg = await _damage_ctx(field_id)
    return DamageReport(**dmg)


@router.get("/fields/{field_id}/claim.pdf")
async def field_claim_pdf(field_id: int) -> Response:
    """Crop Damage Assessment Report — evidence pack for a PMFBY / insurer claim."""
    field, series, raster, vigor, dmg = await _damage_ctx(field_id)

    timeline = soil_maps.render_timeline(series, dmg.get("event"))
    damage_map = None
    if dmg.get("detected"):
        est = nutrients.estimate(field, raster)  # gives the in-field NDVI grid
        if est["available"]:
            gndvi, _gndmi, _g, box, ring = nutrients._grids(field, raster)
            damage_map = soil_maps.render(
                "Current crop canopy (NDVI)", dmg["event"]["date"], gndvi, box, ring,
                0.0, 1.0, [0, 0.25, 0.5, 0.75, 1.0])

    pdf_bytes = await report_pdf.render_localized(
        report_pdf.build_claim, field, {
            "damage": dmg, "centroid": centroid(field["geometry"]),
            "timeline": timeline, "damage_map": damage_map,
        }, _pdf_lang(field_id))
    safe = "".join(c if c.isalnum() else "_" for c in field["name"])[:40] or "field"
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="damage_claim_{safe}.pdf"'},
    )


async def _credit_ctx(field_id: int, years: int):
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    series = await _sentinel.timeseries(field["geometry"], days=years * 365)
    hist = history.build(field, series, _sentinel.source, years)
    events = damage.count_events(series, (field["crop"] or "unknown").lower())
    cred = credit.assess(field, hist, events, _sentinel.source)
    return field, hist, cred


@router.get("/fields/{field_id}/credit", response_model=CreditReport)
async def field_credit(field_id: int, years: int = Query(5, ge=2, le=10)) -> CreditReport:
    """Satellite-derived land productivity / credit-readiness (NOT a credit score)."""
    _f, _h, cred = await _credit_ctx(field_id, years)
    return CreditReport(**cred)


@router.get("/fields/{field_id}/credit.pdf")
async def field_credit_pdf(field_id: int, years: int = Query(5, ge=2, le=10)) -> Response:
    field, hist, cred = await _credit_ctx(field_id, years)
    pdf_bytes = await report_pdf.render_localized(
        report_pdf.build_credit, field, {
            "credit": cred, "history": hist, "centroid": centroid(field["geometry"]),
        }, _pdf_lang(field_id))
    safe = "".join(c if c.isalnum() else "_" for c in field["name"])[:40] or "field"
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="farm_credit_{safe}.pdf"'},
    )


@router.get("/fields/{field_id}/history", response_model=FieldHistory)
async def field_history(
    field_id: int,
    years: int = Query(5, ge=1, le=10),
) -> FieldHistory:
    """Multi-year season archive (Sentinel-2 goes back to 2015)."""
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    series = await _sentinel.timeseries(field["geometry"], days=years * 365)
    return FieldHistory(**history.build(field, series, _sentinel.source, years))


@router.get("/fields/{field_id}/detect-crop", response_model=CropDetection)
async def field_detect_crop(field_id: int) -> CropDetection:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    series = await _sentinel.timeseries(field["geometry"])
    return CropDetection(**cropdetect.detect(field, series, _sentinel.source))


@router.get("/fields/{field_id}/radar", response_model=RadarReport)
async def field_radar(field_id: int) -> RadarReport:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    ndvi = await _sentinel.timeseries(field["geometry"])
    series = await _sentinel.radar_series(field["geometry"])
    data = radar.analyze(field, series, ndvi, _sentinel.source)
    return RadarReport(**data)


@router.get("/fields/{field_id}/pest-risk", response_model=PestRisk)
async def field_pest_risk(field_id: int) -> PestRisk:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    series = await _sentinel.timeseries(field["geometry"])
    scouting = db.list_scout(field_id)
    data = await pestrisk.build(field, series, _sentinel.source, scouting)
    return PestRisk(**data)


@router.get("/fields/{field_id}/irrigation", response_model=IrrigationSchedule)
async def field_irrigation(
    field_id: int,
    soil: str = Query("loam"),
    method: str = Query("surface"),
    deplete: Optional[float] = Query(None, ge=0, le=100),
) -> IrrigationSchedule:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    series = await _sentinel.timeseries(field["geometry"])
    data = await build_irrigation(field, series, _sentinel.source, soil, method, deplete)
    return IrrigationSchedule(**data)


async def _prescription_for(field_id: int) -> dict:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    series = await _sentinel.timeseries(field["geometry"])
    raster = await _sentinel.zonal_raster(field["geometry"])
    vigor = analyze_vigor(field, raster, series, _sentinel.source)
    return rx.build(field, vigor)


@router.get("/fields/{field_id}/prescription", response_model=Prescription)
async def field_prescription(field_id: int) -> Prescription:
    return Prescription(**await _prescription_for(field_id))


@router.get("/fields/{field_id}/prescription.geojson")
async def field_prescription_geojson(field_id: int) -> Response:
    pres = await _prescription_for(field_id)
    body = json.dumps(rx.to_geojson(pres), indent=2)
    return Response(
        content=body, media_type="application/geo+json",
        headers={"Content-Disposition":
                 f'attachment; filename="prescription_field{field_id}.geojson"'},
    )


@router.get("/fields/{field_id}/prescription.csv")
async def field_prescription_csv(field_id: int) -> Response:
    pres = await _prescription_for(field_id)
    return Response(
        content=rx.to_csv(pres), media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="prescription_field{field_id}.csv"'},
    )


@router.get("/fields/{field_id}/yield", response_model=YieldReport)
async def field_yield(field_id: int) -> YieldReport:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")

    # Same-crop peers (capped) for benchmarking — fetch all series concurrently.
    peers = [f for f in db.list_fields()
             if f["id"] != field_id and (f["crop"] or "").lower() == (field["crop"] or "").lower()][:6]
    series_all = await asyncio.gather(
        _sentinel.timeseries(field["geometry"]),
        *[_sentinel.timeseries(p["geometry"]) for p in peers],
    )
    field_series, peer_series = series_all[0], series_all[1:]
    data = build_yield(field, field_series, _sentinel.source, list(zip(peers, peer_series)))
    return YieldReport(**data)


@router.get("/fields/{field_id}/market", response_model=MarketReport)
async def field_market(field_id: int) -> MarketReport:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    data = await market_report(field)
    return MarketReport(**data)


@router.get("/fields/{field_id}/ndvi-image")
async def field_ndvi_image(field_id: int) -> Response:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")

    png = await _sentinel.ndvi_image(field["geometry"])
    if png is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "NDVI imagery is only available in live (Copernicus) mode.",
        )
    return Response(content=png, media_type="image/png")
