"""Pydantic request/response models."""

from datetime import date
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

def _is_beta() -> bool:
    from .config import get_settings
    return get_settings().is_beta


Season = Literal["kharif", "rabi", "zaid", "perennial"]


class GeoPolygon(BaseModel):
    """Minimal GeoJSON Polygon."""

    type: Literal["Polygon"] = "Polygon"
    coordinates: list[list[list[float]]]


def _clean_sowing_date(v: Optional[str]) -> Optional[str]:
    """Accept '' / None (unknown) or a 'YYYY-MM-DD' calendar date."""
    if v is None:
        return None
    v = v.strip()
    if not v:
        return ""
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError:
        raise ValueError("sowing_date must be a date in YYYY-MM-DD format")


class FieldCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    crop: str = "unknown"
    season: Season = "kharif"
    geometry: GeoPolygon
    owner: str = ""
    notes: str = ""
    # Farmer's mobile number (unverified). When set, the field is tagged to that
    # number so the app can list a farmer's own fields. Leave blank for a
    # public/demo field. Accepts a 10-digit Indian or 11-15 digit intl number.
    phone: str = ""
    seed_variety: str = Field("", max_length=120)   # e.g. "PBW 343"
    sowing_date: str = ""                           # "YYYY-MM-DD" ('' = unknown)
    # Mobile app: the device that owns this field, for push notifications.
    # device_id is an opaque app-install id; fcm_token is WRITE-ONLY (accepted
    # here, never returned) because it can be used to push to that phone.
    device_id: str = Field("", max_length=200)
    fcm_token: str = Field("", max_length=4096)
    # Override the farmland check. The check can be wrong on genuinely unusual
    # plots (newly reclaimed land, net-houses, year-round bare orchards), and a
    # farmer must never be permanently locked out of registering their own field.
    allow_non_farmland: bool = False

    _v_sowing = field_validator("sowing_date")(_clean_sowing_date)


class FieldUpdate(BaseModel):
    name: Optional[str] = None
    crop: Optional[str] = None
    season: Optional[Season] = None
    owner: Optional[str] = None
    notes: Optional[str] = None
    seed_variety: Optional[str] = Field(None, max_length=120)
    sowing_date: Optional[str] = None
    # Refresh the push target when FCM rotates the token or the app reinstalls.
    device_id: Optional[str] = Field(None, max_length=200)
    fcm_token: Optional[str] = Field(None, max_length=4096)

    _v_sowing = field_validator("sowing_date")(_clean_sowing_date)


class FieldOut(BaseModel):
    id: int
    name: str
    crop: str
    season: str
    geometry: dict[str, Any]
    area_ha: float
    owner: str
    notes: str
    phone: Optional[str] = None      # owner's mobile number (None for demo fields)
    seed_variety: str = ""           # seed / cultivar name ('' = not recorded)
    sowing_date: str = ""            # "YYYY-MM-DD" ('' = not recorded)
    device_id: str = ""              # app-install id ('' = not recorded)
    # NOTE: fcm_token is deliberately absent — it is write-only (see FieldCreate).
    created_at: str
    # Beta flag for the mobile app (same value as the bundle's; IS_BETA setting).
    isBeta: bool = Field(default_factory=lambda: _is_beta())


class IndexPoint(BaseModel):
    date: str
    ndvi: Optional[float] = None      # greenness (saturates in dense canopy)
    ndwi: Optional[float] = None      # surface water
    ndre: Optional[float] = None      # red-edge: N status, doesn't saturate
    savi: Optional[float] = None      # soil-adjusted (sparse/early canopy)
    evi: Optional[float] = None       # enhanced (high biomass)
    cloud_cover: Optional[float] = None


class AdvisoryItem(BaseModel):
    category: Literal[
        "irrigation", "nutrition", "pest_disease", "growth", "harvest", "general"
    ]
    priority: Literal["high", "medium", "info"]
    title: str
    detail: str


class Advisory(BaseModel):
    field_id: int
    crop: str
    season: str
    data_source: Literal["copernicus", "demo"]
    growth_stage: str
    days_after_emergence: Optional[int]
    emergence_date: Optional[str]
    # Where emergence came from: the farmer's recorded sowing date (exact) or
    # the satellite green-up curve (estimated).
    emergence_source: Literal["sowing_date", "ndvi", "unknown"] = "unknown"
    seed_variety: str = ""
    sowing_date: str = ""
    expected_ndvi: Optional[float]
    observed_ndvi: Optional[float]
    vigor: Literal["above", "on_track", "below", "unknown"]
    summary: str
    items: list[AdvisoryItem]


class VigorStat(BaseModel):
    score: float
    mean_ndvi: Optional[float]
    uniformity: float
    rating: str


class MoistureStat(BaseModel):
    mean_ndmi: Optional[float]
    status: str
    stress_fraction: float
    rating: str


class GrowthStat(BaseModel):
    trend: str
    rate_per_week: Optional[float]
    direction: str


class Zone(BaseModel):
    row: int
    col: int
    geometry: dict[str, Any]
    ndvi: Optional[float]
    ndmi: Optional[float]
    stress_level: Literal["none", "mild", "moderate", "severe", "no_data"]
    cause: str


class VigorMap(BaseModel):
    field_id: int
    data_source: Literal["copernicus", "demo"]
    grid_size: int
    bbox: list[float]
    vigor: VigorStat
    moisture: MoistureStat
    growth: GrowthStat
    zones: list[Zone]
    stressed_fraction: float
    hotspots: list[str]
    summary: str


class WeatherCurrent(BaseModel):
    time: str
    temp_c: float
    humidity: int
    wind_kph: float
    precip_mm: float
    icon: str
    description: str


class WeatherDay(BaseModel):
    date: str
    tmax: float
    tmin: float
    rain_mm: float
    rain_prob: Optional[int]
    et0: Optional[float]
    wind_max: Optional[float]
    icon: str
    description: str


class WaterBalance(BaseModel):
    crop_kc: float
    etc_mm: float
    rain_mm: float
    rain_forecast_mm: float
    net_need_mm: float
    status: Literal["surplus", "adequate", "deficit"]
    recommendation: str


class SprayWindow(BaseModel):
    found: bool
    start: Optional[str]
    end: Optional[str]
    detail: str


class DiseaseRisk(BaseModel):
    level: Literal["low", "moderate", "high"]
    detail: str


class GDD(BaseModel):
    base_temp: float
    accumulated_7d: float
    detail: str


class WeatherAlert(BaseModel):
    type: str
    severity: Literal["info", "watch", "warning"]
    title: str
    detail: str


class WeatherReport(BaseModel):
    field_id: int
    available: bool
    lat: float
    lon: float
    timezone: str
    current: Optional[WeatherCurrent]
    forecast: list[WeatherDay]
    water_balance: Optional[WaterBalance]
    spray_window: Optional[SprayWindow]
    disease_risk: Optional[DiseaseRisk]
    gdd: Optional[GDD]
    alerts: list[WeatherAlert]
    summary: str


class MandiPrice(BaseModel):
    market: str
    state: str
    district: str
    variety: str
    min_price: float          # ₹ per quintal
    max_price: float
    modal_price: float
    date: str


class PriceStats(BaseModel):
    modal_avg: Optional[float]
    modal_min: Optional[float]
    modal_max: Optional[float]
    best_market: Optional[str]
    latest_date: Optional[str]
    count: int


class CropEconomics(BaseModel):
    yield_qtl_ha: float
    cost_ha: float
    msp: Optional[float]       # Minimum Support Price / FRP, ₹ per quintal


class ProfitEstimate(BaseModel):
    price_used: float
    revenue: float
    cost: float
    profit: float
    profit_per_ha: float
    profit_per_acre: float
    breakeven_price: float
    roi_pct: float
    vs_msp: Optional[str]


class MarketReport(BaseModel):
    field_id: int
    crop: str
    commodity: Optional[str]
    area_ha: float
    area_acre: float
    data_source: Literal["agmarknet", "demo"]
    state: Optional[str]
    prices: list[MandiPrice]
    price_stats: PriceStats
    economics: CropEconomics
    profit: ProfitEstimate
    summary: str


class SeasonMetrics(BaseModel):
    peak_ndvi: Optional[float]
    peak_date: Optional[str]
    green_days: int
    integral: float            # cumulative greenness (NDVI·days)
    valid_points: int
    captured_peak: bool
    in_season: bool


class YieldEstimate(BaseModel):
    yield_qtl_ha: float
    yield_qtl_acre: float
    total_qtl: float
    total_tonnes: float
    attainment_pct: float      # % of the crop's attainable potential
    range_low_qtl_ha: float
    range_high_qtl_ha: float
    confidence: Literal["none", "low", "medium", "high"]
    note: str


class PeerBenchmark(BaseModel):
    count: int
    rank: Optional[int]
    percentile: Optional[float]
    peer_avg_qtl_ha: Optional[float]


class YieldBenchmark(BaseModel):
    regional_avg_qtl_ha: float
    vs_regional_pct: Optional[float]
    potential_qtl_ha: float
    yield_gap_qtl_ha: float
    peers: PeerBenchmark


class YieldReport(BaseModel):
    field_id: int
    crop: str
    area_ha: float
    area_acre: float
    data_source: Literal["copernicus", "demo"]
    metrics: SeasonMetrics
    estimate: YieldEstimate
    benchmark: YieldBenchmark
    revenue_potential: Optional[float]
    summary: str


class ZoneAction(BaseModel):
    row: int
    col: int
    lat: float
    lon: float
    ndvi: Optional[float]
    ndmi: Optional[float]
    stress_level: str
    cause: str
    priority: Literal["none", "low", "medium", "high"]
    action: str
    n_rate_kg_ha: float
    area_ha: float


class ScoutPoint(BaseModel):
    n: int
    lat: float
    lon: float
    stress_level: str
    cause: str
    action: str


class PrescriptionTotals(BaseModel):
    base_n_kg_ha: float
    standard_n_kg: float
    prescribed_n_kg: float
    extra_n_kg: float
    area_ha: float
    action_area_ha: float
    zones_total: int
    zones_action: int


class Prescription(BaseModel):
    field_id: int
    crop: str
    data_source: Literal["copernicus", "demo"]
    grid_size: int
    bbox: list[float]
    strategy: str
    totals: PrescriptionTotals
    scouting: list[ScoutPoint]
    zones: list[ZoneAction]
    summary: str
    downloads: dict[str, str]


class IrrigationParams(BaseModel):
    soil: str
    awc_mm_m: float
    method: str
    efficiency: float
    depletion_fraction: float
    root_depth_m: float
    kc_today: float
    taw_mm: float
    raw_mm: float


class IrrigationCurrent(BaseModel):
    deficit_mm: float
    depletion_pct: float
    raw_used_pct: float
    status: Literal["well_watered", "adequate", "due_soon", "irrigate_now"]
    ndvi_today: Optional[float]
    etc_today_mm: float
    daily_demand_m3: float


class NextIrrigation(BaseModel):
    date: str
    days_from_now: int
    net_mm: float
    gross_mm: float
    volume_m3: float


class IrrigationDay(BaseModel):
    date: str
    et0: float
    etc_mm: float
    rain_mm: float
    deficit_mm: float
    irrigate: bool
    net_mm: float


class IrrigationSchedule(BaseModel):
    field_id: int
    crop: str
    area_ha: float
    available: bool
    data_source: Literal["copernicus", "demo"]
    params: Optional[IrrigationParams]
    current: Optional[IrrigationCurrent]
    next_irrigation: Optional[NextIrrigation]
    schedule: list[IrrigationDay]
    interval_days: Optional[float]
    summary: str
    assumptions: str


ScoutCategory = Literal[
    "pest", "disease", "weed", "water", "nutrient", "damage", "healthy", "other"
]


class ScoutObs(BaseModel):
    id: int
    field_id: int
    lat: float
    lon: float
    category: str
    severity: str
    note: str
    photo: str
    has_photo: bool
    source: str
    created_at: str


class ChemicalOption(BaseModel):
    product: str                     # active ingredient + formulation, e.g. "Propiconazole 25% EC"
    dose: str                        # per acre, e.g. "200 ml/acre"
    water: str                       # spray volume, e.g. "200 L/acre"
    phi_days: Optional[int] = None   # pre-harvest interval (days)
    note: str = ""


class Treatment(BaseModel):
    threshold: str                   # the ETL — confirm by scouting BEFORE spraying
    cultural: list[str]              # non-chemical practices (try these first)
    biological: list[str]            # bio-control / botanicals
    chemical: list[ChemicalOption]   # registered chemicals, last resort
    avoid: Optional[str] = None      # what NOT to use (resurgence / resistance)
    disclaimer: str


class ThreatRisk(BaseModel):
    key: str
    name: str
    type: Literal["pest", "disease"]
    icon: str
    risk_level: Literal["low", "moderate", "high", "severe"]
    score: float
    drivers: list[str]
    favorable_days: list[str]
    action: str
    treatment: Optional[Treatment] = None


class PestRisk(BaseModel):
    field_id: int
    crop: str
    data_source: Literal["copernicus", "demo"]
    available: bool
    dae: Optional[int]
    ndvi_status: str
    overall_level: Literal["low", "moderate", "high", "severe"]
    threats: list[ThreatRisk]
    summary: str
    assumptions: str


class RadarPoint(BaseModel):
    date: str
    vv_db: Optional[float] = None
    vh_db: Optional[float] = None
    rvi: Optional[float] = None


class FloodStatus(BaseModel):
    detected: bool
    detail: str


class SoilMoisture(BaseModel):
    trend: Literal["wetter", "drier", "stable"]
    detail: str


class RadarReport(BaseModel):
    field_id: int
    data_source: Literal["copernicus", "demo"]
    available: bool
    series: list[RadarPoint]
    latest: Optional[RadarPoint]
    rvi_status: str
    flood: Optional[FloodStatus]
    soil_moisture: Optional[SoilMoisture]
    cloud_gap_fill: int
    summary: str
    note: str


class CropCandidate(BaseModel):
    crop: str
    score: float
    confidence: Literal["low", "medium", "high"]
    reasons: list[str]


class CropDetection(BaseModel):
    field_id: int
    current_crop: str
    data_source: Literal["copernicus", "demo"]
    available: bool
    peak_ndvi: Optional[float]
    peak_date: Optional[str]
    season_inferred: str
    green_days: int
    valid_points: int
    best: Optional[str]
    best_confidence: Literal["low", "medium", "high", "none"]
    candidates: list[CropCandidate]
    summary: str


class SeasonRecord(BaseModel):
    label: str
    season: str
    start: str
    peak_date: str
    end: str
    peak_ndvi: float
    duration_days: int
    green_days: int
    integral: float
    yield_qtl_ha: float
    ongoing: bool


class FieldHistory(BaseModel):
    field_id: int
    crop: str
    data_source: Literal["copernicus", "demo"]
    years: int
    points: int
    seasons: list[SeasonRecord]
    seasons_found: int
    avg_yield_qtl_ha: Optional[float]
    avg_peak_ndvi: Optional[float]
    regional_avg_qtl_ha: float
    best: Optional[str]
    best_yield: Optional[float]
    worst: Optional[str]
    worst_yield: Optional[float]
    current_vs_avg_pct: Optional[float]
    summary: str


class DamageEvent(BaseModel):
    date: str
    type: str
    severity: Literal["minor", "moderate", "severe"]
    ndvi_before: float
    ndvi_after: float
    ndvi_drop: float
    date_before: str
    affected_pct: float
    affected_ha: float
    flood_detected: bool
    flood_vv_db: Optional[float]


class DamageReport(BaseModel):
    field_id: int
    crop: str
    data_source: Literal["copernicus", "demo"]
    area_ha: float
    detected: bool
    event: Optional[DamageEvent]
    evidence: list[str]
    summary: str


class CreditComponent(BaseModel):
    name: str
    weight: int
    score: float
    detail: str


class CreditReport(BaseModel):
    field_id: int
    crop: str
    data_source: Literal["copernicus", "demo"]
    area_ha: float
    years_analysed: int
    seasons_analysed: int
    available: bool
    score: float
    grade: str
    grade_label: str
    components: list[CreditComponent]
    avg_yield_qtl_ha: Optional[float]
    yield_vs_regional_pct: Optional[float]
    cropping_intensity: Optional[float]
    damage_events: int
    sof_per_ha: float
    crop_loan_value: float
    kcc_entitlement: float
    summary: str


TaskCategory = Literal[
    "irrigation", "nutrition", "pest_disease", "weather",
    "scouting", "harvest", "market", "general"
]


class Task(BaseModel):
    id: str                                   # stable slug (used to mark "done")
    title: str                                # short imperative
    detail: str                               # why + how, 1-2 sentences
    category: TaskCategory
    priority: Literal["high", "medium", "low"]
    due: str                                  # human timing, e.g. "Today", "This week"
    source: str                               # analysis that triggered it
    done: bool = False                        # farmer marked it complete


class TasksReport(BaseModel):
    field_id: int
    crop: str
    data_source: Literal["copernicus", "demo"]
    generated_by: Literal["huggingface", "rules"]
    model: Optional[str]
    generated_at: str
    summary: str
    tasks: list[Task]


class DailyTasksReport(BaseModel):
    """One field's actionable list for a single calendar day (task_date).

    Generated once per day and cached with daily_cache_ttl; task_id slugs are
    stable so completion is scoped to (field_id, task_id, task_date).
    """

    field_id: int
    task_date: str                       # 'YYYY-MM-DD' — rolls over at midnight
    summary: str
    generated_by: Literal["huggingface", "rules"]
    model: Optional[str]
    tasks: list[Task]


class SendDailyRequest(BaseModel):
    field_id: int                        # field-scoped for MVP


class HealthReport(BaseModel):
    field_id: int
    field_name: str
    crop: str
    data_source: Literal["copernicus", "demo"]
    latest_ndvi: Optional[float]
    latest_date: Optional[str]
    trend: Literal["improving", "stable", "declining", "unknown"]
    status: Literal["excellent", "healthy", "moderate", "stressed", "bare", "unknown"]
    alerts: list[str]
    series: list[IndexPoint]
