# KrishiSat API Documentation

**For the mobile app development team.**

The same FastAPI backend that powers the KrishiSat web portal serves the mobile
app. Every screen in the app is backed by one of the endpoints below.

- **Base URL (production):** `https://krishisat.purplesweetbox.com`
- **Protocol:** HTTPS, JSON request/response (except file downloads: PDF, PNG, CSV, GeoJSON).
- **Interactive reference:** `GET /docs` (Swagger UI) and `GET /openapi.json`
  (machine-readable OpenAPI 3.1). This document is the human-friendly guide; the
  OpenAPI spec is the exhaustive source of truth for every field.

---

## Table of contents

1. [Conventions](#1-conventions)
2. [Authentication](#2-authentication)
3. [Farmer identity (mobile number)](#3-farmer-identity-mobile-number)
4. [Quick start](#4-quick-start)
5. [System endpoints](#5-system-endpoints)
6. [Field management](#6-field-management)
7. [Home screen — field summary](#7-home-screen--field-summary)
8. [Field detail — the bundle](#8-field-detail--the-bundle)
9. [Individual analysis endpoints](#9-individual-analysis-endpoints)
10. [Scouting log](#10-scouting-log)
11. [Push notifications](#11-push-notifications)
12. [File exports (PDF / GeoJSON / CSV / PNG)](#12-file-exports)
13. [Data types & enums](#13-data-types--enums)
14. [Errors](#14-errors)
15. [Performance & caching](#15-performance--caching)
16. [Recommended integration pattern](#16-recommended-integration-pattern)

---

## 1. Conventions

- All request/response bodies are `application/json` unless noted (scouting uses
  `multipart/form-data`; downloads return binary).
- Timestamps are ISO-ish strings (`"2026-07-21"` for dates, `"2026-07-21 09:00"`
  for datetimes) in the field's local timezone where applicable.
- Coordinates are **GeoJSON order: `[longitude, latitude]`**.
- Vegetation indices (NDVI, NDRE, NDWI, SAVI, EVI) range roughly `-1.0 … 1.0`.
  `null` means "no valid observation" (e.g. clouds) — always null-check.
- `data_source` on most responses is `"copernicus"` (real Sentinel-2/-1) or
  `"demo"` (synthetic but realistic seasonal data when satellite creds/quotas are
  unavailable). Render identically; optionally show a small "demo data" badge.

---

## 2. Authentication

Auth is a single **app-level API key** — there is no per-user login, no OTP, no
tokens.

If the server has `API_KEYS` configured, send the key as a header on **every**
`/api/*` request:

```http
X-API-Key: <your-app-key>
```

- Missing/invalid key on a protected endpoint → `401 {"detail": "Valid X-API-Key required"}`.
- `GET /api/status` and `GET /api/mobile-sections` are **always public** (no key).
- If `API_KEYS` is not configured on the server, the API is open and the header is
  ignored. Send it anyway so the app works in both modes.

> The API key is the trust boundary. Ship it in the app build (ideally via a
> config/secret mechanism, not hard-coded in plain source) and keep it off public
> clients where possible.

---

## 3. Farmer identity (mobile number)

There are no user accounts. A farmer is identified **only** by the mobile number
attached to their fields when the field is created. **This number is not
verified** — the app is the trusted client and is responsible for showing each
farmer their own fields.

- On **create**, pass `phone`. That tags the field to the farmer.
- To **list a farmer's fields**, pass `?phone=<number>` to the list/summary
  endpoints.
- Numbers are canonicalised server-side, so all of these map to the same farmer
  (`919876543210`): `9876543210`, `098765 43210`, `+91 98765-43210`. A bare
  10-digit number is assumed Indian (+91); a national trunk `0` is stripped.
- Fields created **without** a phone are "public/demo" fields, returned when no
  `phone` filter is given.

**App responsibility:** store the signed-in farmer's mobile number on the device
and send it as the `phone` param on list/summary/create calls. Reading a specific
field by id (`/api/fields/{id}/...`) is not phone-scoped — any API-key holder can
read any field by id, so the app should only request ids it obtained from that
farmer's own list.

---

## 4. Quick start

```
# 1. Farmer opens the app → home screen
GET /api/fields-summary?phone=9876543210
      X-API-Key: <app-key>

# 2. Farmer draws a new field on the map → save it
POST /api/fields
      X-API-Key: <app-key>
      { "name": "...", "crop": "rice", "phone": "9876543210", "geometry": {...} }

# 3. Farmer taps a field → load the fast sections for the first screen
GET /api/fields/12/bundle?sections=report,advisory,weather,vigor,pest_risk

# 4. Farmer switches tabs → lazy-load the rest
GET /api/fields/12/bundle?sections=market,yield,irrigation,history

# 5. Farmer taps "Soil health report" → download the PDF
GET /api/fields/12/report.pdf   (fetch with the API-key header, open the blob)
```

---

## 5. System endpoints

### `GET /api/status`  — *public*
Health/mode check. Call once at launch.

```json
{
  "data_source": "copernicus",   // or "demo"
  "live_mode": true,
  "field_count": 42
}
```

### `GET /api/mobile-sections`  — *public*
The list of valid `sections=` keys for the bundle (so the app can stay in sync
without hard-coding them).

```json
{ "sections": ["report","crop_detection","advisory","vigor","prescription",
  "radar","damage","pest_risk","yield","irrigation","history","credit",
  "weather","market","scouting"] }
```

---

## 6. Field management

### `POST /api/fields`  — create a field
The farmer traces a boundary on the map; send it as a GeoJSON Polygon.

**Body:**

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | ✅ | 1–120 chars |
| `geometry` | GeoJSON Polygon | ✅ | `{"type":"Polygon","coordinates":[[[lng,lat],…]]}`, ring closed |
| `crop` | string | — | `wheat\|rice\|cotton\|sugarcane\|maize\|onion\|soybean\|unknown` (free-form; use these where possible). Default `unknown` |
| `season` | string | — | `kharif\|rabi\|zaid\|perennial`. Default `kharif` |
| `owner` | string | — | Farmer's name (free text) |
| `phone` | string | — | Farmer's mobile — **tags the field to them**. Omit for a public field. Invalid → `422` |
| `seed_variety` | string | — | Seed / cultivar name, e.g. `"PBW 343"` (max 120 chars) |
| `sowing_date` | string | — | Date of sowing as `"YYYY-MM-DD"`. `""` = not recorded. Any other format → `422` |
| `device_id` | string | — | Mobile app install id (max 200). Stored on the **farmer**, not the plot — needs `phone`, else `422` |
| `fcm_token` | string | — | FCM push token (max 4096). Stored on the farmer. **Write-only** — never returned; see below |
| `allow_non_farmland` | bool | — | Skip the farmland check (see below). Default `false` |

```json
POST /api/fields
{
  "name": "North paddy plot",
  "crop": "rice",
  "season": "kharif",
  "owner": "Ravi Kumar",
  "phone": "9876543210",
  "seed_variety": "Pusa Basmati 1121",
  "sowing_date": "2026-06-20",
  "geometry": { "type": "Polygon", "coordinates":
    [[[79.13,10.78],[79.14,10.78],[79.14,10.79],[79.13,10.79],[79.13,10.78]]] }
}
```

**`201` response — the field object (`FieldOut`):**

```json
{
  "id": 42,
  "name": "North paddy plot",
  "crop": "rice",
  "season": "kharif",
  "geometry": { "type": "Polygon", "coordinates": [[...]] },
  "area_ha": 1.83,                 // computed server-side from the polygon
  "owner": "Ravi Kumar",
  "notes": "",
  "phone": "919876543210",         // canonicalised; null for public fields
  "seed_variety": "Pusa Basmati 1121",   // "" when not recorded
  "sowing_date": "2026-06-20",           // "" when not recorded
  "device_id": "a1b2c3-install-id",      // "" when not recorded
  // note: fcm_token is NOT present — it is write-only
  "created_at": "2026-07-21 08:14:02",
  "isBeta": true                   // app is in beta (same flag as the bundle's)
}
```

> **Push target lives on the farmer.** `device_id`/`fcm_token` are written via
> the Fields APIs but stored against the field's owner (resolved from `phone`),
> so one registration covers all of that farmer's fields and a single `PATCH`
> on any one of them rotates the token everywhere. Sending them for a field with
> no `phone` returns `422`. `device_id` is echoed back in `FieldOut`.
>
> **`fcm_token` is write-only by design.** It is accepted on create/PATCH and
> stored, but never appears in any response (create, get, list, summary,
> bundle). An FCM token is a capability — whoever holds it can push
> notifications to that device — and the portal's web API key is public, so
> echoing tokens would make them harvestable. Re-`PATCH` the token to refresh it
> whenever FCM rotates it or the app is reinstalled.

**Farmland check.** The boundary is validated against ESA WorldCover 10 m land
cover before anything is saved. If more than 50% of the drawn area is built-up
(or >60% water) the request is rejected:

```json
422 { "detail": { "code": "not_farmland",
                  "message": "About 96% of the area you selected is buildings …",
                  "built_up_pct": 96.5, "water_pct": 0.0,
                  "dominant_land_cover": "built-up",
                  "override_with": "allow_non_farmland" } }
```

Unlike other `422`s (whose `detail` is a plain string) this one is an object —
branch on `detail.code`. Send `"allow_non_farmland": true` to override. The
check **fails open**: if land cover can't be read the field saves normally, so
an outage never blocks a farmer. Verdicts are cached, so a repeat attempt on the
same boundary is instant.

### `GET /api/fields`  — list fields
- `GET /api/fields?phone=9876543210` → that farmer's fields.
- `GET /api/fields` (no `phone`) → the public/demo fields.

Returns an array of `FieldOut` objects (see above). An unknown/never-seen phone
returns `[]`.

### `GET /api/fields/{id}`  — one field
Returns a single `FieldOut`, or `404` if not found.

### `PATCH /api/fields/{id}`  — update
Body may contain any of `name`, `crop`, `season`, `owner`, `notes`,
`seed_variety`, `sowing_date`, `device_id`, `fcm_token` (all optional; only sent
keys change). Returns the updated `FieldOut`. Use this to refresh `fcm_token`
when FCM rotates it.

```json
PATCH /api/fields/42
{ "crop": "wheat" }
```

### `DELETE /api/fields/{id}`  — delete
`204 No Content` on success, `404` if not found.

---

## 7. Home screen — field summary

### `GET /api/fields-summary`
One call that returns every field with its latest health — ideal for the home
list. Scope it with `?phone=` exactly like `GET /api/fields`.

- `GET /api/fields-summary?phone=9876543210` → that farmer's fields.
- `GET /api/fields-summary` → public/demo fields.

```json
[
  {
    "id": 42,
    "name": "North paddy plot",
    "crop": "rice",
    "season": "kharif",
    "area_ha": 1.83,
    "owner": "Ravi Kumar",
    "seed_variety": "Pusa Basmati 1121",   // "" when not recorded
    "sowing_date": "2026-06-20",           // "" when not recorded
    "latest_ndvi": 0.62,           // null if no recent clear image
    "latest_date": "2026-07-18",
    "status": "healthy",           // excellent|healthy|moderate|stressed|bare|unknown
    "trend": "improving"           // improving|stable|declining|unknown
  }
]
```

Use `status` to colour the field card and `trend` for an up/down arrow.

---

## 8. Field detail — the bundle

### `GET /api/fields/{id}/bundle`
**The most important endpoint for the app.** It runs every per-field analysis
server-side and returns them in ONE payload, so a phone makes a single call per
field instead of ~15 round-trips.

**Query params:**

| Param | Default | Notes |
|---|---|---|
| `sections` | all | Comma list to fetch a subset, e.g. `report,weather,advisory`. Invalid keys are ignored; empty → all. |
| `years` | `5` (2–10) | Look-back window for `history` and `credit`. |

**Response shape:**

```json
{
  "field": { "id":42,"name":"…","crop":"rice","season":"kharif","geometry":{…},
             "area_ha":1.83,"owner":"…","notes":"","phone":"919876543210",
             "created_at":"…" },
  "data_source": "copernicus",
  "isBeta": true,
  "sections_returned": ["report","advisory","weather", …],
  "report":        { … },   // see §9 for each section's shape
  "advisory":      { … },
  "crop_detection":{ … },
  "vigor":         { … },
  "prescription":  { … },
  "radar":         { … },
  "damage":        { … },
  "pest_risk":     { … },
  "yield":         { … },
  "irrigation":    { … },
  "history":       { … },
  "credit":        { … },
  "weather":       { … },
  "market":        { … },
  "scouting":      [ … ],
  "tasks":         { … }    // AI-assisted actionable to-dos (see §9.15)
}
```

**Key robustness rule:** each section is isolated. If one analysis fails, that
key holds `{"error": "…"}` and every other section still returns. Always check
for an `error` key before rendering a section:

```js
const w = bundle.weather;
if (w?.error) showUnavailable(); else renderWeather(w);
```

Each bundle section is byte-for-byte the same object the matching standalone
endpoint in §9 returns (e.g. `bundle.report` == `GET /fields/{id}/report`).

---

## 9. Individual analysis endpoints

All are `GET /api/fields/{id}/<name>` and return `404` if the field doesn't
exist. Use these when you want one section on its own; otherwise prefer the
bundle. Every response includes `field_id` and `data_source`.

### 9.1 `report` — crop health & NDVI time series
`GET /api/fields/{id}/report`

```json
{
  "field_id": 42,
  "field_name": "North paddy plot",
  "crop": "rice",
  "data_source": "copernicus",
  "latest_ndvi": 0.62,
  "latest_date": "2026-07-18",
  "trend": "improving",          // improving|stable|declining|unknown
  "status": "healthy",           // excellent|healthy|moderate|stressed|bare|unknown
  "alerts": ["NDVI dropped 18% since 02 Jul — check for water/pest stress"],
  "series": [
    { "date":"2026-06-03","ndvi":0.41,"ndwi":0.12,"ndre":0.22,"savi":0.38,
      "evi":0.35,"cloud_cover":4.0 }
  ]
}
```
Each `series` point is an **IndexPoint** — any index can be `null` for a cloudy
scene. Plot `series` as the health trend chart.

### 9.2 `advisory` — prioritised actions
`GET /api/fields/{id}/advisory`

```json
{
  "field_id":42, "crop":"rice", "season":"kharif", "data_source":"copernicus",
  "growth_stage":"tillering",
  "days_after_emergence": 34,
  "emergence_date":"2026-06-15",
  "emergence_source":"sowing_date",  // "sowing_date" (exact) | "ndvi" (estimated) | "unknown"
  "seed_variety":"PBW 343",          // echoed from the field ("" if not recorded)
  "sowing_date":"2026-06-08",
  "expected_ndvi":0.58, "observed_ndvi":0.62,
  "vigor":"above",               // above|on_track|below|unknown
  "summary":"Crop is slightly ahead of the expected curve…",
  "items":[
    { "category":"nutrition",    // irrigation|nutrition|pest_disease|growth|harvest|general
      "priority":"high",         // high|medium|info
      "title":"Top-dress nitrogen",
      "detail":"Red-edge suggests N is limiting in the NE corner…" }
  ]
}
```
Render `items` as an action list, sorted/coloured by `priority`.

> **Why `sowing_date` matters.** When the field has a recorded `sowing_date`, the
> growth stage is computed from it (sowing + a per-crop germination offset) and
> `emergence_source` is `"sowing_date"`. Otherwise the stage is *inferred* from
> the NDVI green-up curve (`"ndvi"`), which can be off by weeks under cloud. The
> stage drives the expected-NDVI comparison, nitrogen-timing and pest-scouting
> windows, and therefore the generated Tasks — so recording a sowing date
> measurably improves the advice. A missing, malformed, future, or long-past
> (previous-season) date safely falls back to the NDVI estimate.

### 9.3 `vigor-map` — spatial stress zones
`GET /api/fields/{id}/vigor-map`

```json
{
  "field_id":42, "data_source":"copernicus", "grid_size":8,
  "bbox":[79.13,10.78,79.14,10.79],
  "vigor":   { "score":72.4, "mean_ndvi":0.6, "uniformity":0.88, "rating":"good" },
  "moisture":{ "mean_ndmi":0.14, "status":"adequate", "stress_fraction":0.12, "rating":"ok" },
  "growth":  { "trend":"rising", "rate_per_week":0.03, "direction":"up" },
  "zones":[
    { "row":0,"col":3,"geometry":{…GeoJSON Polygon…},"ndvi":0.41,"ndmi":0.06,
      "stress_level":"moderate",   // none|mild|moderate|severe|no_data
      "cause":"moisture" }
  ],
  "stressed_fraction":0.18,
  "hotspots":["NE corner shows moisture stress"],
  "summary":"Field is mostly uniform; watch the NE corner."
}
```
`zones[].geometry` are drawable polygons — colour them by `stress_level` to make
a heat-map overlay on the field.

### 9.4 `weather` — forecast + agro-met
`GET /api/fields/{id}/weather`

```json
{
  "field_id":42, "available":true, "lat":10.78,"lon":79.13,"timezone":"Asia/Kolkata",
  "current":{ "time":"2026-07-21 09:00","temp_c":29.4,"humidity":78,"wind_kph":11.2,
              "precip_mm":0.0,"icon":"cloud","description":"Partly cloudy" },
  "forecast":[
    { "date":"2026-07-21","tmax":32.1,"tmin":25.0,"rain_mm":4.2,"rain_prob":60,
      "et0":4.8,"wind_max":18.0,"icon":"rain","description":"Light rain" }
  ],
  "water_balance":{ "crop_kc":1.05,"etc_mm":5.0,"rain_mm":2.1,"rain_forecast_mm":12.0,
                    "net_need_mm":0.0,"status":"adequate","recommendation":"…" },
  "spray_window":{ "found":true,"start":"2026-07-22 06:00","end":"2026-07-22 10:00",
                   "detail":"Low wind, no rain." },
  "disease_risk":{ "level":"moderate","detail":"High humidity favours blast." },
  "gdd":{ "base_temp":10.0,"accumulated_7d":132.0,"detail":"…" },
  "alerts":[ { "type":"rain","severity":"watch","title":"Heavy rain Wed","detail":"…" } ],
  "summary":"Rain midweek; hold irrigation, spray Tue morning."
}
```
`available:false` means weather couldn't be fetched (rare) — hide the tab.

### 9.5 `irrigation` — FAO-56 schedule
`GET /api/fields/{id}/irrigation?soil=loam&method=surface&deplete=`

| Param | Values | Default |
|---|---|---|
| `soil` | `sand\|sandy_loam\|loam\|clay_loam\|clay` (free-form; unknown → loam) | `loam` |
| `method` | `surface\|sprinkler\|drip` | `surface` |
| `deplete` | 0–100 (%) allowable depletion override | auto |

```json
{
  "field_id":42,"crop":"rice","area_ha":1.83,"available":true,"data_source":"copernicus",
  "params":{ "soil":"loam","awc_mm_m":150,"method":"surface","efficiency":0.6,
             "depletion_fraction":0.5,"root_depth_m":0.6,"kc_today":1.05,
             "taw_mm":90.0,"raw_mm":45.0 },
  "current":{ "deficit_mm":18.0,"depletion_pct":40.0,"raw_used_pct":80.0,
              "status":"due_soon",   // well_watered|adequate|due_soon|irrigate_now
              "ndvi_today":0.62,"etc_today_mm":5.0,"daily_demand_m3":91.5 },
  "next_irrigation":{ "date":"2026-07-23","days_from_now":2,"net_mm":22.0,
                      "gross_mm":37.0,"volume_m3":677.0 },
  "schedule":[ { "date":"2026-07-21","et0":4.8,"etc_mm":5.0,"rain_mm":0.0,
                 "deficit_mm":18.0,"irrigate":false,"net_mm":0.0 } ],
  "interval_days":6.5,
  "summary":"Irrigate ~23 Jul with about 37 mm.",
  "assumptions":"Loam soil, surface method at 60% efficiency…"
}
```

### 9.6 `pest-risk` — pest & disease early warning
`GET /api/fields/{id}/pest-risk`

```json
{
  "field_id":42,"crop":"rice","data_source":"copernicus","available":true,
  "dae":34,"ndvi_status":"vigorous",
  "overall_level":"moderate",      // low|moderate|high|severe
  "threats":[
    { "key":"blast","name":"Rice blast","type":"disease","icon":"🍄",
      "risk_level":"high","score":72.0,
      "drivers":["High humidity 3 days","Dense canopy"],
      "favorable_days":["2026-07-22","2026-07-23"],
      "action":"Scout lower leaves; be ready to spray tricyclazole." }
  ],
  "summary":"Blast risk rising with the humid spell.",
  "assumptions":"Weather-driven model; confirm by scouting."
}
```

### 9.7 `radar` — Sentinel-1 (sees through clouds)
`GET /api/fields/{id}/radar`

```json
{
  "field_id":42,"data_source":"copernicus","available":true,
  "series":[ { "date":"2026-07-16","vv_db":-8.2,"vh_db":-14.1,"rvi":0.52 } ],
  "latest":{ "date":"2026-07-16","vv_db":-8.2,"vh_db":-14.1,"rvi":0.52 },
  "rvi_status":"healthy canopy",
  "flood":{ "detected":false,"detail":"No standing-water signature." },
  "soil_moisture":{ "trend":"wetter","detail":"VV up 1.8 dB after rain." },
  "cloud_gap_fill":3,
  "summary":"Radar confirms growth through the cloudy week.",
  "note":"Radar complements optical when clouds block Sentinel-2."
}
```

### 9.8 `damage` — damage assessment
`GET /api/fields/{id}/damage`

```json
{
  "field_id":42,"crop":"rice","data_source":"copernicus","area_ha":1.83,
  "detected":true,
  "event":{ "date":"2026-07-10","type":"flood","severity":"moderate",
            "ndvi_before":0.61,"ndvi_after":0.42,"ndvi_drop":0.19,
            "date_before":"2026-07-04","affected_pct":38.0,"affected_ha":0.7,
            "flood_detected":true,"flood_vv_db":-5.1 },
  "evidence":["NDVI fell 0.19 in 6 days","Radar shows standing water"],
  "summary":"Likely flood damage on ~38% of the field around 10 Jul."
}
```
`detected:false` → `event` is `null`. Feeds the insurance claim PDF (§11).

### 9.9 `detect-crop` — crop identification
`GET /api/fields/{id}/detect-crop`

```json
{
  "field_id":42,"current_crop":"rice","data_source":"copernicus","available":true,
  "peak_ndvi":0.78,"peak_date":"2026-08-20","season_inferred":"kharif",
  "green_days":96,"valid_points":14,
  "best":"rice","best_confidence":"high",   // low|medium|high|none
  "candidates":[
    { "crop":"rice","score":0.86,"confidence":"high",
      "reasons":["Kharif timing","Peak NDVI 0.78","Long green window"] }
  ],
  "summary":"Growth pattern matches rice/paddy."
}
```

### 9.10 `history` — multi-year season archive
`GET /api/fields/{id}/history?years=5`  (`years` 1–10)

```json
{
  "field_id":42,"crop":"rice","data_source":"copernicus","years":5,"points":180,
  "seasons":[
    { "label":"Kharif 2025","season":"kharif","start":"2025-06-10",
      "peak_date":"2025-08-22","end":"2025-11-05","peak_ndvi":0.79,
      "duration_days":148,"green_days":98,"integral":72.4,"yield_qtl_ha":54.0,
      "ongoing":false } ],
  "seasons_found":5,"avg_yield_qtl_ha":51.2,"avg_peak_ndvi":0.77,
  "regional_avg_qtl_ha":48.0,"best":"Kharif 2023","best_yield":58.0,
  "worst":"Kharif 2022","worst_yield":44.0,"current_vs_avg_pct":6.5,
  "summary":"Consistent kharif rice, slightly above the district average."
}
```

### 9.11 `credit` — land-productivity / credit-readiness
`GET /api/fields/{id}/credit?years=5`  (`years` 2–10)

```json
{
  "field_id":42,"crop":"rice","data_source":"copernicus","area_ha":1.83,
  "years_analysed":5,"seasons_analysed":5,"available":true,
  "score":78.0,"grade":"A","grade_label":"Strong",
  "components":[ { "name":"Yield consistency","weight":30,"score":82.0,
                   "detail":"Low year-to-year variation." } ],
  "avg_yield_qtl_ha":51.2,"yield_vs_regional_pct":6.5,"cropping_intensity":1.8,
  "damage_events":1,"sof_per_ha":42000.0,"crop_loan_value":76860.0,
  "kcc_entitlement":90000.0,
  "summary":"Reliable producer; supports a KCC limit near ₹90,000."
}
```
> This is a satellite-derived productivity indicator, **not** a formal credit
> score. Label it accordingly in the UI.

### 9.12 `yield` — yield estimate & benchmarking
`GET /api/fields/{id}/yield`

```json
{
  "field_id":42,"crop":"rice","area_ha":1.83,"area_acre":4.52,
  "data_source":"copernicus",
  "metrics":{ "peak_ndvi":0.78,"peak_date":"2026-08-20","green_days":96,
              "integral":70.1,"valid_points":14,"captured_peak":true,"in_season":true },
  "estimate":{ "yield_qtl_ha":52.0,"yield_qtl_acre":21.0,"total_qtl":95.2,
               "total_tonnes":9.52,"attainment_pct":78.0,"range_low_qtl_ha":46.0,
               "range_high_qtl_ha":58.0,"confidence":"medium","note":"…" },
  "benchmark":{ "regional_avg_qtl_ha":48.0,"vs_regional_pct":8.3,
                "potential_qtl_ha":66.0,"yield_gap_qtl_ha":14.0,
                "peers":{ "count":5,"rank":2,"percentile":80.0,"peer_avg_qtl_ha":49.5 } },
  "revenue_potential":190400.0,
  "summary":"On track for ~52 q/ha, above the district average."
}
```

### 9.13 `market` — mandi prices + profit
`GET /api/fields/{id}/market`

```json
{
  "field_id":42,"crop":"rice","commodity":"Paddy(Dhan)(Common)","area_ha":1.83,
  "area_acre":4.52,"data_source":"agmarknet",   // or "demo"
  "state":"Tamil Nadu",
  "prices":[ { "market":"Thanjavur","state":"Tamil Nadu","district":"Thanjavur",
               "variety":"Common","min_price":1900,"max_price":2100,
               "modal_price":2010,"date":"2026-07-19" } ],
  "price_stats":{ "modal_avg":2005,"modal_min":1950,"modal_max":2080,
                  "best_market":"Thanjavur","latest_date":"2026-07-19","count":6 },
  "economics":{ "yield_qtl_ha":52.0,"cost_ha":42000.0,"msp":2183.0 },
  "profit":{ "price_used":2010,"revenue":191400,"cost":76860,"profit":114540,
             "profit_per_ha":62590,"profit_per_acre":25340,"breakeven_price":808,
             "roi_pct":149.0,"vs_msp":"7.9% below MSP" },
  "summary":"At ₹2,010/qtl the plot nets about ₹1.15 L."
}
```

### 9.14 `prescription` — variable-rate action plan
`GET /api/fields/{id}/prescription`  (JSON; see §11 for GeoJSON/CSV exports)

```json
{
  "field_id":42,"crop":"rice","data_source":"copernicus","grid_size":8,
  "bbox":[79.13,10.78,79.14,10.79],"strategy":"variable-rate N",
  "totals":{ "base_n_kg_ha":100,"standard_n_kg":183,"prescribed_n_kg":171,
             "extra_n_kg":-12,"area_ha":1.83,"action_area_ha":0.7,
             "zones_total":64,"zones_action":9 },
  "scouting":[ { "n":1,"lat":10.786,"lon":79.135,"stress_level":"moderate",
                 "cause":"nitrogen","action":"Scout & top-dress" } ],
  "zones":[ { "row":0,"col":3,"lat":10.786,"lon":79.135,"ndvi":0.41,"ndmi":0.06,
              "stress_level":"moderate","cause":"nitrogen","priority":"high",
              "action":"Apply extra N","n_rate_kg_ha":130,"area_ha":0.028 } ],
  "summary":"Nine zones need attention; net N roughly unchanged.",
  "downloads":{ "geojson":"/api/fields/42/prescription.geojson",
                "csv":"/api/fields/42/prescription.csv" }
}
```

### 9.15 `tasks` — actionable to-dos (AI-assisted)
`GET /api/fields/{id}/tasks`

A short, prioritised checklist of what the farmer should do now. Tasks are
**grounded** in the field's other analyses (irrigation timing, weather spray
window / disease / rain alerts, pest threats, damage, stress hotspots,
high-priority advisory), **plus the farmer's own recent scouting observations**
(a logged pest/disease/water/nutrient problem becomes a high-priority task), and
**minus what the farmer has already ticked off** (completed tasks are suppressed
from regeneration — see the complete/uncomplete endpoints below). If a Hugging
Face token is configured on the server, an LLM merges/prioritises/rewrites them
(`generated_by:"huggingface"`); otherwise the grounded rule-based tasks are
returned (`generated_by:"rules"`). Either way the shape is identical.

```json
{
  "field_id": 42,
  "crop": "rice",
  "data_source": "copernicus",
  "generated_by": "huggingface",     // or "rules"
  "model": "Qwen/Qwen2.5-7B-Instruct", // null when generated_by="rules"
  "generated_at": "2026-07-22",
  "summary": "4 actions to do, 2 urgent — start with the red ones.",
  "tasks": [
    {
      "id": "irrigation-irrigate-the-field-now",   // stable slug; use to track 'done' locally
      "title": "Irrigate the field now",
      "detail": "Soil water is depleted (80% used). Apply about 37 mm.",
      "category": "irrigation",   // irrigation|nutrition|pest_disease|weather|scouting|harvest|market|general
      "priority": "high",         // high|medium|low
      "due": "Today",             // human timing string: "Today","Tomorrow","in 3 days (Thu 24 Jul)","This week"
      "source": "irrigation",     // which analysis triggered it (incl. "scouting")
      "done": false               // true for tasks the farmer has completed (kept visible, struck-through)
    }
  ]
}
```
`tasks` may be empty (`summary` then reads "No urgent action…"). The `id` is
stable across refreshes for the same underlying task. Also available as the
`tasks` bundle section.

**Marking tasks done** — persist completion server-side (so it syncs across the
app and the web portal, and stops the task being re-suggested):

```
POST   /api/fields/{id}/tasks/{task_id}/complete   → { field_id, task_id, done:true }
DELETE /api/fields/{id}/tasks/{task_id}/complete   → { field_id, task_id, done:false }
```

`task_id` is the task's `id` slug. A completed task is suppressed from
regeneration for ~72 h (it returns as `done:true` in that window, then, if the
condition still holds — e.g. a new irrigation is due — it can resurface as
active). Un-complete with the `DELETE` to bring it back immediately.

### 9.16 `ndvi-image` — NDVI PNG overlay
`GET /api/fields/{id}/ndvi-image` → `image/png` (a coloured NDVI raster to
overlay on the map at the field's `bbox`).
- `503` if the server is in demo mode (imagery is live-only). Handle by hiding
  the overlay.

---

## 10. Scouting log

Geo-tagged ground-truth observations (optionally with a photo). Uses
`multipart/form-data`, not JSON.

### `GET /api/fields/{id}/scout` — list observations
Returns an array of `ScoutObs`, newest first:

```json
[
  { "id":7,"field_id":42,"lat":10.786,"lon":79.135,"category":"pest",
    "severity":"high","note":"Stem borer dead-hearts in NE corner.",
    "photo":"7.jpg","has_photo":true,"source":"gps",
    "created_at":"2026-07-20 11:05:31" }
]
```

### `POST /api/fields/{id}/scout` — add an observation
`multipart/form-data` fields:

| Field | Type | Required | Notes |
|---|---|---|---|
| `lat` | float | ✅ | −90…90 |
| `lon` | float | ✅ | −180…180 |
| `category` | string | — | `pest\|disease\|weed\|water\|nutrient\|damage\|healthy\|other` (default `other`; invalid → `422`) |
| `severity` | string | — | `low\|medium\|high` (default `medium`; invalid → coerced to `medium`) |
| `note` | string | — | free text, truncated to 1000 chars |
| `source` | string | — | e.g. `gps`, `manual`, `zone-3` (default `gps`) |
| `photo` | file | — | JPEG/PNG image |

Returns the created `ScoutObs` (`201`).

### `DELETE /api/scout/{obs_id}` — delete an observation
`204` on success, `404` if not found. Also removes the photo.

### `GET /api/scout/{obs_id}/photo` — fetch the photo
Returns the image file, or `404` if there's no photo. Use `has_photo` from the
list to decide whether to request it.

---

## 11. Push notifications

`fcm_token`/`device_id` are collected per-farmer via field create/PATCH (§6);
this is the endpoint that actually fires a push through Firebase Cloud
Messaging. It's a server/ops-triggered endpoint — a cron job or backend event
handler calls it, not the app itself.

### `POST /api/notifications/send`

```json
{
  "phone": "9876543210",        // any one (or more) of phone / phones / field_id
  "phones": ["9876543210", "9123456780"],
  "field_id": 44,
  "title": "Irrigate now",
  "body": "Your field needs water today.",
  "type": "normal",             // "normal" | "voice"
  "data": {"deep_link": "field/44"},
  "translate": true
}
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `phone` | string | — | one recipient (any format §3 accepts) |
| `phones` | string[] | — | multiple recipients |
| `field_id` | int | — | resolves to that field's owner |
| `title` | string | ✅ | ≤200 chars |
| `body` | string | ✅ | ≤1000 chars |
| `type` | string | — | `normal` (tray banner) \| `voice` (silent, spoken by the app). Default `normal` |
| `data` | object | — | extra string key/values delivered in the FCM data payload (e.g. a deep link) |
| `translate` | bool | — | machine-translate `title`/`body` per recipient's saved language. Default `true` |

`phone`, `phones` and `field_id` are merged into one de-duplicated recipient
list; unknown numbers are silently skipped, and a known farmer with no
`fcm_token` on file is reported but not sent to.

```json
{
  "requested": 2,
  "sent": 1,
  "results": [
    {"phone": "919876543210", "sent": true,  "reason": ""},
    {"phone": "919123456780", "sent": false, "reason": "no push token on file"}
  ]
}
```

- **`normal`** sends a standard FCM `notification` payload — shown as a tray
  banner even if the app is backgrounded or killed.
- **`voice`** is data-only and silent (no banner): high-priority Android /
  background `content-available` on iOS, so the app wakes and is expected to
  read `data.title` + `data.body` aloud via on-device text-to-speech in
  `data.lang` — for the same low-literacy audience the rest of the app's
  localisation targets.
- With `translate: true`, `title`/`body` are translated once per distinct
  recipient language using the same pipeline and number-safety rules as API
  prose (§ Data types & Bhashini/Sarvam integration) — a broadcast to a
  mixed-language batch of farmers doesn't leave non-Hindi ones reading English.
- Returns `503` if the server has no `FIREBASE_SERVICE_ACCOUNT` configured, and
  `422` if no recipient resolves to a known farmer.

---

## 12. File exports

All are `GET` and return a binary body with a `Content-Disposition` attachment
filename. **Send the `X-API-Key` header** — so fetch the bytes in code and open
the blob (a bare `<a href>`/WebView URL can't attach the header when the gate is
on).

| Endpoint | Type | Contents |
|---|---|---|
| `GET /api/fields/{id}/report.pdf` | PDF | Soil-health report (NDVI, advisory, crop, micronutrients, fertiliser plan, maps) |
| `GET /api/fields/{id}/claim.pdf` | PDF | Crop-damage assessment / insurance evidence (uses the `damage` analysis) |
| `GET /api/fields/{id}/credit.pdf?years=5` | PDF | Farm credit-readiness pack for a bank/KCC |
| `GET /api/fields/{id}/prescription.geojson` | GeoJSON | VR zones for GIS / spreader import |
| `GET /api/fields/{id}/prescription.csv` | CSV | VR zones as a table |
| `GET /api/fields/{id}/ndvi-image` | PNG | NDVI raster overlay (live mode only; `503` in demo) |

Example (fetch + open):

```js
const res = await fetch(`${BASE}/api/fields/${id}/report.pdf`, {
  headers: { "X-API-Key": APP_KEY }
});
const blob = await res.blob();
// iOS/Android: write to a temp file and open in the system PDF viewer / share sheet.
```

---

## 13. Data types & enums

**Field**
- `season`: `kharif` | `rabi` | `zaid` | `perennial`
- `crop`: free-form string; standard set `wheat` `rice` `cotton` `sugarcane`
  `maize` `onion` `soybean` `unknown`

**Health / summary**
- `status`: `excellent` | `healthy` | `moderate` | `stressed` | `bare` | `unknown`
- `trend`: `improving` | `stable` | `declining` | `unknown`

**Advisory**
- `items[].category`: `irrigation` | `nutrition` | `pest_disease` | `growth` | `harvest` | `general`
- `items[].priority`: `high` | `medium` | `info`
- `vigor`: `above` | `on_track` | `below` | `unknown`

**Vigor / prescription zones**
- `stress_level`: `none` | `mild` | `moderate` | `severe` | `no_data`
- zone `priority`: `none` | `low` | `medium` | `high`

**Weather / irrigation**
- `water_balance.status`: `surplus` | `adequate` | `deficit`
- `irrigation.current.status`: `well_watered` | `adequate` | `due_soon` | `irrigate_now`
- `disease_risk.level`: `low` | `moderate` | `high`
- alert `severity`: `info` | `watch` | `warning`

**Pest risk**
- `overall_level` / `threats[].risk_level`: `low` | `moderate` | `high` | `severe`
- `threats[].type`: `pest` | `disease`

**Damage** — `severity`: `minor` | `moderate` | `severe`

**Tasks**
- `category`: `irrigation` | `nutrition` | `pest_disease` | `weather` | `scouting` | `harvest` | `market` | `general`
- `priority`: `high` | `medium` | `low`
- `generated_by`: `huggingface` | `rules`

**Confidence** (crop detection, yield) — `none` | `low` | `medium` | `high`

**Scouting**
- `category`: `pest` | `disease` | `weed` | `water` | `nutrient` | `damage` | `healthy` | `other`
- `severity`: `low` | `medium` | `high`

**data_source** — `copernicus` | `demo` (per response) · market uses `agmarknet` | `demo`.

---

## 14. Errors

Errors are JSON with a `detail` string and the appropriate HTTP status:

```json
{ "detail": "Field not found" }
```

| Status | Meaning | Typical cause |
|---|---|---|
| `401` | Unauthorized | Missing/invalid `X-API-Key` (when the gate is on) |
| `404` | Not found | Unknown field / observation id |
| `422` | Validation error | Bad body, invalid phone, invalid coordinates/category. `detail` is FastAPI's validation array |
| `503` | Unavailable | NDVI image requested in demo mode |
| `500` | Server error | Unexpected — retry once, then surface a generic message |

Note: within a **bundle**, a failed section does **not** fail the request — it
returns `200` with `{"error": "…"}` in that section (see §8).

---

## 15. Performance & caching

- A **cold** field (first open, or after cache expiry) makes several satellite +
  weather calls and can take ~**10–15 s**. The result is then disk-cached and
  shared across workers, so repeat calls return in **well under a second**.
  - Satellite data cached ~6 h, weather ~1 h, market ~6 h.
- Show a skeleton/spinner on first open; subsequent loads feel instant.
- Prefer **one bundle call** over many per-section calls (fewer round-trips, less
  battery/radio). Split it: a fast first screen, then lazy-load per tab.
- Vegetation indices are frequently `null` (clouds). Always null-check before
  charting or computing.

---

## 16. Recommended integration pattern

```
App launch
  └─ GET /api/status                         (mode + reachability)

Home screen
  └─ GET /api/fields-summary?phone=<farmer>  (list + health, one call)

Create field (map draw)
  └─ POST /api/fields  { …, phone:<farmer> } (returns the new field id)

Open a field  → first screen (fast) — tasks first, then the health snapshot
  └─ GET /api/fields/{id}/bundle?sections=tasks,report,advisory,weather,vigor,pest_risk

Tab switches  → lazy-load the rest, cache in memory for the session
  └─ GET /api/fields/{id}/bundle?sections=market,yield,irrigation,history,credit,radar,damage,prescription,crop_detection

Scouting
  ├─ GET  /api/fields/{id}/scout             (pins on the map)
  ├─ POST /api/fields/{id}/scout             (multipart, optional photo)
  └─ GET  /api/scout/{obs}/photo             (if has_photo)

Reports
  └─ fetch *.pdf with the X-API-Key header, open the blob in the system viewer
```

**Checklist for the app**
- [ ] Send `X-API-Key` on every `/api/*` request.
- [ ] Store the farmer's mobile number on-device; pass it as `phone` on
      create / list / summary.
- [ ] Treat `latest_ndvi` and every index as nullable.
- [ ] Handle per-section `{"error":…}` inside the bundle.
- [ ] Render `data_source:"demo"` identically (optionally badge it).
- [ ] Download PDFs via an authenticated fetch, not a plain link.

---

*Questions or a field/shape you need that isn't here? The live OpenAPI spec at
`/openapi.json` (and `/docs`) always reflects the deployed version.*
