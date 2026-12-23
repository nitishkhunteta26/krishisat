# 🌾 KrishiSat — Sentinel-2 Crop Monitoring for Indian Farms

A web app for monitoring the health of farm fields across India using **free
Sentinel-2 satellite data** from the **Copernicus Data Space Ecosystem**.

Draw a field boundary on the map, and KrishiSat pulls the vegetation-index
history for that plot, classifies crop health, spots trends, and raises alerts —
tuned for India's Kharif / Rabi / Zaid cropping calendar.

![mode badge](https://img.shields.io/badge/data-Sentinel--2-2e7d32) ![python](https://img.shields.io/badge/python-3.10%2B-blue)

---

## What it does

- **Field mapping** — trace farm boundaries on a satellite basemap; area is
  auto-computed in hectares.
- **Crop detection** — infers the likely crop from the NDVI phenology signature
  (season, peak magnitude, peak timing, cycle length), ranked with confidence and
  reasons; one click applies the detected crop to a field (great for fields
  created as "unknown").
- **NDVI & NDWI time series** — vegetation greenness and water/moisture index
  over the last ~6 months, per field.
- **Health assessment** — each field is classified (`excellent → healthy →
  moderate → stressed → bare`) from its latest cloud-free NDVI.
- **Satellite-driven crop advisory** — estimates the growth stage from the NDVI
  curve, compares observed vigour against what's expected for that stage, and
  issues prioritised, crop-specific advice on **irrigation, nutrition (N timing),
  pest/disease watch, and harvest timing** — per India's Kharif/Rabi calendar.
- **Vigour, moisture stress & stress zones** — analyses a per-pixel NDVI/NDMI
  raster of the field to score **crop vigour** (0–100) and canopy uniformity,
  estimate **moisture stress** from the SWIR-based NDMI, track the **growth
  rate** (NDVI/week), and — crucially — map **where** stress sits inside the
  field as a colour-graded zone overlay, with the stressed-area % and hotspot
  location (e.g. "north-eastern part").
- **Weather & agro-met** — a 7-day forecast (free Open-Meteo, no key) turned into
  action: an **irrigation water-balance** (crop ET vs. rainfall), the next good
  **spraying window** (rain-free, low-wind), a **disease-risk** proxy (warm +
  humid leaf-wetness), **Growing Degree Days**, and heavy-rain / heat / frost /
  wind / dry-spell **alerts**. Fills the gap when clouds hide the satellite.
- **Irrigation scheduler (soil-water balance)** — a FAO-56 root-zone balance that
  tracks the soil-water **deficit** day by day (Kc driven by satellite NDVI, ET₀ &
  rain from Open-Meteo) and tells you **when** to irrigate next and **how much**
  (mm + m³). Interactive by **soil type** and **irrigation method**, with a 7-day
  schedule and a manual soil-moisture override.
- **Mandi prices & profit calculator** — live **Agmarknet** market prices
  (data.gov.in) for the field's crop, with an interactive **profit calculator**:
  edit yield / price / cost and see net profit, ₹/acre, break-even price, ROI and
  an **MSP** comparison update live. Auto-detects the field's state for local
  markets.
- **Yield estimation & benchmarking** — estimates harvest from the seasonal NDVI
  curve (peak canopy + green duration) as a share of the crop's attainable
  potential, with a confidence rating and range. Benchmarks the field against the
  **regional average**, the **yield gap** to potential, and **peer fields** of the
  same crop in the app — plus a revenue-potential figure.
- **Action plan & prescription export** — turns the stress zones into a
  **cause-aware action per zone** (moisture zones get irrigation, not blind
  fertiliser), **GPS scouting waypoints** (numbered pins on the map) for the worst
  spots, and a **variable-rate nitrogen prescription** downloadable as **GeoJSON**
  (for GIS / VR machinery) and **CSV**.
- **Field scouting log** — closes the loop: walk the field, log geo-tagged
  ground-truth observations (pest / disease / water / …) with severity, a note and
  a **photo**, optionally pinned to the exact flagged zone. Observations appear as
  category-coloured pins on the map and build a per-field diary over time.
- **Pest & disease early warning** — predictive per-crop threat models that fuse
  agro-met infection rules (leaf-wetness / temperature / humidity over the
  forecast), **growth-stage susceptibility**, the **NDVI anomaly**, and **recent
  scouting confirmations** into a risk level per threat, with the driving factors,
  forecast favourable days, and a preventive action.
- **Soil Health Report (PDF)** — one-click 11-page report with per-parameter
  **field maps** (N, P, K, organic carbon, pH, EC, and micronutrients Zn / Fe / B)
  rendered with colour bars, value tables (estimate + ideal range + remarks), and
  a **fertilizer recommendation** (NPK dose → Urea:DAP:MOP / Urea:SSP:MOP with
  split-application schedule). These are **satellite-model estimates** (P/K/pH and
  micronutrients aren't directly sensible) — carried with a clear lab-test
  disclaimer and Soil Health Card link.
- **Trend detection & alerts** — flags declining vigour, sudden drops (harvest /
  flooding / damage), bare soil, and cloudy-scene unreliability.
- **Sentinel-1 radar (all-weather)** — C-band SAR that **sees through cloud**,
  day or night, so monitoring continues through the monsoon when optical NDVI is
  blocked. Gives VV/VH backscatter + an **RVI** greenness proxy, **flood /
  waterlogging** detection (low VV = standing water), a soil-moisture trend, and a
  count of radar passes that filled cloudy optical gaps.
- **Multi-year season archive** — Sentinel-2 has imaged every field since 2015. The
  archive segments the record into discrete growing seasons (sown -> peak ->
  harvest) with per-season yield, giving year-over-year comparison and a best /
  weakest season.
- **Red-edge & soil-adjusted indices (NDRE / SAVI / EVI)** — NDVI *saturates* in
  dense canopy, exactly when nitrogen calls matter. **NDRE** (red-edge) keeps
  responding; **SAVI** corrects for bare soil early in the season. Toggle any
  index on the chart.
- **Damage assessment & insurance claim report (PMFBY)** — detects a sudden NDVI
  collapse, cross-checks Sentinel-1 radar for standing water, quantifies the
  affected area, and generates a **claim-evidence PDF**. Harvest is explicitly
  excluded, so ripening is never mistaken for damage.
- **Farm credit-readiness (KCC support)** — scores the *land* from its multi-year
  satellite record: productivity vs the regional benchmark, year-to-year
  **consistency**, **cropping intensity**, trend, and crop-loss history — plus the
  indicative **KCC Scale-of-Finance entitlement** and a bank-ready PDF. It is
  **not a credit score**: it holds no financial data (no repayment history, income
  or CIBIL) and never decides a sanction — it is evidence about the field to
  accompany an application.
- **Cloud masking** — uses the Sentinel-2 Scene Classification Layer (SCL) to
  drop cloud, shadow, and snow pixels.
- **Live NDVI map thumbnails** — colour-ramped NDVI imagery per field (live mode).

## Demo mode vs. live mode

The app runs **immediately with no account** using a synthetic seasonal NDVI
model (a realistic two-season crop-calendar curve, cloudier during the monsoon).
Add free Copernicus credentials to switch to **real Sentinel-2 imagery** — no
code changes needed.

---

## Quick start

```bash
# 1. (optional) create a virtual environment
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

# 2. install dependencies
pip install -r requirements.txt

# 3. run
python run.py
```

Then open **http://127.0.0.1:8000**. Four sample fields (Punjab wheat, Nashik
onion, Guntur cotton, Thanjavur paddy) are seeded on first launch.

## Enabling real Sentinel-2 data

1. Register (free): <https://dataspace.copernicus.eu/>
2. Create an **OAuth client**:
   <https://shapps.dataspace.copernicus.eu/dashboard/#/account/settings>
3. Copy `.env.example` to `.env` and paste in your credentials:

   ```bash
   cp .env.example .env
   ```
   ```dotenv
   CDSE_CLIENT_ID=your-client-id
   CDSE_CLIENT_SECRET=your-client-secret
   ```
4. Restart the app — the badge in the header switches to **LIVE · Copernicus
   Sentinel-2** and every field now uses genuine satellite observations.

---

## How it works

```
                 ┌──────────────────────────────────────────┐
   Browser  ◄──► │  FastAPI  (app/)                          │
   Leaflet map   │   ├─ routers/fields.py     field CRUD      │
   Chart.js      │   ├─ routers/monitoring.py reports+imagery │
                 │   └─ services/                             │
                 │        ├─ sentinel.py  ── Copernicus OAuth │──► Sentinel Hub
                 │        │                   Statistical API │     (Statistics
                 │        │                   Process API     │      + Process)
                 │        ├─ indices/analytics NDVI health    │
                 │        └─ geo.py  polygon area / bbox       │
                 │   SQLite (data/crops.db)  field storage     │
                 └──────────────────────────────────────────┘
```

### Vegetation indices

| Index | Formula | Tells you |
|-------|---------|-----------|
| **NDVI** | (B08 − B04) / (B08 + B04) | canopy greenness / biomass / vigour |
| **NDWI** | (B03 − B08) / (B03 + B08) | vegetation & surface water content |
| **NDMI** | (B08 − B11) / (B08 + B11) | canopy water content / moisture stress |

NDVI is aggregated as the **mean over the field polygon** for every Sentinel-2
pass in the window, after masking clouds via SCL.

### NDVI health bands

| NDVI | Class | Typical meaning |
|------|-------|-----------------|
| ≥ 0.70 | excellent | dense, vigorous canopy (peak vegetative stage) |
| 0.50–0.70 | healthy | actively growing crop |
| 0.30–0.50 | moderate | partial canopy / early or late season |
| 0.15–0.30 | stressed | sparse crop, possible water/nutrient stress |
| < 0.15 | bare | bare soil, water, or no crop |

### How the Sentinel-1 radar works

Radar backscatter is queried from the same Copernicus deployment (Sentinel-1 GRD,
IW mode, dual VV+VH, terrain-corrected γ⁰) via the Statistical API. From the VV/VH
power the app derives, per pass:

| Signal | Basis |
|--------|-------|
| **RVI** = 4·VH/(VV+VH) | volume scattering from the canopy → an all-weather greenness proxy |
| **Flood / waterlogging** | open water is specular → very low VV; a sharp VV drop (< −16 dB, > 3 dB below the recent baseline) flags standing water |
| **Soil-moisture trend** | VV rises with surface wetness (most reliable on bare / sparse fields) |
| **Cloud-gap fill** | radar passes on dates the optical NDVI had no clear scene |

Because C-band SAR is unaffected by cloud and works day or night, the radar panel
keeps reporting through the monsoon — in testing it delivered 7 recent passes that
covered dates where Sentinel-2 was fully clouded. Values fall back to a synthetic
series (including occasional monsoon waterlogging events) when no CDSE key is set.

### How the Soil Health Report works

The **⬇ Soil health report (PDF)** button (sidebar) builds a multi-page PDF:
a field/crop-health page, one page per nutrient, and a fertilizer page.

* **Spatial estimates** (`nutrients.py`) — the field's zonal NDVI/NDMI raster is
  reduced to an 8x8 grid, and each cell is mapped to N, P, K, SOC and pH using
  index heuristics anchored to typical Indian soil bands (e.g. N approx SOC x 577;
  P/K/pH from index deviations + deterministic per-cell variation).
* **Maps** (`soil_maps.py`) — matplotlib renders each grid clipped to the field
  polygon with a red->blue colour bar, matching the commercial-report look.
* **Fertilizer** — the crop's Recommended Dose (N-P2O5-K2O) is converted to
  product mixes: DAP = P2O5/0.46, Urea = (N - 0.18*DAP)/0.46, MOP = K2O/0.60
  (and an SSP variant), with urea split 50/25/25% at sowing / 45 d / 60 d.

> These NPK/pH/SOC figures are **satellite-model estimates**, not lab
> measurements — optical satellite cannot directly sense P, K or pH. The report
> carries a clear disclaimer and points to a free **Soil Health Card**
> (soilhealth.dac.gov.in). Best generated when the field is bare / sparsely
> vegetated.

### How crop detection works

Each crop has a phenology fingerprint in the NDVI series. From the field's series
(`cropdetect.py`) the app extracts the **peak NDVI**, its **day-of-year**, the
inferred **season**, and the **green-season length**, then scores every crop
signature:

```
score = 0.40·timing + 0.32·peak-magnitude + 0.13·season + 0.15·cycle-length
```

Timing (a circular day-of-year match) separates Kharif from Rabi; peak magnitude
separates e.g. wheat (~0.82) from onion (~0.64) within the same season. Candidates
are ranked with a confidence from data quality **and** how cleanly the top choice
separates from the rest. Because the ~6-month window can hold the *previous*
season's crop, a peak older than ~75 days is flagged as possibly last season's —
a newly-sown crop may not have developed enough to detect. It's a suggestion:
Kharif cereals (rice/maize/soybean) overlap, and a confident call needs a full,
mostly cloud-free season.

### How the crop advisory works

```
NDVI curve ─► detect emergence (green-up crossing NDVI ≈ 0.3)
          ─► days-after-emergence (DAE)
          ─► map DAE to a phenological stage (per-crop calendar)
          ─► compare observed NDVI vs. vigour expected at that stage
          ─► emit prioritised irrigation / nutrition / pest / harvest advice
```

Each crop (`wheat, rice, cotton, maize, soybean, onion, sugarcane`, plus a
generic fallback) has a stage calendar in `app/services/advisory.py` defining,
per stage, the typical NDVI, irrigation sensitivity, nitrogen top-dressing
windows, and pest-scouting windows. The engine also raises high-priority alerts
on a sudden NDVI drop (pest/disease/lodging) and flags below-expected vigour as
possible water or nutrient stress.

> ⚠️ This is **decision-support** from optical vegetation indices, not a
> prescription — always pair it with field scouting and local agronomy advice.

### How vigour & stress zones work

```
Process API ─► NDVI + NDMI raster over the field bbox (one 8-bit PNG)
            ─► decode (Pillow/numpy) ─► clip to the field polygon
            ─► vigour score, canopy uniformity, moisture stress
            ─► split into an 8×8 grid ─► classify each zone none→severe
            ─► locate hotspots + stressed-area %  ─► map overlay
```

* **Vigour** — 0–100 from mean in-field NDVI, plus a uniformity score from the
  NDVI spread (a patchy field scores lower even if the average is fine).
* **Moisture stress** — from mean **NDMI**: `≥0.30` well watered · `0.15–0.30`
  adequate · `0.00–0.15` mild stress · `<0` moisture stress.
* **Growth** — trend (improving / stable / declining) and NDVI change per week
  from a least-squares fit over recent passes.
* **Stress zones** — each grid cell is scored against the field's healthy
  baseline (75th-percentile NDVI); low NDMI adds a moisture-stress cause. The
  frontend renders zones as a green→red overlay you can toggle on the map.

### How weather & agro-met work

Open-Meteo is queried at the field centroid for a 7-day forecast plus 7 days of
history (temperature, rainfall, FAO-56 **ET₀**, wind, humidity). From that:

| Insight | Method |
|---------|--------|
| **Irrigation** | crop water use `ETc = Kc × ET₀` minus effective rainfall (past 7 d) netted against forecast rain → a mm deficit and a "hold / irrigate ~X mm" call |
| **Spray window** | earliest ≥2 h future block that is rain-free, wind < 15 km/h and 10–34 °C |
| **Disease risk** | count of upcoming warm (12–32 °C) + leaf-wet (RH ≥ 85% or rain) hours → low / moderate / high |
| **GDD** | Σ `max(0, (Tmax+Tmin)/2 − Tbase)` over 7 days, crop-specific base temp |
| **Alerts** | heavy rain (>40 mm/day), heat (≥40 °C), frost (≤2 °C), high wind (≥40 km/h), dry spell |

`Kc` and base temperature come from a per-crop lookup in `weather.py`. No API key
is needed. If the request fails (e.g. offline) the app reports weather as
*unavailable* rather than inventing data a farmer might act on.

### How the pest & disease early warning works

For each threat in the crop's catalogue (`pestrisk.py`) a favourability score is
built from the hourly forecast, then modulated by three other signals:

```
weather  = favourable-hour fraction over the next 5 days
           + 15 per fungal infection period (≥8 h continuous leaf wetness in the
             threat's optimal temperature band)
score    = weather × stage_weight × ndvi_amplifier
stage_weight  = 1.0 inside the susceptible DAE window, else 0.35
ndvi_amplifier= 1.25 if NDVI declining, 1.15 if low vigour, else 1.0
if a matching pest/disease was scouted in the last 14 days → score ≥ 65 (high)
```

Each threat's rule is agronomy-specific: fungal diseases (rust, blast, blight)
need **leaf wetness** in a temperature band; humidity-loving pests (BPH, aphids)
key off **RH**; hot-dry pests (whitefly, thrips) off low humidity; the rest are
**temperature-driven**. Output is a risk level per threat with its drivers, the
forecast favourable days, and a preventive action. Scouting a confirmation feeds
straight back in — the loop runs both ways.

### How the irrigation scheduler works

A FAO-56 root-zone soil-water balance (`irrigation.py`) steps the deficit `Dr`
(mm) forward each day:

```
Dr(today) = clamp( Dr(yesterday) + ETc − 0.8·rain , 0 , TAW )
ETc = Kc · ET₀      Kc = clamp(1.15·NDVI + 0.15, 0.15, Kc_max)   ← satellite-driven
TAW = AWC(soil) · root_depth      RAW = p · TAW      irrigate when Dr ≥ RAW
```

* **Kc from NDVI** — the crop coefficient follows the observed canopy, so the
  schedule reflects the real crop, not just a calendar.
* **Soil** sets the available-water capacity (AWC, mm/m); **root depth** scales
  with NDVI; **method** (drip/sprinkler/surface) sets the efficiency used to turn
  the net requirement into a gross volume (mm → m³, where 1 mm·ha = 10 m³).
* The current deficit is reconstructed **rain-fed over ~2 weeks** (assuming a full
  profile then); pass `?deplete=` (0–100 % of TAW) to override it with a known
  soil-moisture reading.

Outputs: current deficit & status, **next irrigation date + depth + volume**, a
7-day schedule, and the irrigation interval. Paddy rice is flagged as normally
*ponded* rather than deficit-scheduled.

### How mandi prices & profit work

Daily **Agmarknet** prices (₹/quintal) are pulled from the data.gov.in resource
for the field's crop, filtered to the field's state (auto-detected by reverse
geocoding the centroid). Without a key, realistic demo prices are used so the
calculator still works.

```
profit  = yield × area × price − cost × area
break-even price = cost per acre ÷ yield per acre      (₹/qtl to cover cost)
ROI = profit ÷ cost × 100
```

Per-crop defaults (typical yield, cultivation cost, 2024-25 MSP/FRP) live in
`market.py` and prefill the calculator; the farmer edits yield / price / cost per
acre and the numbers recompute instantly, with an MSP comparison. Get a free key
at <https://data.gov.in/> and set `DATA_GOV_API_KEY` in `.env` for live prices.

### How yield estimation & benchmarking work

Seasonal NDVI is a proven proxy for biomass and yield. From the field's NDVI
series (`yield_est.py`):

```
attainment = 0.70 · (peak_ndvi − 0.20)/(peak_ref − 0.20)     # canopy strength
           + 0.30 · min(green_days / (0.75·cycle_days), 1.1) # canopy duration
estimated yield = crop_potential × attainment                # qtl/ha
```

* **Confidence & range** — high/medium/low from how many clear passes were seen
  and whether the season peak was captured; an in-season crop is flagged as a
  *provisional projection*. A bare field returns *no estimate* rather than a fake
  number.
* **Benchmark** — vs the crop's **regional average**, the **yield gap** to
  attainable potential, and **peer fields** of the same crop (their series are
  fetched and estimated concurrently, then this field is ranked).
* **Revenue potential** = estimated tonnage × typical price.

Per-crop `potential`, `regional_avg`, `peak_ref` and `cycle_days` are in
`yield_est.py`. Estimates are a planning aid, not a guaranteed harvest — they
carry no local calibration and depend on cloud-free imagery.

### How the action plan & prescription work

The 8×8 stress zones become a **cause-aware** plan (`prescription.py`):

| Zone | Action | N-rate |
|------|--------|--------|
| Healthy | standard management | 1.0× base |
| Mild low-vigour | light corrective top-dressing | 1.1× |
| Moderate low-vigour | scout, then N if deficiency confirmed | 1.25× |
| Severe low-vigour | priority scout + extra N + investigate | 1.4× |
| Moisture-stressed | **fix irrigation/drainage — no fertiliser** | 1.0× |

The worst zones become **numbered scouting waypoints** (zone-centroid GPS,
severe first) shown as pins on the map. A per-crop base N rate (`_N_BASE`) ×
the zone multiplier gives a **variable-rate map**, exported as:

* **GeoJSON** — a `FeatureCollection`, one polygon per zone with `n_rate_kg_ha`
  and metadata, ready for GIS or variable-rate machinery.
* **CSV** — one row per zone (lat/lon, NDVI/NDMI, stress, N rate, action).

The strategy is deliberately cautious: it says *scout before applying inputs to
severe zones*, because low NDVI can be pest, disease or waterlogging — not
always nitrogen.

### How the scouting log closes the loop

Satellite → ground → satellite: the action plan flags zones and drops numbered
waypoints; the farmer walks to them and logs what's actually there via the
**scouting log**. Each observation carries a category, severity, note, optional
photo, and a location captured by **GPS**, by **picking a flagged zone**, or by
typing coordinates — so a finding pins to the exact spot the satellite flagged
(`source: zone-3`). Observations are stored in SQLite (`scout_logs`), photos on
disk under `data/uploads/` (served via `/api/scout/{id}/photo`), and rendered as
category-coloured pins plus a per-field, newest-first diary. Over time this
diary is the ground-truth record that tells you whether the imagery was right.

---

## API reference

| Method | Endpoint | Purpose |
|--------|----------|---------|
| `GET`  | `/api/status` | data source + field count |
| `GET`  | `/api/fields` | list fields |
| `POST` | `/api/fields` | create a field (GeoJSON polygon) |
| `GET`  | `/api/fields/{id}` | get one field |
| `PATCH` | `/api/fields/{id}` | update a field (e.g. apply a detected crop) |
| `DELETE` | `/api/fields/{id}` | delete a field |
| `GET`  | `/api/fields/{id}/detect-crop` | detect crop from NDVI phenology |
| `GET`  | `/api/fields/{id}/history` | multi-year season archive (`?years=1-10`) |
| `GET`  | `/api/fields/{id}/damage` | crop damage assessment |
| `GET`  | `/api/fields/{id}/claim.pdf` | insurance claim evidence report (PDF) |
| `GET`  | `/api/fields/{id}/credit` | farm productivity / credit-readiness |
| `GET`  | `/api/fields/{id}/credit.pdf` | farm credit report for a bank (PDF) |
| `GET`  | `/api/fields/{id}/report.pdf` | Soil & Crop Health Report (PDF download) |
| `GET`  | `/api/fields/{id}/report` | NDVI series + health report |
| `GET`  | `/api/fields/{id}/radar` | Sentinel-1 all-weather (RVI, flood, moisture) |
| `GET`  | `/api/fields/{id}/advisory` | growth stage + crop advisory |
| `GET`  | `/api/fields/{id}/vigor-map` | vigour, moisture, growth + stress zones |
| `GET`  | `/api/fields/{id}/weather` | 7-day forecast + agro-met insights |
| `GET`  | `/api/fields/{id}/pest-risk` | pest & disease early-warning models |
| `GET`  | `/api/fields/{id}/irrigation` | soil-water balance schedule (`?soil=&method=&deplete=`) |
| `GET`  | `/api/fields/{id}/market` | mandi prices + profit estimate |
| `GET`  | `/api/fields/{id}/yield` | yield estimate + benchmarking |
| `GET`  | `/api/fields/{id}/prescription` | zone action plan + scouting points |
| `GET`  | `/api/fields/{id}/prescription.geojson` | variable-rate map (download) |
| `GET`  | `/api/fields/{id}/prescription.csv` | zone prescription (download) |
| `GET`  | `/api/fields/{id}/scout` | list scouting observations |
| `POST` | `/api/fields/{id}/scout` | log an observation (multipart, optional photo) |
| `DELETE` | `/api/scout/{obs_id}` | delete an observation |
| `GET`  | `/api/scout/{obs_id}/photo` | observation photo |
| `GET`  | `/api/fields/{id}/ndvi-image` | NDVI PNG thumbnail (live only) |

Interactive API docs are available at **http://127.0.0.1:8000/docs**.

---

## Project layout

```
crop-monitoring/
├── app/
│   ├── main.py            FastAPI app + lifespan
│   ├── config.py          settings (.env)
│   ├── database.py        SQLite persistence
│   ├── schemas.py         Pydantic models
│   ├── seed.py            sample Indian fields
│   ├── routers/           fields + monitoring + scouting endpoints
│   └── services/
│       ├── sentinel.py    Copernicus / demo Sentinel-2 + Sentinel-1 access
│       ├── radar.py       Sentinel-1 → RVI, flood, soil-moisture, gap-fill
│       ├── analytics.py   NDVI → health, trend, alerts
│       ├── advisory.py    NDVI → growth stage → crop advisory
│       ├── cropdetect.py  NDVI phenology → crop-type detection
│       ├── history.py     multi-year series → season archive
│       ├── damage.py      NDVI collapse + radar → damage assessment
│       ├── credit.py      season archive → land productivity / KCC readiness
│       ├── cache.py       disk TTL cache for satellite/weather/market calls
│       ├── vigor.py       raster → vigour, moisture, growth, stress zones
│       ├── weather.py     Open-Meteo forecast → agro-met insights
│       ├── pestrisk.py    weather + NDVI + stage + scouting → pest/disease risk
│       ├── irrigation.py  FAO-56 soil-water balance → irrigation schedule
│       ├── market.py      Agmarknet mandi prices + profit calculator
│       ├── yield_est.py   seasonal NDVI → yield estimate + benchmarking
│       ├── prescription.py stress zones → action plan + VR export (GeoJSON/CSV)
│       ├── scouting.py    scouting-log photo storage + serialisation
│       ├── nutrients.py   spatial N/P/K/SOC/pH estimates + fertilizer plan
│       ├── soil_maps.py   per-nutrient field maps (matplotlib -> PNG)
│       ├── report_pdf.py  Soil Health Report PDF (fpdf2 + maps)
│       └── geo.py         polygon area / bbox / centroid / raster dims
├── static/                Leaflet + Chart.js frontend
├── requirements.txt
├── run.py
└── .env.example
```

## Notes & limitations

- Sentinel-2 revisits every ~5 days; cloud cover (esp. during the June–September
  monsoon) reduces usable passes. Optical indices can't see through cloud.
- The demo model is illustrative only — enable live mode for real agronomy.
- Field storage is local SQLite; for multi-user deployment, front it with a
  proper database and add authentication.

## License

MIT — Sentinel-2 data © European Union, Copernicus Programme (free & open).
