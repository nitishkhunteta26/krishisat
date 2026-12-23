# KrishiSat Mobile API

The same backend that powers the web portal serves the mobile app. Base URL:
`https://krishisat.purplesweetbox.com`. All responses are JSON; CORS is open
(configurable via `CORS_ALLOW_ORIGINS`).

> **Auth:** API-key only — see section 0. There is no per-user login; a field is
> tagged with the farmer's mobile number (unverified) when it's created, and you
> list a farmer's fields by passing that number.

---

## 0. Authentication (API key)

Auth is a single app-level **API key**. If the server has `API_KEYS` configured,
send it on every `/api/*` request:

```
X-API-Key: <your-app-key>
```

If `API_KEYS` is blank the API is open (no key needed). `GET /api/status` and
`GET /api/mobile-sections` are always public.

There is **no OTP / login / token**. A farmer is identified only by the mobile
number attached to their fields at creation time (section 1), which is *not*
verified — the app is the trusted client (it holds the API key) and is
responsible for showing each farmer their own fields. Numbers are canonicalised,
so `9876543210`, `098765 43210` and `+91 98765-43210` all resolve to the same
farmer.

## 0b. Language

The API answers in the farmer's language. Twelve are supported:

`en` English · `hi` हिन्दी · `bn` বাংলা · `as` অসমীয়া · `mr` मराठी · `te` తెలుగు ·
`ta` தமிழ் · `gu` ગુજરાતી · `ur` اردو (RTL) · `kn` ಕನ್ನಡ · `or` ଓଡ଼ିଆ · `ml` മലയാളം

```
GET  /api/languages                      -> the picker list (code, name, native, rtl)
GET  /api/user/language?phone=9876543210 -> that farmer's current language
POST /api/user/language  { "phone": "9876543210", "language": "hi" }
```

`POST` creates the farmer record if the number is new, so you can ask for a
language before the first field is drawn. An unsupported code returns `422`
rather than silently falling back to English.

**How the language for a response is chosen**, highest priority first:

1. `?lang=hi` on the request (an explicit `?lang=en` forces English)
2. the farmer's saved preference — applied automatically whenever the request
   already carries `?phone=`
3. the `Accept-Language` header
4. English

Every localised response carries a `language` block and a `Content-Language`
header:

```json
"language": { "code": "ta", "name": "Tamil", "native": "தமிழ்", "rtl": false,
              "labels_translated": true, "prose_translated": false }
```

### What is translated — read this before wiring the UI

**Enum values are never replaced.** A `*_label` sibling is added instead, so
your styling and branching keep working. **The `*_label` fields are present in
every language, English included** — so the app can always render
`status_label` and never has to branch on the locale:

```json
{ "status": "stressed",  "status_label": "தளர்ச்சி",
  "risk_level": "severe", "risk_level_label": "கடுமையான",
  "crop": "rice",         "crop_label": "நெல்" }
```

Branch on `status`; display `status_label` — in English it reads "Stressed",
in Hindi "तनावग्रस्त". Place names (`state`, `best_market`, `market`,
`district`) and season labels (`best`, `worst`, `seasons[].label`) follow the
same pattern; for English the label equals the value. Labelled keys include `status`,
`trend`, `risk_level`, `overall_level`, `priority`, `category`, `type`,
`severity`, `vigor`, `class`, `season`, `crop`, `due`, `confidence`, `level`,
`rating`. If a value has no translation the `_label` is simply absent — fall
back to the raw value.

**Free-text prose** (summaries, advisory detail, treatment notes) is machine-
translated via a configured backend (**Sarvam AI** or **Bhashini**). `language.prose_translated` tells you whether it happened for this
response — always check it rather than assuming:

- `true` — prose is in the requested language.
- `false` — prose is English (no backend configured, or translation failed).
  Labels are still localised. Show the English text; do not blank the field.

Three things are deliberately **never translated**, because getting them wrong
is dangerous or useless: pesticide `product` names, `dose` and `water` amounts,
and identifiers (field name, crop, dates, phone). Numbers inside prose are
protected during translation, and if any number fails to survive intact the
sentence falls back to English rather than shipping a mangled dose.

## 1. Create a field (from the app's map)

The user traces a boundary on a map; send it as a GeoJSON Polygon
(`[[[lng, lat], …]]`, ring closed). Area is computed server-side.

```
POST /api/fields
Content-Type: application/json

{
  "name": "North paddy plot",
  "crop": "rice",               // wheat|rice|cotton|sugarcane|maize|onion|soybean|unknown
  "season": "kharif",           // kharif|rabi|zaid|perennial
  "owner": "Farmer name",       // optional
  "phone": "9876543210",        // farmer's mobile — tags the field to them (unverified)
  "seed_variety": "PBW 343",    // optional — seed / cultivar name
  "sowing_date": "2026-11-15",  // optional — YYYY-MM-DD ("" = not recorded)
  "device_id": "a1b2c3-install-id",   // optional — app install id (push target)
  "fcm_token": "fYm3x…:APA91b…",      // optional — FCM push token (WRITE-ONLY)
  "geometry": { "type": "Polygon", "coordinates": [[[79.13,10.78],[79.14,10.78],[79.14,10.79],[79.13,10.79],[79.13,10.78]]] }
}
→ 201  { id, name, crop, season, geometry, area_ha, owner, phone,
         seed_variety, sowing_date, device_id, created_at, isBeta }
```

### Boundary must be farmland

A boundary drawn mostly over buildings or water is **rejected before it is
saved**, so a farmer can't register a rooftop or a pond by mistake:

```
422  {
  "detail": {
    "code": "not_farmland",
    "message": "About 96% of the area you selected is buildings or other built-up land, ...",
    "built_up_pct": 96.5,
    "water_pct": 0.0,
    "dominant_land_cover": "built-up",
    "override_with": "allow_non_farmland"
  }
}
```

Show `detail.message` to the farmer and let them redraw. Check
`detail.code == "not_farmland"` to tell this apart from other `422`s (bad phone,
bad date), whose `detail` is a plain string.

Land cover comes from ESA WorldCover 10 m; the threshold is >50% built-up (or
>60% water). Genuine farmland measures 0-3% built-up and city centres 74-98%, so
the margin is wide — but if the farmer insists the boundary is right (newly
cleared land, net-houses), resend with `"allow_non_farmland": true` and it saves.
**The check fails open:** if the land-cover service is unreachable the field is
saved as normal, so this can never leave a farmer unable to register a field.

`sowing_date` must be `YYYY-MM-DD` (or omitted/`""`); anything else returns `422`.
Both fields are also editable via `PATCH /api/fields/{id}` and returned by every
field-returning endpoint (list, get, summary, bundle `field`).

### Push notifications: `device_id` and `fcm_token`

Send these so the backend can push alerts to the right phone. You set them
through the **Fields APIs** (on create or `PATCH`), but they are stored against
the **farmer** — identified by the field's `phone` — not the individual plot.

That means:
- Register **once**; it applies to *every* field that farmer owns.
- On rotation, **one** `PATCH` on *any* of their fields updates them all —
  you don't have to walk every field.
- A field belonging to a farmer who registered elsewhere already returns their
  `device_id`, even if you never sent it for that field.

```
PATCH /api/fields/{id}   { "fcm_token": "<new token>", "device_id": "<install id>" }
```

Call this whenever FCM rotates the token or the app is reinstalled — otherwise
pushes stop reaching the farmer silently.

> **The field must have an owner.** `device_id`/`fcm_token` need a farmer to
> attach to, so the field must have been created with a `phone`. Sending them
> for an ownerless (public/demo) field returns `422`.

> **`fcm_token` is write-only.** It is accepted and stored but **never returned**
> by any endpoint (create, get, list, summary or bundle). Anyone holding an FCM
> token can push notifications to that device, and the portal's web API key is
> public, so echoing tokens back would expose them. `device_id` *is* returned.
> To confirm a token was saved, re-`PATCH` it (the write is idempotent) rather
> than reading it back.

### Sending a push notification

`POST /api/notifications/send` — fires an actual push through Firebase Cloud
Messaging to whichever farmer(s) you target. This is a server/ops-triggered
endpoint (e.g. a cron job that watches for a new pest-risk alert), not
something the app itself calls.

```json
POST /api/notifications/send
{
  "phone": "9876543210",        // any one (or more) of phone / phones / field_id
  "phones": ["9876543210", "9123456780"],
  "field_id": 44,
  "title": "Irrigate now",
  "body": "Your field needs water today.",
  "type": "normal",             // "normal" (tray banner) | "voice" (spoken, no banner)
  "data": {"deep_link": "field/44"},
  "translate": true             // default: translate title/body per recipient's saved language
}
```

Response:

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

- `phone`, `phones` and `field_id` (looked up to that field's owner) are merged
  into one de-duplicated recipient list; a number with no registered farmer is
  silently skipped, one with no `fcm_token` on file is reported but not sent.
- **`type: "normal"`** carries a standard FCM `notification` payload — the OS
  shows a tray banner even if the app is backgrounded or killed.
- **`type: "voice"`** is a silent, data-only, high-priority message: no
  banner. The app is expected to wake and read `data.title`/`data.body`
  aloud via on-device text-to-speech in `data.lang` — built for the same
  low-literacy audience the rest of this app's localisation targets. A
  banner in a script the farmer can't read helps nobody.
- With `translate: true` (the default), `title`/`body` are machine-translated
  once per distinct recipient language, the same pipeline and safety rules as
  API prose (see "What is translated" above) — a broadcast to a mixed-language
  batch of farmers doesn't leave the non-Hindi ones reading English.
- Requires `FIREBASE_SERVICE_ACCOUNT` to be configured server-side (see
  `.env.example`); otherwise this returns `503`.

**These two values feed the analysis — encourage farmers to fill them in.** With a
recorded `sowing_date` the crop's growth stage is derived from it instead of being
guessed from the NDVI curve, which sharpens the advisory, pest-risk windows and
the generated Tasks (advisory reports `emergence_source: "sowing_date"` vs
`"ndvi"`). `seed_variety` is passed to the AI task writer as context. Both are
optional and degrade safely when absent.

Send the farmer's `phone` so the field belongs to them; omit it for a public/demo
field. An invalid number returns `422`.

Other field ops: `GET /api/fields?phone=9876543210` (that farmer's fields; omit
`phone` for the public/demo fields), `GET /api/fields/{id}`,
`PATCH /api/fields/{id}` (e.g. `{"crop":"wheat"}`), `DELETE /api/fields/{id}`.

## 2. Home screen — all fields + health, one call

```
GET /api/fields-summary?phone=9876543210     // that farmer's fields (omit phone for demo)
→ [ { id, name, crop, season, area_ha, owner, seed_variety, sowing_date,
      latest_ndvi, latest_date, status, trend } , … ]
```

## 3. Field detail — everything in one call

```
GET /api/fields/{id}/bundle
GET /api/fields/{id}/bundle?sections=report,weather,advisory   // subset (recommended per screen)
GET /api/fields/{id}/bundle?years=8                            // history/credit window
```

Returns:

```
{
  "field": { id, name, crop, season, geometry, area_ha, owner, phone,
             seed_variety, sowing_date, created_at },
  "data_source": "copernicus" | "demo",
  "isBeta": true,             // beta flag (also on every field object)
  "sections_returned": [ … ],
  "report": {…},          // NDVI series (ndvi/ndre/savi/evi/ndwi), health, trend, alerts
  "crop_detection": {…},  // detected crop + confidence
  "advisory": {…},        // growth stage, vigour, prioritised actions
  "vigor": {…},           // vigour score, moisture, stress zones (GeoJSON) + hotspots
  "prescription": {…},    // cause-aware action plan + scouting waypoints + VR N rates
  "radar": {…},           // Sentinel-1 RVI, flood, soil-moisture trend
  "weather": {…},         // 7-day forecast + agro-met (spray window, disease, GDD)
  "irrigation": {…},      // FAO-56 soil-water balance schedule
  "pest_risk": {…},       // per-crop threat models
  "market": {…},          // mandi prices + profit
  "yield": {…},           // yield estimate + benchmarking
  "history": {…},         // multi-year season archive
  "credit": {…},          // land productivity / KCC readiness
  "damage": {…},          // damage assessment
  "scouting": [ … ],      // logged observations
  "tasks": {…}            // AI-assisted actionable to-dos ("what to do now")
}
```

Each section matches its standalone endpoint (`/api/fields/{id}/report`,
`/weather`, `/vigor-map`, …), so `/docs` documents every shape. If one analysis
fails its slot is `{"error": "…"}` and the rest still return.

**Performance:** a cold field takes ~10–15 s (several satellite + weather calls);
it is then cached for hours, so repeats return in well under a second. **Recommended
pattern:** on open, call `?sections=report,advisory,weather,vigor,pest_risk`
(first screen, fast) and lazy-load the rest per tab — exactly what the web portal
does. `GET /api/mobile-sections` lists the section keys.


### Treatment guidance per threat

Each entry in `threats[]` now carries a `treatment` object with what to actually
do — ordered the way an IPM programme is: threshold, then non-chemical, then
chemicals.

```
"treatment": {
  "threshold": "ETL is 6-8 adults per leaf on the upper leaves …",  // CONFIRM FIRST
  "cultural":   [ "Remove weed hosts (congress grass, datura) …" ],
  "biological": [ "Yellow sticky traps @ 10/acre.", … ],
  "chemical": [
    { "product": "Diafenthiuron 50% WP", "dose": "240 g/acre",
      "water": "200 L/acre", "phi_days": 21, "note": "Covers adults and nymphs." }
  ],
  "avoid": "Do NOT repeat synthetic pyrethroids — resurgence …",   // may be null
  "disclaimer": "Indicative guidance only. Confirm the pest/disease by scouting …"
}
```

**Please render it in that order, and keep the guard-rails visible.** The risk
score comes from weather and canopy signals — it does *not* mean the pest is
present. Spraying on a forecast alone breeds resistance and kills natural
enemies, so:

- Show `threshold` **above** the chemical list, not below it.
- Show `phi_days` (pre-harvest interval) next to each product — ignoring it is
  what pushes residue over MRL.
- Show `avoid` when present (these are resurgence/resistance traps).
- Show `disclaimer` verbatim somewhere in the block. In India only a
  CIB&RC-registered label claim for that crop-pest pair may legally be used, and
  registrations change, so the product label is the authority — not us.

Doses are per **acre** with the spray volume. `phi_days` may be `null` where it
does not apply (e.g. a sett dip before planting).

## 4. Tasks / To-dos ("what to do now")

A prioritised checklist for the field. Grounded in the analyses **plus the
farmer's own scouting observations**, and **minus what they've already ticked
off**. AI-polished when a model is configured; identical shape either way.

```
GET /api/fields/{id}/tasks
→ {
    "field_id": 5, "crop": "wheat", "data_source": "copernicus",
    "generated_by": "huggingface" | "rules",   // "rules" = grounded, no LLM
    "model": "Qwen/Qwen2.5-7B-Instruct" | null,
    "generated_at": "2026-07-24",
    "summary": "3 actions to do, 1 urgent …",
    "tasks": [
      { "id": "irrigation-irrigate-the-field-now",   // STABLE slug — use to mark done
        "title": "Irrigate the field now",
        "detail": "Soil water is 80% depleted. Apply about 37 mm.",
        "category": "irrigation",   // irrigation|nutrition|pest_disease|weather|scouting|harvest|market|general
        "priority": "high",         // high|medium|low
        "due": "Today",
        "source": "irrigation",     // analysis that triggered it (incl. "scouting")
        "done": false }             // true once the farmer completes it (kept, struck-through)
    ]
  }
```

**Mark a task done / not-done** (persists server-side, so it syncs between the
app and the web portal, and stops the task being re-suggested):

```
POST   /api/fields/{id}/tasks/{task_id}/complete   → { field_id, task_id, done: true }
DELETE /api/fields/{id}/tasks/{task_id}/complete   → { field_id, task_id, done: false }
```

- `task_id` is the task's `id` slug from the response above.
- A completed task is suppressed from regeneration for ~72 h (returned as
  `done:true` in that window); after that, if the condition still holds (e.g. a
  new irrigation is due) it can resurface as active. `DELETE` brings it back
  immediately.
- Tasks are also available as the `tasks` section of the bundle (§3), so you can
  fetch them together with everything else on field open.

## 5. Scouting (ground-truth log)

```
POST /api/fields/{id}/scout            (multipart/form-data)
  lat, lon, category, severity, note, source, photo(optional file)
GET  /api/fields/{id}/scout            list
DELETE /api/scout/{obs_id}
GET  /api/scout/{obs_id}/photo
```

Scouting observations feed the Tasks generator (§4): a recent medium/high
pest/disease/water/nutrient/damage observation becomes a high-priority task.

## 6. Area summary — how much cropland is in a region

Draw any region on the map (a village, a dealer territory) and get its land-cover
breakdown, how much of it is cropland, and roughly how many holdings that
represents.

```
POST /api/area-summary
{ "geometry": { "type": "Polygon", "coordinates": [[[lng,lat], …]] },
  "state": "Punjab" }        // optional — detected from the centroid if omitted

→ {
  "area_ha": 2163.0, "area_km2": 21.63, "state": "Punjab",
  "measured": {                          // direct pixel count — a real measurement
    "cropland_ha": 2021.9,
    "cropland_percent": 93.5,
    "land_cover": [ { "class": "cropland", "code": 40,
                      "percent": 93.5, "area_ha": 2021.9 }, … ]
  },
  "estimated": {                         // indicative only — see the warning below
    "holdings": 559,
    "avg_holding_ha": 3.62,
    "basis": "Punjab average",
    "note": "Cropland area divided by the average operational holding size …"
  },
  "source": "ESA WorldCover 10 m (v200, 2021)"
}
```

> **`measured` vs `estimated` — please keep these apart in the UI.**
> `measured` (the land-cover split and the cropland hectares) is a direct count
> of 10 m land-cover pixels. `estimated.holdings` is just that area divided by
> the state's average operational holding size (Agriculture Census 2015-16) — it
> is **not** a count of farms and cannot see one farmer working several plots or
> several farmers sharing one. Present it as "~560 holdings" / "indicative", and
> never as an exact figure. It is reasonable at district scale and rough at
> village scale.

`land_cover` classes: `cropland`, `tree_cover`, `shrubland`, `grassland`,
`built_up`, `bare`, `water`, `wetland`, `mangroves`, `snow_ice`, `moss_lichen`
— sorted largest first.

Limits: selections above 5,000 km² return `422`; an empty polygon returns `422`;
if the land-cover service is unreachable you get `503`, and `504` on timeout.
A cold ~20 km² lookup takes ~3 s and a 2,700 km² one ~9 s; results are cached for
30 days (land cover is static), so a repeat is instant.

## 7. PDF reports (open in a WebView / share sheet)

```
GET /api/fields/{id}/report.pdf     Soil health report (11 pages)
GET /api/fields/{id}/claim.pdf      Crop-damage insurance evidence
GET /api/fields/{id}/credit.pdf     Farm credit-readiness for a bank
```

---

## Security

Auth is API-key only (section 0). To lock the API down, set `API_KEYS` on the
server and ship the key in the app build. The mobile number on a field is an
identifier, not a credential — it is not verified, so treat the API key as the
trust boundary and keep it out of public clients where you can.
