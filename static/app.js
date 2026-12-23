/* KrishiSat — crop monitoring frontend */

const STATUS_COLORS = {
  excellent: "#1b5e20", healthy: "#2e7d32", moderate: "#f9a825",
  stressed: "#ef6c00", bare: "#d32f2f", unknown: "#9e9e9e",
};

const state = {
  fields: [],
  layers: {},        // field id -> leaflet layer
  selectedId: null,
  drawnGeometry: null,
  drawnLayer: null,
  chart: null,
  radarChart: null,
  zonesVisible: true,
  detailsLoaded: false,
  report: null,
  prescription: null,
  dailyTasks: null,
  irr: { soil: "loam", method: "surface" },
  scoutPoints: [],
  tab: "health",
  radar: null,
};

// ---- Map setup -------------------------------------------------------------

const map = L.map("map", { center: [22.5, 79.0], zoom: 5 }); // centre of India

L.tileLayer(
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
  {
    attribution: "Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics",
    // Esri only serves real imagery to ~z17 over most of rural India; past that it
    // returns "Map data not yet available" placeholder tiles. Cap the fetch at the
    // deepest native level and let Leaflet upscale it so zooming stays usable.
    maxZoom: 19,
    maxNativeZoom: 17,
  }
).addTo(map);

const zoneLayer = L.layerGroup().addTo(map);   // within-field stress zones
const scoutLayer = L.layerGroup().addTo(map);  // numbered scouting waypoints
const obsLayer = L.layerGroup().addTo(map);    // logged scouting observations
const drawnItems = new L.FeatureGroup().addTo(map);
const drawControl = new L.Control.Draw({
  draw: {
    polygon: { allowIntersection: false, showArea: true,
      shapeOptions: { color: "#f9a825", weight: 2 } },
    rectangle: { shapeOptions: { color: "#f9a825", weight: 2 } },
    polyline: false, circle: false, marker: false, circlemarker: false,
  },
  edit: { featureGroup: drawnItems, edit: false, remove: false },
});
map.addControl(drawControl);

map.on(L.Draw.Event.CREATED, (e) => {
  if (state.drawnLayer) drawnItems.removeLayer(state.drawnLayer);
  state.drawnLayer = e.layer;
  drawnItems.addLayer(e.layer);
  state.drawnGeometry = e.layer.toGeoJSON().geometry;
  const status = document.getElementById("draw-status");
  status.textContent = "Boundary drawn ✓ — fill in details and save.";
  status.className = "draw-status ready";   // also clears a previous save error
  document.getElementById("save-btn").disabled = false;
});

// ---- Find-my-farm search ---------------------------------------------------

let foundMarker = null;
let searchTimer = null;

const searchInput = document.getElementById("search-input");
const searchResults = document.getElementById("search-results");
const locateBtn = document.getElementById("locate-btn");

// Accept "17.97, 79.58" or "17.97 79.58" as a direct coordinate jump.
function parseLatLng(text) {
  const m = text.trim().match(/^(-?\d{1,2}(?:\.\d+)?)[,\s]+(-?\d{1,3}(?:\.\d+)?)$/);
  if (!m) return null;
  const lat = parseFloat(m[1]), lng = parseFloat(m[2]);
  if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return null;
  return { lat, lng };
}

function dropFoundMarker(lat, lng, label) {
  if (foundMarker) map.removeLayer(foundMarker);
  foundMarker = L.marker([lat, lng]).addTo(map);
  if (label) {
    foundMarker
      .bindPopup(`<b>${escapeHtml(label)}</b><br>Now trace your field with the ▱ tool.`)
      .openPopup();
  }
  map.flyTo([lat, lng], 16, { duration: 1.0 });
}

function hideResults() { searchResults.classList.add("hidden"); }

function showMessage(text) {
  searchResults.innerHTML = `<li class="msg">${text}</li>`;
  searchResults.classList.remove("hidden");
}

function showResults(items) {
  searchResults.innerHTML = "";
  if (!items.length) { showMessage("No matching place found in India."); return; }
  items.forEach((it) => {
    const parts = it.display_name.split(",");
    const li = document.createElement("li");
    li.innerHTML =
      `<div class="r-main">${escapeHtml(parts[0].trim())}</div>` +
      `<div class="r-sub">${escapeHtml(parts.slice(1, 4).join(",").trim())}</div>`;
    li.onclick = () => {
      dropFoundMarker(parseFloat(it.lat), parseFloat(it.lon), parts[0].trim());
      searchInput.value = parts[0].trim();
      hideResults();
    };
    searchResults.appendChild(li);
  });
  searchResults.classList.remove("hidden");
}

// Free OpenStreetMap geocoding — biased to India, no API key needed.
async function geocode(query) {
  const url =
    "https://nominatim.openstreetmap.org/search?format=json&limit=6" +
    "&countrycodes=in&q=" + encodeURIComponent(query);
  const resp = await fetch(url, { headers: { "Accept-Language": "en" } });
  if (!resp.ok) throw new Error("geocode failed");
  return resp.json();
}

searchInput.addEventListener("input", () => {
  const q = searchInput.value.trim();
  clearTimeout(searchTimer);
  if (q.length < 3) { hideResults(); return; }

  const coord = parseLatLng(q);
  if (coord) {
    searchResults.innerHTML =
      `<li><div class="r-main">📍 Go to ${coord.lat.toFixed(4)}, ${coord.lng.toFixed(4)}</div>` +
      `<div class="r-sub">jump to these coordinates</div></li>`;
    searchResults.classList.remove("hidden");
    searchResults.firstChild.onclick = () => {
      dropFoundMarker(coord.lat, coord.lng, "Dropped pin");
      hideResults();
    };
    return;
  }

  showMessage("Searching…");
  // Debounce + respect Nominatim's ~1 req/sec usage policy.
  searchTimer = setTimeout(async () => {
    try { showResults(await geocode(q)); }
    catch { showMessage("Search failed — check your connection and retry."); }
  }, 600);
});

searchInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    const coord = parseLatLng(searchInput.value);
    if (coord) { dropFoundMarker(coord.lat, coord.lng, "Dropped pin"); hideResults(); return; }
    const first = searchResults.querySelector("li:not(.msg)");
    if (first) first.click();
  } else if (e.key === "Escape") {
    hideResults();
  }
});

document.addEventListener("click", (e) => {
  if (!e.target.closest(".map-search")) hideResults();
});

locateBtn.addEventListener("click", () => {
  if (!navigator.geolocation) {
    alert("Your browser does not support GPS location. Type a village name or coordinates instead.");
    return;
  }
  locateBtn.classList.add("locating");
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      locateBtn.classList.remove("locating");
      dropFoundMarker(pos.coords.latitude, pos.coords.longitude, "You are here");
    },
    (err) => {
      locateBtn.classList.remove("locating");
      alert(
        "Could not get your location: " + err.message +
        "\n\nAllow location access in your browser, or type your village name / coordinates in the search box."
      );
    },
    { enableHighAccuracy: true, timeout: 10000 }
  );
});

// ---- API helpers -----------------------------------------------------------

// Auth header attached to every request. Auth is API-key only; set
// window.KRISHISAT_API_KEY if the server has an API-key gate enabled.
function authHeaders(extra) {
  const h = { ...(extra || {}) };
  if (window.KRISHISAT_API_KEY) h["X-API-Key"] = window.KRISHISAT_API_KEY;
  return h;
}

// Append the API key as a query param — for gated URLs a header can't reach
// (<img src>, window.open). No-op when no key is configured.
function withKey(url) {
  if (!window.KRISHISAT_API_KEY) return url;
  const sep = url.includes("?") ? "&" : "?";
  return url + sep + "api_key=" + encodeURIComponent(window.KRISHISAT_API_KEY);
}

const api = {
  async get(url) { const r = await fetch(url, { headers: authHeaders() }); if (!r.ok) throw new Error(await r.text()); return r.json(); },
  async post(url, body) {
    const r = await fetch(url, { method: "POST", headers: authHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
    if (!r.ok) throw new Error(await r.text()); return r.json();
  },
  async patch(url, body) {
    const r = await fetch(url, { method: "PATCH", headers: authHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
    if (!r.ok) throw new Error(await r.text()); return r.json();
  },
  async del(url) { const r = await fetch(url, { method: "DELETE", headers: authHeaders() }); if (!r.ok && r.status !== 204) throw new Error(await r.text()); },
};

// Fetch a PDF WITH auth headers, then trigger a download (an <a href> can't send
// the X-API-Key header when the API-key gate is enabled).
async function downloadPdf(url, filename) {
  const r = await fetch(url, { headers: authHeaders() });
  if (!r.ok) throw new Error(await r.text());
  const blob = await r.blob();
  const objUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = objUrl; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(objUrl);
}

// ---- Rendering -------------------------------------------------------------

async function loadStatus() {
  const s = await api.get("/api/status");
  const badge = document.getElementById("source-badge");
  if (s.live_mode) {
    badge.textContent = "● LIVE · Copernicus Sentinel-2";
    badge.className = "badge badge-live";
  } else {
    badge.textContent = "● DEMO DATA (add Copernicus keys for live)";
    badge.className = "badge badge-demo";
  }
}

// Fields saved with a mobile number belong to that farmer and are NOT in the
// public list. Remember the numbers used on this browser (on save, or via the
// "Show my fields" box) and list their fields alongside the public ones.
const MY_PHONES_KEY = "myFieldPhones";
function myPhones() {
  try { return JSON.parse(localStorage.getItem(MY_PHONES_KEY)) || []; } catch { return []; }
}
function rememberPhone(phone) {
  const p = (phone || "").replace(/\D/g, "").slice(-10);
  if (p.length !== 10) return;
  const list = myPhones().filter((x) => x !== p);
  list.unshift(p);
  try { localStorage.setItem(MY_PHONES_KEY, JSON.stringify(list.slice(0, 5))); } catch { /* private mode */ }
}

// Pull the human message out of an API error (FastAPI `detail` may be a string,
// an object with `message`, or a validation list).
function apiErrorMessage(err) {
  try {
    const d = JSON.parse(err.message).detail;
    if (typeof d === "string") return d;
    if (d && d.message) return d.message;
    if (Array.isArray(d) && d[0]) return d[0].msg || String(d[0]);
  } catch { /* not JSON */ }
  return "Could not save the field — please try again.";
}

async function loadFields() {
  const lists = await Promise.all([
    api.get("/api/fields"),
    ...myPhones().map((p) =>
      api.get(`/api/fields?phone=${encodeURIComponent(p)}`).catch(() => [])),
  ]);
  const byId = new Map();
  lists.flat().forEach((f) => byId.set(f.id, f));
  state.fields = [...byId.values()].sort((a, b) => a.id - b.id);
  document.getElementById("field-count").textContent = state.fields.length;

  // Clear existing polygons.
  Object.values(state.layers).forEach((l) => map.removeLayer(l));
  state.layers = {};

  const list = document.getElementById("field-list");
  list.innerHTML = "";

  state.fields.forEach((f) => {
    const layer = L.geoJSON(f.geometry, {
      style: { color: "#66bb6a", weight: 2, fillOpacity: 0.15 },
    }).addTo(map);
    layer.on("click", () => selectField(f.id));
    state.layers[f.id] = layer;

    const li = document.createElement("li");
    li.dataset.id = f.id;
    li.innerHTML =
      `<div class="fname"><span class="dot" data-dot="${f.id}"></span>${escapeHtml(f.name)}</div>` +
      `<div class="fmeta">${escapeHtml(f.crop)} · ${f.season} · ${f.area_ha.toFixed(2)} ha</div>`;
    li.onclick = () => selectField(f.id);
    list.appendChild(li);
  });
}

async function selectField(id) {
  state.selectedId = id;
  document.querySelectorAll("#field-list li").forEach((li) => {
    const isSel = Number(li.dataset.id) === id;
    li.classList.toggle("active", isSel);
    li.classList.toggle("li-loading", isSel);  // spinner on the selected item
  });

  const field = state.fields.find((f) => f.id === id);
  if (field && state.layers[id]) map.fitBounds(state.layers[id].getBounds(), { maxZoom: 14, padding: [40, 40] });

  const detail = document.getElementById("detail");
  detail.classList.remove("hidden");
  document.getElementById("d-name").textContent = field.name;
  document.getElementById("d-meta").textContent = fieldMeta(field);
  document.getElementById("d-ndvi").innerHTML = '<span class="spinner"></span>';
  document.getElementById("d-status").innerHTML = '<span class="spinner"></span>';
  document.getElementById("d-date").textContent = "";
  document.getElementById("d-trend").textContent = "";
  document.getElementById("d-alerts").innerHTML =
    '<div class="loading-row"><span class="spinner"></span> Loading field data…</div>';
  document.getElementById("c-w-temp").innerHTML = '<span class="spinner"></span>';
  document.getElementById("c-w-icon").textContent = "";
  document.getElementById("c-w-sub").textContent = "";
  document.getElementById("c-p-level").innerHTML = '<span class="spinner"></span>';
  document.getElementById("c-p-sub").textContent = "";

  // Reset to the compact view and clear any prior field's detail state.
  collapseDetail();
  state.detailsLoaded = false;
  state.report = null;
  state.prescription = null;
  clearZones();

  // Action plan loads now (not just on expand) to power the sidebar insight.
  loadPrescription(id);
  // Weather + pest drive the top status cards, so load them on select too.
  loadWeather(id);
  loadPest(id);

  // Compact view only needs the health report (fast).
  try {
    const report = await api.get(`/api/fields/${id}/report`);
    if (state.selectedId === id) renderReport(report);
  } catch {
    if (state.selectedId === id) {
      document.getElementById("d-ndvi").textContent = "—";
      document.getElementById("d-status").textContent = "error";
      document.getElementById("d-alerts").innerHTML =
        '<div class="alert bad">Could not load this field. Try again.</div>';
    }
  } finally {
    if (state.selectedId === id) {
      const li = [...document.querySelectorAll("#field-list li")]
        .find((el) => Number(el.dataset.id) === id);
      if (li) li.classList.remove("li-loading");
    }
  }
}

// ---- Tasks ("what should I do now?") ---------------------------------------

const TASK_ICON = {
  irrigation: "💧", nutrition: "🧪", pest_disease: "🐛", weather: "🌦️",
  scouting: "🔎", harvest: "🌾", market: "💰", general: "📌",
};

function loadTasks(id) {
  const summary = document.getElementById("tasks-summary");
  const list = document.getElementById("tasks-list");
  const badge = document.getElementById("tasks-badge");
  summary.textContent = "Finding what needs your attention…";
  list.innerHTML = "";
  badge.textContent = "";
  setLoading("tasks-panel", true);
  api.get(`/api/fields/${id}/tasks`)
    .then((d) => { if (state.selectedId === id) { state.tasks = d; renderTasks(id, d); } })
    .catch(() => {
      if (state.selectedId === id) summary.textContent = "Tasks unavailable right now.";
    })
    .finally(() => { if (state.selectedId === id) setLoading("tasks-panel", false); });
}

// Recompute the "N to do" pill from the (possibly toggled) task list.
function refreshTaskBadge(d) {
  const badge = document.getElementById("tasks-badge");
  const tasks = d.tasks || [];
  const pending = tasks.filter((t) => !t.done).length;
  badge.textContent = pending ? `${pending} to do` : (tasks.length ? "all done" : "");
  badge.className = "tasks-badge" + (pending ? " has" : "");
}

function renderTasks(fieldId, d) {
  const summary = document.getElementById("tasks-summary");
  const list = document.getElementById("tasks-list");
  const badge = document.getElementById("tasks-badge");
  const tasks = d.tasks || [];

  refreshTaskBadge(d);
  if (d.generated_by === "huggingface") badge.title = "AI-assisted (" + (d.model || "HF") + ")";
  summary.textContent = d.summary || "";

  if (!tasks.length) {
    list.innerHTML = '<li class="task-empty">No urgent action — crop looks on track. 👍</li>';
    return;
  }

  list.innerHTML = "";
  tasks.forEach((t) => {
    const li = document.createElement("li");
    li.className = `task prio-${t.priority}` + (t.done ? " done" : "");
    li.innerHTML = `
      <label class="task-check">
        <input type="checkbox" ${t.done ? "checked" : ""} />
        <span class="task-ic">${TASK_ICON[t.category] || "📌"}</span>
      </label>
      <div class="task-body">
        <div class="task-title">${escapeHtml(t.title)}</div>
        <div class="task-detail">${escapeHtml(t.detail || "")}</div>
        <div class="task-meta">
          <span class="task-due">⏱ ${escapeHtml(t.due || "")}</span>
          <span class="task-prio prio-${t.priority}">${t.priority}</span>
        </div>
      </div>`;
    // Persist completion server-side (syncs with the mobile app); optimistic UI.
    li.querySelector("input").addEventListener("change", async (e) => {
      const done = e.target.checked;
      t.done = done;
      li.classList.toggle("done", done);
      refreshTaskBadge(d);
      const url = `/api/fields/${fieldId}/tasks/${encodeURIComponent(t.id)}/complete`;
      try {
        if (done) await api.post(url, {}); else await api.del(url);
      } catch {
        t.done = !done;                       // revert on failure
        e.target.checked = !done;
        li.classList.toggle("done", !done);
        refreshTaskBadge(d);
      }
    });
    list.appendChild(li);
  });
}

// ---- Today's tasks (per-field daily checklist) ------------------------------

function loadDailyTasks(id) {
  const summary = document.getElementById("daily-tasks-summary");
  const list = document.getElementById("daily-tasks-list");
  const badge = document.getElementById("daily-tasks-badge");
  summary.textContent = "Loading today's tasks…";
  list.innerHTML = "";
  badge.textContent = "";
  setLoading("daily-tasks-panel", true);
  api.get(`/api/fields/${id}/daily-tasks`)
    .then((d) => { if (state.selectedId === id) { state.dailyTasks = d; renderDailyTasks(id, d); } })
    .catch(() => {
      if (state.selectedId === id) summary.textContent = "Today's tasks unavailable right now.";
    })
    .finally(() => { if (state.selectedId === id) setLoading("daily-tasks-panel", false); });
}

function refreshDailyTaskBadge(d) {
  const badge = document.getElementById("daily-tasks-badge");
  const tasks = d.tasks || [];
  const pending = tasks.filter((t) => !t.done).length;
  badge.textContent = pending ? `${pending} to do` : (tasks.length ? "all done" : "");
  badge.className = "tasks-badge" + (pending ? " has" : "");
}

function renderDailyTasks(fieldId, d) {
  const summary = document.getElementById("daily-tasks-summary");
  const list = document.getElementById("daily-tasks-list");
  const badge = document.getElementById("daily-tasks-badge");
  const tasks = d.tasks || [];

  refreshDailyTaskBadge(d);
  summary.textContent = d.summary || "";

  if (!tasks.length) {
    list.innerHTML = '<li class="task-empty">No action needed today. ✅</li>';
    return;
  }

  list.innerHTML = "";
  tasks.forEach((t) => {
    const li = document.createElement("li");
    li.className = `task prio-${t.priority}` + (t.done ? " done" : "");
    li.innerHTML = `
      <label class="task-check">
        <input type="checkbox" ${t.done ? "checked" : ""} />
        <span class="task-ic">${TASK_ICON[t.category] || "📌"}</span>
      </label>
      <div class="task-body">
        <div class="task-title">${escapeHtml(t.title)}</div>
        <div class="task-detail">${escapeHtml(t.detail || "")}</div>
        <div class="task-meta">
          <span class="task-due">⏱ ${escapeHtml(t.due || "")}</span>
          <span class="task-prio prio-${t.priority}">${t.priority}</span>
        </div>
      </div>`;
    // Persist per-day completion server-side; optimistic UI with revert.
    li.querySelector("input").addEventListener("change", async (e) => {
      const done = e.target.checked;
      t.done = done;
      li.classList.toggle("done", done);
      refreshDailyTaskBadge(d);
      const url = `/api/fields/${fieldId}/daily-tasks/${encodeURIComponent(t.id)}/complete`;
      try {
        if (done) await api.post(url, {}); else await api.del(url);
      } catch {
        t.done = !done;
        e.target.checked = !done;
        li.classList.toggle("done", !done);
        refreshDailyTaskBadge(d);
      }
    });
    list.appendChild(li);
  });
}

function setLoading(secId, on) {
  const el = document.getElementById(secId);
  if (el) el.classList.toggle("loading", on);
}

const SECTION_ERR = {
  advisory: "a-summary", yield: "y-summary", market: "mk-summary",
  weather: "w-summary", pest: "pr-summary", vigor: "v-summary",
  rx: "rx-summary", radar: "rd-summary", cropdetect: "cd-summary",
  damage: "dmg-summary", history: "hist-summary", credit: "cr-summary",
};

// Fetch a section, showing its spinner until data (or an error) lands.
function loadSection(secId, id, path, render) {
  setLoading(secId, true);
  api.get(`/api/fields/${id}/${path}`)
    .then((d) => { if (state.selectedId === id) render(d); })
    .catch(() => {
      if (state.selectedId === id && SECTION_ERR[secId]) {
        document.getElementById(SECTION_ERR[secId]).textContent = "Unavailable right now.";
      }
    })
    .finally(() => { if (state.selectedId === id) setLoading(secId, false); });
}

// Heavy per-field analyses — loaded lazily the first time details are opened.
function loadDetails(id) {
  loadNdviImage(id, state.report ? state.report.data_source : "demo");
  loadSection("cropdetect", id, "detect-crop", renderCropDetect);
  loadIrrigation(id);
  loadSection("radar", id, "radar", renderRadar);
  loadTasks(id);   // "Tasks for you" — lives under the Advisory tab
  loadDailyTasks(id);   // per-field daily checklist, fresh every calendar day
  loadSection("advisory", id, "advisory", renderAdvisory);
  loadSection("market", id, "market", renderMarket);
  loadSection("yield", id, "yield", renderYield);
  loadSection("vigor", id, "vigor-map", renderVigor);
  loadSection("damage", id, "damage", renderDamage);
  loadSection("credit", id, "credit?years=5", renderCredit);
  loadHistory(id);
  loadScout(id);
  // Action plan (#rx) is already loaded by loadPrescription() on field select.
}

function expandDetail() {
  if (state.selectedId == null) return;
  document.getElementById("detail").classList.add("expanded");
  document.getElementById("detail-expand").textContent = "← Show less";
  setTab(state.tab || "health");   // charts render inside setTab
  if (!state.detailsLoaded) {
    state.detailsLoaded = true;
    loadDetails(state.selectedId);
  }
}

function collapseDetail() {
  document.getElementById("detail").classList.remove("expanded");
  const btn = document.getElementById("detail-expand");
  if (btn) btn.textContent = "View all details →";
}

document.getElementById("detail-expand").onclick = () => {
  if (document.getElementById("detail").classList.contains("expanded")) collapseDetail();
  else expandDetail();
};

// Generate + download the Soil & Crop Health Report PDF.
document.getElementById("report-btn").onclick = async () => {
  const id = state.selectedId;
  if (id == null) return;
  const btn = document.getElementById("report-btn");
  const orig = btn.textContent;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> Generating report…';
  try {
    const f = state.fields.find((x) => x.id === id);
    await downloadPdf(`/api/fields/${id}/report.pdf`,
      `soil_health_${(f ? f.name : "field").replace(/[^a-z0-9]/gi, "_")}.pdf`);
  } catch {
    alert("Could not generate the report — try again in a moment.");
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
};

const ZONE_STYLE = {
  none: { color: "#43a047", fillColor: "#43a047", fillOpacity: 0.25 },
  mild: { color: "#c0ca33", fillColor: "#c0ca33", fillOpacity: 0.45 },
  moderate: { color: "#fb8c00", fillColor: "#fb8c00", fillOpacity: 0.55 },
  severe: { color: "#e53935", fillColor: "#e53935", fillOpacity: 0.6 },
  no_data: { color: "#9e9e9e", fillColor: "#9e9e9e", fillOpacity: 0.08 },
};

function clearZones() { zoneLayer.clearLayers(); scoutLayer.clearLayers(); obsLayer.clearLayers(); }

function renderVigor(vm) {
  // Stat cards.
  document.getElementById("v-score").textContent =
    vm.vigor.mean_ndvi != null ? Math.round(vm.vigor.score) : "—";
  document.getElementById("v-rating").textContent = vm.vigor.rating;
  document.getElementById("v-moist").textContent =
    vm.moisture.mean_ndmi != null ? vm.moisture.mean_ndmi.toFixed(2) : "—";
  document.getElementById("v-moist-sub").textContent = vm.moisture.status;

  const g = vm.growth;
  const arrow = g.direction === "increasing" ? "↑"
    : g.direction === "decreasing" ? "↓" : "→";
  document.getElementById("v-growth").textContent =
    arrow + (g.rate_per_week != null ? " " + g.rate_per_week.toFixed(2) : "");
  document.getElementById("v-growth-sub").textContent =
    g.trend + (g.rate_per_week != null ? " · NDVI/wk" : "");

  document.getElementById("v-summary").textContent = vm.summary;

  // Draw stress zones on the map.
  clearZones();
  vm.zones.forEach((z) => {
    if (z.stress_level === "no_data") return;
    const style = ZONE_STYLE[z.stress_level] || ZONE_STYLE.no_data;
    const layer = L.geoJSON(z.geometry, {
      style: { ...style, weight: 0.5 },
    });
    const cause = z.cause ? `<br>${escapeHtml(z.cause)}` : "";
    layer.bindPopup(
      `<b>Zone ${z.row + 1},${z.col + 1}</b> — ${z.stress_level}<br>` +
      `NDVI ${z.ndvi != null ? z.ndvi.toFixed(2) : "—"} · ` +
      `NDMI ${z.ndmi != null ? z.ndmi.toFixed(2) : "—"}${cause}`
    );
    zoneLayer.addLayer(layer);
  });
  setZonesVisible(state.zonesVisible);
}

function setZonesVisible(show) {
  state.zonesVisible = show;
  if (show) { if (!map.hasLayer(zoneLayer)) map.addLayer(zoneLayer); }
  else if (map.hasLayer(zoneLayer)) map.removeLayer(zoneLayer);
  document.getElementById("zones-toggle").textContent = show ? "Hide zones" : "Show zones";
}

document.getElementById("zones-toggle").onclick = () =>
  setZonesVisible(!state.zonesVisible);

// ---- Zone-based action plan / prescription ---------------------------------

const SCOUT_COLORS = { severe: "#e53935", moderate: "#fb8c00", mild: "#c0ca33" };
const PRI_CLASS = { high: "p-high", medium: "p-medium", low: "p-info", none: "p-info" };
const scoutMarkers = {};

// Fetch the prescription once; drive both the sidebar insight and the full card.
function loadPrescription(id) {
  setLoading("rx-compact", true);
  setLoading("rx", true);
  api.get(`/api/fields/${id}/prescription`)
    .then((p) => {
      if (state.selectedId !== id) return;
      state.prescription = p;
      renderPrescriptionCompact(p);
      renderPrescription(p);
    })
    .catch(() => {
      if (state.selectedId === id)
        document.getElementById("rxc-summary").textContent = "Action plan unavailable right now.";
    })
    .finally(() => {
      if (state.selectedId === id) { setLoading("rx-compact", false); setLoading("rx", false); }
    });
}

function renderPrescriptionCompact(p) {
  document.getElementById("rxc-summary").textContent = p.summary;
  const t = p.totals;
  document.getElementById("rxc-totals").innerHTML =
    `<span class="rx-chip">${t.zones_action}/${t.zones_total} zones</span>` +
    `<span class="rx-chip">~${t.action_area_ha} ha</span>` +
    (t.extra_n_kg > 0 ? `<span class="rx-chip">+${fmtN(t.extra_n_kg)} kg N</span>` : "");

  const box = document.getElementById("rxc-scout");
  box.innerHTML = "";
  if (!p.scouting.length) {
    box.innerHTML = '<div class="rxc-none">Field uniformly healthy ✓</div>';
    return;
  }
  const head = document.createElement("div");
  head.className = "rxc-scout-head";
  head.textContent = `${p.scouting.length} scouting point(s) — tap to locate:`;
  box.appendChild(head);
  p.scouting.slice(0, 3).forEach((s) => {
    const row = document.createElement("div");
    row.className = "rxc-row";
    row.innerHTML =
      `<span class="rx-pin" style="background:${SCOUT_COLORS[s.stress_level] || "#888"}">${s.n}</span>` +
      `<span class="rxc-row-txt"><b>${s.stress_level}</b> · ${escapeHtml(s.cause)}</span>`;
    row.onclick = () => map.flyTo([s.lat, s.lon], 16);
    box.appendChild(row);
  });
  if (p.scouting.length > 3) {
    const more = document.createElement("div");
    more.className = "rxc-more";
    more.textContent = `+${p.scouting.length - 3} more — open “View all details”`;
    box.appendChild(more);
  }
}

function renderPrescription(p) {
  document.getElementById("rx-summary").textContent = p.summary;
  state.scoutPoints = p.scouting || [];

  const t = p.totals;
  document.getElementById("rx-totals").innerHTML =
    `<span class="rx-chip">${t.zones_action}/${t.zones_total} zones need action</span>` +
    `<span class="rx-chip">~${t.action_area_ha} ha</span>` +
    (t.extra_n_kg > 0
      ? `<span class="rx-chip">+${fmtN(t.extra_n_kg)} kg N targeted</span>` : "") +
    `<span class="rx-chip">base ${fmtN(t.base_n_kg_ha)} kg/ha</span>`;

  // Scouting waypoints list + numbered map markers.
  scoutLayer.clearLayers();
  Object.keys(scoutMarkers).forEach((k) => delete scoutMarkers[k]);
  const scout = document.getElementById("rx-scout");
  if (!p.scouting.length) {
    scout.innerHTML = `<div class="rx-none">No priority zones — field is uniformly healthy. ✓</div>`;
  } else {
    scout.innerHTML = `<div class="rx-scout-title">Scouting points (walk & verify before applying inputs)</div>`;
    p.scouting.forEach((s) => {
      const item = document.createElement("div");
      item.className = "rx-scout-item";
      item.innerHTML =
        `<span class="rx-pin" style="background:${SCOUT_COLORS[s.stress_level] || "#888"}">${s.n}</span>` +
        `<div><div class="rx-scout-meta"><b>${s.stress_level}</b> · ${escapeHtml(s.cause)} ` +
        `<span class="rx-gps">${s.lat.toFixed(5)}, ${s.lon.toFixed(5)}</span></div>` +
        `<div class="rx-scout-action">${escapeHtml(s.action)}</div></div>`;
      item.onclick = () => { map.flyTo([s.lat, s.lon], 16); scoutMarkers[s.n]?.openPopup(); };
      scout.appendChild(item);

      const marker = L.marker([s.lat, s.lon], {
        icon: L.divIcon({
          className: "scout-divicon",
          html: `<div class="scout-pin" style="background:${SCOUT_COLORS[s.stress_level] || "#888"}">${s.n}</div>`,
          iconSize: [24, 24], iconAnchor: [12, 12],
        }),
      }).bindPopup(`<b>Scout point ${s.n}</b> — ${s.stress_level}<br>${escapeHtml(s.action)}`);
      scoutLayer.addLayer(marker);
      scoutMarkers[s.n] = marker;
    });
  }

  // Download links (GeoJSON prescription for VR machinery + CSV).
  document.getElementById("rx-dl-geojson").href = p.downloads.geojson;
  document.getElementById("rx-dl-csv").href = p.downloads.csv;
}

// ---- Pest & disease early warning ------------------------------------------

const RISK_FILL = { low: "#43a047", moderate: "#cddc39", high: "#fb8c00", severe: "#e53935" };

// Treatment block: threshold first, chemicals last — spraying on a forecast
// alone is what breeds resistance, so the ETL leads and is styled to stand out.
function treatmentHtml(tr) {
  if (!tr) return "";
  const list = (items, cls) => items && items.length
    ? `<ul class="tr-list ${cls}">${items.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>` : "";
  const chem = (tr.chemical || []).map((c) => {
    const phi = c.phi_days != null
      ? `<span class="tr-phi" title="Pre-harvest interval — do not harvest within this many days of spraying">PHI ${c.phi_days}d</span>` : "";
    return `<div class="tr-chem">
        <div class="tr-chem-top"><b>${escapeHtml(c.product)}</b>${phi}</div>
        <div class="tr-dose"><span class="tr-amt">${escapeHtml(c.dose)}</span>
          <span class="tr-water">in ${escapeHtml(c.water)}</span></div>
        ${c.note ? `<div class="tr-note">${escapeHtml(c.note)}</div>` : ""}
      </div>`;
  }).join("");

  return `<details class="tr-wrap">
    <summary>💊 Treatment &amp; dose</summary>
    <div class="tr-threshold"><b>Confirm before spraying:</b> ${escapeHtml(tr.threshold)}</div>
    ${tr.cultural && tr.cultural.length ? `<div class="tr-h">🌱 Cultural / preventive</div>` : ""}
    ${list(tr.cultural, "tr-cultural")}
    ${tr.biological && tr.biological.length ? `<div class="tr-h">🐞 Biological &amp; botanical</div>` : ""}
    ${list(tr.biological, "tr-bio")}
    ${chem ? `<div class="tr-h">⚗️ Chemical — only if the threshold is crossed</div>${chem}` : ""}
    ${tr.avoid ? `<div class="tr-avoid">⚠️ ${escapeHtml(tr.avoid)}</div>` : ""}
    <div class="tr-disclaimer">${escapeHtml(tr.disclaimer)}</div>
  </details>`;
}

function renderPestRisk(pr) {
  const badge = document.getElementById("pr-overall");
  badge.textContent = pr.overall_level;
  badge.className = "pr-badge pr-" + pr.overall_level;
  document.getElementById("pr-summary").textContent = pr.summary;
  document.getElementById("pr-assume").textContent = pr.assumptions;

  const box = document.getElementById("pr-threats");
  box.innerHTML = "";
  if (!pr.available) return;

  pr.threats.forEach((t) => {
    const card = document.createElement("div");
    card.className = "pr-card lv-" + t.risk_level;
    const drivers = t.drivers.map((d) =>
      `<li class="${/confirmed/.test(d) ? "confirm" : ""}">${escapeHtml(d)}</li>`).join("");
    const days = t.favorable_days.length
      ? `<div class="pr-days">${t.favorable_days.slice(0, 5)
          .map((d) => `<span class="pr-day">${d.slice(5)}</span>`).join("")}</div>` : "";
    card.innerHTML =
      `<div class="pr-card-top"><span class="pr-ic">${t.icon}</span>` +
      `<span class="pr-name">${escapeHtml(t.name)}<span class="pr-type">${t.type}</span></span>` +
      `<span class="pr-badge pr-${t.risk_level}">${t.risk_level}</span></div>` +
      `<div class="pr-score-bar"><div class="pr-score-fill" style="width:${t.score}%;` +
        `background:${RISK_FILL[t.risk_level]}"></div></div>` +
      `<ul class="pr-drivers">${drivers}</ul>` +
      days +
      `<div class="pr-action">🛡️ ${escapeHtml(t.action)}</div>` +
      treatmentHtml(t.treatment);
    box.appendChild(card);
  });
}

// ---- Irrigation scheduler --------------------------------------------------

function loadIrrigation(id) {
  const { soil, method } = state.irr;
  setLoading("irrigation", true);
  api.get(`/api/fields/${id}/irrigation?soil=${soil}&method=${method}`)
    .then((r) => { if (state.selectedId === id) renderIrrigation(r); })
    .catch(() => {
      if (state.selectedId === id)
        document.getElementById("irr-summary").textContent = "Irrigation schedule unavailable right now.";
    })
    .finally(() => { if (state.selectedId === id) setLoading("irrigation", false); });
}

function renderIrrigation(r) {
  document.getElementById("irr-summary").textContent = r.summary;
  const body = document.getElementById("irr-body");
  if (!r.available || !r.current) { body.style.display = "none"; return; }
  body.style.display = "";

  const c = r.current, p = r.params;
  document.getElementById("irr-deficit").textContent = c.deficit_mm.toFixed(0);
  const badge = document.getElementById("irr-status");
  badge.textContent = c.status.replace(/_/g, " ");
  badge.className = "irr-status-badge st-" + c.status;

  // Depletion bar: fill = Dr/TAW, dashed marker at the RAW trigger.
  const fillPct = Math.max(0, Math.min(100, (c.deficit_mm / p.taw_mm) * 100));
  const rawPct = Math.max(0, Math.min(100, (p.raw_mm / p.taw_mm) * 100));
  const fill = document.getElementById("irr-bar-fill");
  fill.style.width = fillPct + "%";
  fill.className = "irr-bar-fill" +
    (c.status === "irrigate_now" ? " crit" : c.status === "due_soon" ? " warn" : "");
  document.getElementById("irr-bar-raw").style.left = rawPct + "%";
  document.getElementById("irr-raw-lbl").textContent = `trigger ${p.raw_mm.toFixed(0)} mm`;

  const next = document.getElementById("irr-next");
  if (r.next_irrigation) {
    const n = r.next_irrigation;
    const when = n.days_from_now === 0 ? "today" : `in ${n.days_from_now} day(s) (${n.date})`;
    next.className = "irr-next" + (n.days_from_now === 0 ? " now" : "");
    next.innerHTML = `💧 Next irrigation <b>${when}</b> — apply ~${n.gross_mm.toFixed(0)} mm ` +
      `(${fmtN(n.volume_m3)} m³ for the field, at ${(p.efficiency * 100).toFixed(0)}% efficiency).`;
  } else {
    next.className = "irr-next";
    next.innerHTML = "✓ No irrigation needed in the next 7 days — rain / soil moisture cover demand.";
  }

  document.getElementById("irr-stats").innerHTML =
    `<div class="irr-stat"><div class="v">${c.etc_today_mm.toFixed(1)}</div><div class="k">mm/day use</div></div>` +
    `<div class="irr-stat"><div class="v">${r.interval_days ? r.interval_days.toFixed(0) : "—"}</div><div class="k">day interval</div></div>` +
    `<div class="irr-stat"><div class="v">${fmtN(c.daily_demand_m3)}</div><div class="k">m³/day need</div></div>`;

  const body2 = document.getElementById("irr-sched");
  body2.innerHTML = "";
  r.schedule.forEach((d) => {
    const dow = DOW[new Date(d.date + "T00:00:00").getDay()];
    const tr = document.createElement("tr");
    if (d.irrigate) tr.className = "irr-day-go";
    tr.innerHTML =
      `<td>${dow} ${d.date.slice(8)}</td><td>${d.etc_mm.toFixed(1)}</td>` +
      `<td>${d.rain_mm > 0 ? "💧" + d.rain_mm : "—"}</td><td>${d.deficit_mm.toFixed(0)} mm</td>` +
      `<td>${d.irrigate ? `<span class="irr-drop">💧${d.net_mm.toFixed(0)}mm</span>` : ""}</td>`;
    body2.appendChild(tr);
  });

  document.getElementById("irr-assume").textContent = r.assumptions;
}

document.getElementById("irr-soil").addEventListener("change", (e) => {
  state.irr.soil = e.target.value;
  if (state.selectedId != null) loadIrrigation(state.selectedId);
});
document.getElementById("irr-method").addEventListener("change", (e) => {
  state.irr.method = e.target.value;
  if (state.selectedId != null) loadIrrigation(state.selectedId);
});

// ---- Sentinel-1 radar (all-weather) ----------------------------------------

function renderRadar(rd) {
  state.radar = rd;
  document.getElementById("rd-summary").textContent = rd.summary;
  document.getElementById("rd-note").textContent = rd.note;
  const badge = document.getElementById("rd-status");
  badge.textContent = rd.available ? rd.rvi_status : "no data";

  const body = document.getElementById("rd-body");
  if (!rd.available || !rd.latest) { body.style.display = "none"; return; }
  body.style.display = "";

  const l = rd.latest;
  document.getElementById("rd-rvi").textContent = l.rvi != null ? l.rvi.toFixed(2) : "—";
  document.getElementById("rd-rvi-sub").textContent = rd.rvi_status;
  document.getElementById("rd-vv").textContent = l.vv_db != null ? l.vv_db.toFixed(1) : "—";
  document.getElementById("rd-vh").textContent = l.vh_db != null ? l.vh_db.toFixed(1) : "—";

  const flood = document.getElementById("rd-flood");
  flood.textContent = rd.flood && rd.flood.detected ? "🌊 " + rd.flood.detail : "";

  const gap = document.getElementById("rd-gap");
  gap.textContent = rd.cloud_gap_fill > 0
    ? `☁️→📡 ${rd.cloud_gap_fill} recent radar pass(es) saw the field through clouds that blocked optical NDVI.`
    : "";

  const soil = document.getElementById("rd-soil");
  soil.textContent = rd.soil_moisture ? `💧 Soil moisture ${rd.soil_moisture.trend} — ${rd.soil_moisture.detail}` : "";

  renderRadarChart(rd.series);
}

function renderRadarChart(series) {
  const labels = series.map((p) => p.date);
  if (state.radarChart) state.radarChart.destroy();
  const ctx = document.getElementById("radar-chart").getContext("2d");
  state.radarChart = new Chart(ctx, {
    data: {
      labels,
      datasets: [
        { type: "line", label: "RVI (vegetation)", yAxisID: "yR",
          data: series.map((p) => p.rvi), borderColor: "#3949ab",
          backgroundColor: "rgba(57,73,171,0.12)", fill: true, tension: 0.3, pointRadius: 2 },
        { type: "line", label: "VV (dB)", yAxisID: "yV",
          data: series.map((p) => p.vv_db), borderColor: "#fb8c00",
          borderDash: [4, 3], fill: false, tension: 0.3, pointRadius: 0 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: {
        yR: { position: "left", min: 0, max: 1, ticks: { font: { size: 10 } },
          title: { display: true, text: "RVI", font: { size: 9 } } },
        yV: { position: "right", grid: { drawOnChartArea: false }, ticks: { font: { size: 10 } },
          title: { display: true, text: "VV dB", font: { size: 9 } } },
        x: { ticks: { maxTicksLimit: 6, font: { size: 10 } } },
      },
      plugins: { legend: { labels: { font: { size: 10 }, boxWidth: 12 } } },
    },
  });
}

// ---- Field scouting log ----------------------------------------------------

const SCOUT_CATS = {
  pest: { icon: "🐛", color: "#e53935", label: "Pest" },
  disease: { icon: "🦠", color: "#8e24aa", label: "Disease" },
  weed: { icon: "🌿", color: "#6d4c41", label: "Weed" },
  water: { icon: "💧", color: "#1e88e5", label: "Water" },
  nutrient: { icon: "🧪", color: "#f9a825", label: "Nutrient" },
  damage: { icon: "⚠️", color: "#fb8c00", label: "Damage" },
  healthy: { icon: "✅", color: "#2e7d32", label: "Healthy" },
  other: { icon: "📌", color: "#757575", label: "Other" },
};

function loadScout(id) {
  setLoading("scout", true);
  api.get(`/api/fields/${id}/scout`)
    .then((list) => { if (state.selectedId === id) renderScoutLog(list); })
    .catch(() => {})
    .finally(() => { if (state.selectedId === id) setLoading("scout", false); });
}

function renderScoutLog(list) {
  const box = document.getElementById("scout-list");
  box.innerHTML = "";
  obsLayer.clearLayers();

  list.forEach((o) => {
    const cat = SCOUT_CATS[o.category] || SCOUT_CATS.other;
    const item = document.createElement("div");
    item.className = "sc-item";
    const thumb = o.has_photo
      ? `<img class="sc-thumb" src="${withKey(`/api/scout/${o.id}/photo`)}" alt="photo" title="Open photo">` : "<span></span>";
    item.innerHTML =
      `<span class="sc-cat-dot" style="background:${cat.color}">${cat.icon}</span>` +
      `<div class="sc-body">` +
        `<div class="sc-line"><b>${cat.label}</b>` +
          `<span class="sc-sev sev-${o.severity}">${o.severity}</span>` +
          `<span class="sc-date">${o.created_at.slice(0, 10)}</span></div>` +
        (o.note ? `<div class="sc-note">${escapeHtml(o.note)}</div>` : "") +
        `<div class="sc-gps" data-lat="${o.lat}" data-lon="${o.lon}">📍 ${o.lat.toFixed(5)}, ${o.lon.toFixed(5)}` +
        (o.source ? ` · ${escapeHtml(o.source)}` : "") + `</div>` +
      `</div>` +
      thumb +
      `<button class="sc-del" data-id="${o.id}" title="Delete">✕</button>`;

    item.querySelector(".sc-gps").onclick = () => map.flyTo([o.lat, o.lon], 17);
    if (o.has_photo) {
      item.querySelector(".sc-thumb").onclick = () =>
        window.open(withKey(`/api/scout/${o.id}/photo`), "_blank");
    }
    item.querySelector(".sc-del").onclick = () => deleteScout(o.id);
    box.appendChild(item);

    const marker = L.marker([o.lat, o.lon], {
      icon: L.divIcon({
        className: "obs-divicon",
        html: `<div class="obs-pin" style="background:${cat.color}"><span>${cat.icon}</span></div>`,
        iconSize: [26, 26], iconAnchor: [13, 26],
      }),
    }).bindPopup(
      `<b>${cat.label}</b> (${o.severity})<br>${escapeHtml(o.note || "—")}` +
      (o.has_photo ? `<br><img src="${withKey(`/api/scout/${o.id}/photo`)}" style="width:160px;margin-top:6px;border-radius:6px">` : "")
    );
    obsLayer.addLayer(marker);
  });
}

async function deleteScout(obsId) {
  if (!confirm("Delete this observation?")) return;
  await api.del(`/api/scout/${obsId}`);
  loadScout(state.selectedId);
}

// --- add-observation form ---
const scoutForm = document.getElementById("scout-form");

document.getElementById("scout-add-btn").onclick = () => {
  const showing = !scoutForm.classList.contains("hidden");
  if (showing) { scoutForm.classList.add("hidden"); return; }
  // Populate the "flagged zone" picker from the latest prescription.
  const zoneSel = document.getElementById("sc-zone");
  zoneSel.innerHTML = '<option value="">Pin to flagged zone…</option>';
  state.scoutPoints.forEach((s) => {
    const opt = document.createElement("option");
    opt.value = `${s.lat},${s.lon}`;
    opt.dataset.src = `zone-${s.n}`;
    opt.textContent = `Zone #${s.n} (${s.stress_level})`;
    zoneSel.appendChild(opt);
  });
  document.getElementById("sc-error").textContent = "";
  scoutForm.classList.remove("hidden");
};

document.getElementById("sc-cancel").onclick = () => scoutForm.classList.add("hidden");

document.getElementById("sc-gps").onclick = () => {
  if (!navigator.geolocation) { alert("GPS not available."); return; }
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      document.getElementById("sc-lat").value = pos.coords.latitude.toFixed(5);
      document.getElementById("sc-lon").value = pos.coords.longitude.toFixed(5);
      scoutForm.dataset.source = "gps";
    },
    () => alert("Could not get your location — enter coordinates or pick a flagged zone."),
    { enableHighAccuracy: true, timeout: 10000 }
  );
};

document.getElementById("sc-zone").onchange = (e) => {
  if (!e.target.value) return;
  const [lat, lon] = e.target.value.split(",");
  document.getElementById("sc-lat").value = parseFloat(lat).toFixed(5);
  document.getElementById("sc-lon").value = parseFloat(lon).toFixed(5);
  scoutForm.dataset.source = e.target.selectedOptions[0].dataset.src || "zone";
};

scoutForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = document.getElementById("sc-error");
  const lat = parseFloat(document.getElementById("sc-lat").value);
  const lon = parseFloat(document.getElementById("sc-lon").value);
  if (Number.isNaN(lat) || Number.isNaN(lon)) {
    err.textContent = "Set a location (GPS, a flagged zone, or type coordinates)."; return;
  }
  const fd = new FormData();
  fd.append("lat", lat); fd.append("lon", lon);
  fd.append("category", document.getElementById("sc-category").value);
  fd.append("severity", document.getElementById("sc-severity").value);
  fd.append("note", document.getElementById("sc-note").value);
  fd.append("source", scoutForm.dataset.source || "manual");
  const file = document.getElementById("sc-photo").files[0];
  if (file) fd.append("photo", file);

  err.textContent = "";
  const btn = document.getElementById("sc-save");
  btn.disabled = true; btn.textContent = "Saving…";
  try {
    const r = await fetch(`/api/fields/${state.selectedId}/scout`,
      { method: "POST", headers: authHeaders(), body: fd });
    if (!r.ok) throw new Error(await r.text());
    scoutForm.reset(); scoutForm.classList.add("hidden");
    delete scoutForm.dataset.source;
    loadScout(state.selectedId);
  } catch (ex) {
    err.textContent = "Could not save — " + (ex.message || "try again").slice(0, 120);
  } finally {
    btn.disabled = false; btn.textContent = "Save observation";
  }
});

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function renderWeather(w) {
  document.getElementById("w-summary").textContent = w.summary;
  const cur = document.getElementById("w-current");
  const fc = document.getElementById("w-forecast");
  const grid = document.querySelector(".agromet-grid");
  const alertsBox = document.getElementById("w-alerts");

  if (!w.available || !w.current) {
    cur.innerHTML = ""; fc.innerHTML = ""; alertsBox.innerHTML = "";
    grid.style.display = "none";
    return;
  }
  grid.style.display = "grid";

  const c = w.current;
  cur.innerHTML =
    `<span class="wc-icon">${c.icon}</span>` +
    `<div><div class="wc-temp">${Math.round(c.temp_c)}°C</div>` +
    `<div style="font-size:12px">${escapeHtml(c.description)}</div></div>` +
    `<div class="wc-meta" style="margin-left:auto;text-align:right">` +
    `💧 ${c.humidity}% humidity<br>🌬️ ${Math.round(c.wind_kph)} km/h wind</div>`;

  fc.innerHTML = "";
  w.forecast.forEach((d) => {
    const dow = DOW[new Date(d.date + "T00:00:00").getDay()];
    const rain = d.rain_mm >= 0.1
      ? `<div class="wf-rain">💧${d.rain_mm}mm</div>` : `<div class="wf-rain">&nbsp;</div>`;
    fc.innerHTML +=
      `<div class="wf-day"><div class="wf-dow">${dow}</div>` +
      `<div class="wf-ic">${d.icon}</div>` +
      `<div class="wf-t">${Math.round(d.tmax)}° <span class="lo">${Math.round(d.tmin)}°</span></div>` +
      `${rain}</div>`;
  });

  // Agro-met cards.
  const wb = w.water_balance;
  setCard("am-irr", wb ? wb.status : "—", wb ? wb.recommendation : "—",
    wb ? `b-${wb.status}` : "");
  const sp = w.spray_window;
  setCard("am-spray", sp && sp.found ? "open" : "none", sp ? sp.detail : "—",
    sp && sp.found ? "b-good" : "b-watch");
  const dz = w.disease_risk;
  setCard("am-dis", dz ? dz.level : "—", dz ? dz.detail : "—", dz ? `b-${dz.level}` : "");
  const gd = w.gdd;
  setCard("am-gdd", gd ? `${Math.round(gd.accumulated_7d)}` : "—",
    gd ? gd.detail : "—", "b-low");

  alertsBox.innerHTML = "";
  w.alerts.forEach((a) => {
    const div = document.createElement("div");
    div.className = `w-alert ${a.severity}`;
    div.innerHTML = `<b>${escapeHtml(a.title)}</b> — ${escapeHtml(a.detail)}`;
    alertsBox.appendChild(div);
  });
}

function setCard(prefix, badge, detail, badgeClass) {
  const b = document.getElementById(`${prefix}-badge`);
  b.textContent = badge;
  b.className = `am-badge ${badgeClass || ""}`;
  document.getElementById(`${prefix}-detail`).textContent = detail;
}

// ---- Yield estimate & benchmarking -----------------------------------------

const CONF_BADGE = { high: "b-good", medium: "b-watch", low: "b-watch", none: "b-high" };

function renderYield(y) {
  const badge = document.getElementById("y-conf");
  badge.textContent = `${y.estimate.confidence} confidence`;
  badge.className = "am-badge " + (CONF_BADGE[y.estimate.confidence] || "");
  document.getElementById("y-summary").textContent = y.summary;

  const body = document.getElementById("y-body");
  const e = y.estimate, b = y.benchmark, m = y.metrics;

  // No usable estimate — show the note, dim the numbers.
  if (e.confidence === "none") {
    body.classList.add("dim");
    document.getElementById("y-note").textContent = e.note;
    ["y-val", "y-total-t", "y-vs", "y-gap", "y-peak"].forEach(
      (id) => (document.getElementById(id).textContent = "—"));
    document.getElementById("y-range").textContent = "";
    document.getElementById("y-attain-pct").textContent = "—";
    document.getElementById("y-bar-fill").style.width = "0%";
    document.getElementById("y-peers").textContent = "";
    document.getElementById("y-revenue").textContent = "";
    document.getElementById("y-regional").textContent = "";
    document.getElementById("y-peak-date").textContent = "";
    return;
  }
  body.classList.remove("dim");

  document.getElementById("y-val").textContent = e.yield_qtl_acre.toFixed(1);
  document.getElementById("y-range").textContent =
    `range ${e.range_low_qtl_ha}–${e.range_high_qtl_ha} qtl/ha`;
  document.getElementById("y-total-t").textContent = e.total_tonnes.toFixed(1);

  document.getElementById("y-attain-pct").textContent = `${e.attainment_pct.toFixed(0)}%`;
  document.getElementById("y-bar-fill").style.width = `${Math.min(100, e.attainment_pct)}%`;

  const vs = document.getElementById("y-vs");
  if (b.vs_regional_pct != null) {
    const up = b.vs_regional_pct >= 0;
    vs.textContent = `${up ? "▲" : "▼"} ${Math.abs(b.vs_regional_pct).toFixed(0)}%`;
    vs.className = "big " + (up ? "y-vs-pos" : "y-vs-neg");
  } else { vs.textContent = "—"; vs.className = "big"; }
  document.getElementById("y-regional").textContent = `avg ${b.regional_avg_qtl_ha} qtl/ha`;
  document.getElementById("y-gap").textContent = b.yield_gap_qtl_ha.toFixed(0);
  document.getElementById("y-peak").textContent = m.peak_ndvi != null ? m.peak_ndvi.toFixed(2) : "—";
  document.getElementById("y-peak-date").textContent =
    m.peak_date ? `on ${m.peak_date}` : "";

  const peers = document.getElementById("y-peers");
  if (b.peers.count && b.peers.rank) {
    peers.textContent =
      `🏅 Ranked ${b.peers.rank} of ${b.peers.count + 1} among your ${escapeHtml(y.crop)} ` +
      `fields · peer avg ${b.peers.peer_avg_qtl_ha} qtl/ha`;
  } else { peers.textContent = ""; }

  document.getElementById("y-revenue").textContent =
    y.revenue_potential ? `Revenue potential ~₹${fmtN(y.revenue_potential)} at typical price` : "";
  document.getElementById("y-note").textContent = e.note;
}

// ---- Market prices & profit calculator -------------------------------------

const HA_PER_ACRE = 0.404686;
const mkState = { msp: null };
const fmtN = (n) => Math.round(n).toLocaleString("en-IN");

function renderMarket(m) {
  const badge = document.getElementById("mk-source");
  badge.textContent = m.data_source === "agmarknet" ? "live" : "demo";
  badge.className = "am-badge " + (m.data_source === "agmarknet" ? "b-good" : "b-watch");
  document.getElementById("mk-summary").textContent = m.summary;

  const ps = m.price_stats;
  document.getElementById("mk-avg").textContent = ps.modal_avg != null ? "₹" + fmtN(ps.modal_avg) : "—";
  document.getElementById("mk-range").textContent =
    ps.modal_min != null ? "₹" + fmtN(ps.modal_min) + "–" + fmtN(ps.modal_max) : "—";
  document.getElementById("mk-best").textContent = ps.best_market ? "best: " + ps.best_market : "";
  document.getElementById("mk-msp").textContent =
    m.economics.msp ? "₹" + fmtN(m.economics.msp) : "n/a";

  const list = document.getElementById("mk-markets-list");
  document.getElementById("mk-markets-sum").textContent = `Mandi prices (${ps.count})`;
  list.innerHTML = "";
  m.prices.slice(0, 8).forEach((p) => {
    const div = document.createElement("div");
    div.className = "mk-mrow";
    div.innerHTML =
      `<div><div class="mk-m-name">${escapeHtml(p.market)}</div>` +
      `<div class="mk-m-loc">${escapeHtml(p.district || p.state)} · ${p.date}</div></div>` +
      `<div><div class="mk-m-price">₹${fmtN(p.modal_price)}</div>` +
      `<div class="mk-m-range">${fmtN(p.min_price)}–${fmtN(p.max_price)}</div></div>`;
    list.appendChild(div);
  });

  // Prefill the calculator (defaults are per-hectare → convert to per-acre).
  mkState.msp = m.economics.msp;
  document.getElementById("mk-area").value = m.area_acre.toFixed(1);
  document.getElementById("mk-yield").value = (m.economics.yield_qtl_ha * HA_PER_ACRE).toFixed(1);
  document.getElementById("mk-price").value = Math.round(m.profit.price_used);
  document.getElementById("mk-cost").value = Math.round(m.economics.cost_ha * HA_PER_ACRE);
  recomputeProfit();
}

function recomputeProfit() {
  const area = parseFloat(document.getElementById("mk-area").value) || 0;
  const yld = parseFloat(document.getElementById("mk-yield").value) || 0;
  const price = parseFloat(document.getElementById("mk-price").value) || 0;
  const cost = parseFloat(document.getElementById("mk-cost").value) || 0;

  const revenue = area * yld * price;
  const totalCost = area * cost;
  const profit = revenue - totalCost;
  const perAcre = yld * price - cost;
  const breakeven = yld > 0 ? cost / yld : 0;
  const roi = totalCost > 0 ? (profit / totalCost) * 100 : 0;
  const msp = mkState.msp;

  let mspNote = "";
  if (msp) {
    if (price >= msp) {
      mspNote = `<div class="mk-msp-note">Price is ₹${fmtN(price - msp)}/qtl above MSP (₹${fmtN(msp)}/qtl).</div>`;
    } else {
      mspNote = `<div class="mk-msp-note below">Price is ₹${fmtN(msp - price)}/qtl below MSP (₹${fmtN(msp)}) — consider a government procurement centre.</div>`;
    }
  }

  document.getElementById("mk-results").innerHTML =
    `<div class="mk-net ${profit >= 0 ? "pos" : "neg"}">` +
      `<span class="mk-net-label">Estimated net ${profit >= 0 ? "profit" : "loss"}</span>` +
      `<span class="mk-net-val">₹${fmtN(Math.abs(profit))}</span>` +
      `<span class="mk-net-sub">₹${fmtN(Math.abs(perAcre))}/acre · ROI ${roi.toFixed(0)}%</span>` +
    `</div>` +
    `<div class="mk-breakdown">` +
      `<div class="kv"><span class="k">Revenue</span><span class="v">₹${fmtN(revenue)}</span></div>` +
      `<div class="kv"><span class="k">Total cost</span><span class="v">₹${fmtN(totalCost)}</span></div>` +
      `<div class="kv"><span class="k">Break-even</span><span class="v">₹${fmtN(breakeven)}/qtl</span></div>` +
      `<div class="kv"><span class="k">Price used</span><span class="v">₹${fmtN(price)}/qtl</span></div>` +
    `</div>` + mspNote;
}

["mk-yield", "mk-price", "mk-cost"].forEach((id) =>
  document.getElementById(id).addEventListener("input", recomputeProfit));

const ADV_ICONS = {
  irrigation: "💧", nutrition: "🧪", pest_disease: "🐛",
  growth: "🌱", harvest: "🌾", general: "ℹ️",
};
const VIGOR_META = {
  above: { label: "ahead of schedule", color: "#2e7d32" },
  on_track: { label: "on track", color: "#43a047" },
  below: { label: "below par", color: "#ef6c00" },
  unknown: { label: "uncertain", color: "#9e9e9e" },
};

function renderAdvisory(a) {
  document.getElementById("a-stage").textContent = a.growth_stage;
  document.getElementById("a-summary").textContent = a.summary;

  // Vigour bar: observed NDVI fill, coloured by how it compares to expected.
  const vm = VIGOR_META[a.vigor] || VIGOR_META.unknown;
  const vigorBox = document.getElementById("a-vigor");
  if (a.observed_ndvi != null) {
    const pct = Math.max(4, Math.min(100, a.observed_ndvi * 100));
    const exp = a.expected_ndvi != null
      ? ` vs&nbsp;~${a.expected_ndvi.toFixed(2)} expected` : "";
    vigorBox.innerHTML =
      `<span>Vigour <span class="vlabel" style="color:${vm.color}">${vm.label}</span></span>` +
      `<span class="track"><span class="fill" style="width:${pct}%;background:${vm.color}"></span></span>` +
      `<span style="color:var(--muted)">NDVI ${a.observed_ndvi.toFixed(2)}${exp}</span>`;
  } else {
    vigorBox.innerHTML = "";
  }

  const box = document.getElementById("a-items");
  box.innerHTML = "";
  a.items.forEach((it) => {
    const div = document.createElement("div");
    div.className = `adv-item p-${it.priority}`;
    div.innerHTML =
      `<div class="adv-icon">${ADV_ICONS[it.category] || "•"}</div>` +
      `<div>` +
        `<div class="adv-title">${escapeHtml(it.title)}` +
          (it.priority === "info" ? "" :
            `<span class="pri-tag p-${it.priority}">${it.priority}</span>`) +
        `</div>` +
        `<div class="adv-detail">${escapeHtml(it.detail)}</div>` +
      `</div>`;
    box.appendChild(div);
  });
}

// ---- Crop detection --------------------------------------------------------

const boldify = (s) => escapeHtml(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");

function renderCropDetect(cd) {
  const badge = document.getElementById("cd-conf");
  badge.textContent = cd.available ? cd.best_confidence : "no data";
  badge.className = "cd-badge c-" + (cd.available ? cd.best_confidence : "none");
  document.getElementById("cd-summary").innerHTML = boldify(cd.summary);

  const body = document.getElementById("cd-body");
  if (!cd.available || !cd.best) { body.style.display = "none"; return; }
  body.style.display = "";

  const differs = cd.best !== (cd.current_crop || "").toLowerCase();
  document.getElementById("cd-best").innerHTML =
    `<span class="cd-crop">${escapeHtml(cd.best)}</span>` +
    (differs
      ? `<button class="cd-apply" id="cd-apply-btn">Use this crop</button>`
      : `<span class="cd-applied">✓ current crop</span>`);
  if (differs) {
    document.getElementById("cd-apply-btn").onclick = () => applyCrop(cd.best);
  }

  const box = document.getElementById("cd-candidates");
  box.innerHTML = "";
  cd.candidates.forEach((c) => {
    const div = document.createElement("div");
    div.className = "cd-cand";
    div.innerHTML =
      `<div class="cd-cand-top"><span class="cd-cand-name">${escapeHtml(c.crop)}</span>` +
      `<span class="cd-cand-score">${Math.round(c.score * 100)}% · ${c.confidence}</span></div>` +
      `<div class="cd-bar"><div class="cd-bar-fill" style="width:${Math.round(c.score * 100)}%"></div></div>` +
      `<div class="cd-reasons">${escapeHtml(c.reasons.join(" · "))}</div>`;
    box.appendChild(div);
  });
}

async function applyCrop(crop) {
  const id = state.selectedId;
  const btn = document.getElementById("cd-apply-btn");
  if (btn) { btn.disabled = true; btn.textContent = "Saving…"; }
  try {
    await api.patch(`/api/fields/${id}`, { crop });
    // Update local labels without a full reload.
    const f = state.fields.find((x) => x.id === id);
    if (f) f.crop = crop;
    if (f) {
      document.getElementById("d-meta").textContent = fieldMeta({ ...f, crop });
      const li = [...document.querySelectorAll("#field-list li")].find((el) => Number(el.dataset.id) === id);
      const meta = li && li.querySelector(".fmeta");
      if (meta) meta.textContent = `${crop} · ${f.season} · ${f.area_ha.toFixed(2)} ha`;
    }
    // Re-run crop-dependent analyses with the new crop.
    loadDetails(id);
    loadPrescription(id);
  } catch {
    if (btn) { btn.disabled = false; btn.textContent = "Use this crop"; }
  }
}

function renderReport(r) {
  const color = STATUS_COLORS[r.status] || STATUS_COLORS.unknown;

  document.getElementById("d-ndvi").textContent =
    r.latest_ndvi != null ? r.latest_ndvi.toFixed(2) : "—";
  document.getElementById("d-date").textContent =
    r.latest_date ? `on ${r.latest_date}` : "no clear scene";

  const statusEl = document.getElementById("d-status");
  statusEl.textContent = r.status;
  statusEl.className = `big status-badge s-${r.status}`;
  document.getElementById("d-trend").textContent = `trend: ${r.trend}`;

  // Update sidebar dot colour.
  const dot = document.querySelector(`[data-dot="${r.field_id}"]`);
  if (dot) dot.style.background = color;

  const alerts = document.getElementById("d-alerts");
  alerts.innerHTML = "";
  r.alerts.forEach((text) => {
    const div = document.createElement("div");
    let cls = "alert";
    if (/normal|no action/i.test(text)) cls += " ok";
    if (/bare|severely|sharply|falling/i.test(text)) cls += " bad";
    div.className = cls;
    div.textContent = text;
    alerts.appendChild(div);
  });

  // Chart lives in the full view; only draw it while that view is visible
  // (Chart.js sizes to a zero-width canvas if the container is hidden).
  state.report = r;
  if (document.getElementById("detail").classList.contains("expanded")) {
    renderChart(r.series);
  }
}

// Which vegetation indices are plotted (toggled by the button group).
const IDX_META = {
  ndvi: { label: "NDVI", color: "#2e7d32", fill: true },
  ndre: { label: "NDRE (red-edge)", color: "#8e24aa", fill: false },
  savi: { label: "SAVI", color: "#f9a825", fill: false },
  evi: { label: "EVI", color: "#00897b", fill: false },
  ndwi: { label: "NDWI", color: "#1e88e5", fill: false, dash: [4, 3] },
};
const activeIdx = new Set(["ndvi"]);

function renderChart(series) {
  const labels = series.map((p) => p.date);
  const datasets = [...activeIdx].map((k) => {
    const m = IDX_META[k];
    return {
      label: m.label,
      data: series.map((p) => p[k]),
      borderColor: m.color,
      backgroundColor: m.fill ? "rgba(46,125,50,0.12)" : "transparent",
      fill: !!m.fill,
      borderDash: m.dash || [],
      tension: 0.3, spanGaps: true, pointRadius: m.fill ? 2 : 0,
    };
  });

  if (state.chart) state.chart.destroy();
  const ctx = document.getElementById("ndvi-chart").getContext("2d");
  state.chart = new Chart(ctx, {
    type: "line",
    data: { labels, datasets },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: {
        y: { min: -0.4, max: 1, ticks: { font: { size: 10 } } },
        x: { ticks: { maxTicksLimit: 6, font: { size: 10 } } },
      },
      plugins: { legend: { labels: { font: { size: 11 }, boxWidth: 12 } } },
    },
  });
}

document.getElementById("idx-toggle").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-idx]");
  if (!btn) return;
  const k = btn.dataset.idx;
  if (activeIdx.has(k)) {
    if (activeIdx.size === 1) return;   // keep at least one line
    activeIdx.delete(k);
  } else {
    activeIdx.add(k);
  }
  btn.classList.toggle("on", activeIdx.has(k));
  if (state.report) renderChart(state.report.series);
});

// ---- Damage / insurance claim ----------------------------------------------

function renderDamage(d) {
  const badge = document.getElementById("dmg-badge");
  const ev = d.event;
  badge.textContent = d.detected ? ev.severity : "no damage";
  badge.className = "dmg-badge" + (d.detected ? " d-" + ev.severity : "");
  document.getElementById("dmg-summary").textContent = d.summary;

  const box = document.getElementById("dmg-evidence");
  box.innerHTML = "";
  (d.evidence || []).forEach((line) => {
    const div = document.createElement("div");
    div.className = "dmg-ev";
    div.textContent = line;
    box.appendChild(div);
  });

  const btn = document.getElementById("dmg-claim-btn");
  btn.removeAttribute("href");
  btn.onclick = (e) => { e.preventDefault();
    downloadPdf(`/api/fields/${d.field_id}/claim.pdf`, `damage_claim_${d.field_id}.pdf`)
      .catch(() => alert("Could not generate the report.")); };
  btn.textContent = d.detected
    ? "⬇ Download claim report (PDF)"
    : "⬇ Download 'no damage' certificate (PDF)";
}

// ---- Multi-year season history ---------------------------------------------

function loadHistory(id) {
  const years = document.getElementById("hist-years").value;
  setLoading("history", true);
  api.get(`/api/fields/${id}/history?years=${years}`)
    .then((h) => { if (state.selectedId === id) renderHistory(h); })
    .catch(() => {
      document.getElementById("hist-summary").textContent = "Archive unavailable right now.";
    })
    .finally(() => { if (state.selectedId === id) setLoading("history", false); });
}

function renderHistory(h) {
  document.getElementById("hist-summary").textContent = h.summary;
  document.getElementById("hist-stats").innerHTML =
    `<div class="stat-cell"><span class="label">Seasons</span>` +
      `<span class="big">${h.seasons_found}</span><span class="sub">on record</span></div>` +
    `<div class="stat-cell"><span class="label">Your avg</span>` +
      `<span class="big">${h.avg_yield_qtl_ha ?? "—"}</span><span class="sub">qtl/ha</span></div>` +
    `<div class="stat-cell"><span class="label">Regional avg</span>` +
      `<span class="big">${h.regional_avg_qtl_ha}</span><span class="sub">qtl/ha</span></div>`;

  const box = document.getElementById("hist-seasons");
  box.innerHTML = "";
  h.seasons.forEach((s) => {
    const isBest = s.label === h.best, isWorst = s.label === h.worst;
    const cls = s.ongoing ? "ongoing" : isBest ? "best" : isWorst ? "worst" : "";
    const tag = s.ongoing ? '<span class="hs-tag ongoing">ongoing</span>'
      : isBest ? '<span class="hs-tag best">best</span>'
      : isWorst ? '<span class="hs-tag worst">weakest</span>' : "";
    const row = document.createElement("div");
    row.className = "hs-row " + cls;
    row.innerHTML =
      `<div><div class="hs-label">${escapeHtml(s.label)}${tag}</div>` +
      `<div class="hs-meta">sown ${s.start} · peak ${s.peak_ndvi.toFixed(2)} on ${s.peak_date} · ${s.duration_days}d</div></div>` +
      `<div class="hs-yield">${s.yield_qtl_ha} qtl/ha</div>`;
    box.appendChild(row);
  });
}

document.getElementById("hist-years").addEventListener("change", () => {
  if (state.selectedId != null) loadHistory(state.selectedId);
});

async function loadNdviImage(id, source) {
  const box = document.getElementById("ndvi-image-box");
  if (source !== "copernicus") { box.classList.add("hidden"); return; }
  const img = document.getElementById("ndvi-image");
  img.src = withKey(`/api/fields/${id}/ndvi-image?t=${Date.now()}`);
  img.onload = () => box.classList.remove("hidden");
  img.onerror = () => box.classList.add("hidden");
}

// ---- Form + actions --------------------------------------------------------

document.getElementById("field-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.drawnGeometry) return;
  const form = e.target;
  const payload = {
    name: form.name.value.trim(),
    crop: form.crop.value,
    season: form.season.value,
    owner: form.owner.value.trim(),
    phone: form.phone.value.trim(),
    seed_variety: form.seed_variety.value.trim(),
    sowing_date: form.sowing_date.value,       // "" or YYYY-MM-DD from <input type=date>
    geometry: state.drawnGeometry,
  };
  const ds = document.getElementById("draw-status");
  const saveBtn = document.getElementById("save-btn");
  saveBtn.disabled = true;
  let created;
  try {
    created = await api.post("/api/fields", payload);
  } catch (err) {
    // Keep the drawn boundary and form so the farmer can fix and retry.
    ds.textContent = apiErrorMessage(err);
    ds.className = "draw-status error";
    saveBtn.disabled = false;
    return;
  }
  if (payload.phone) rememberPhone(payload.phone);

  // Reset the draw state.
  if (state.drawnLayer) drawnItems.removeLayer(state.drawnLayer);
  state.drawnLayer = null; state.drawnGeometry = null;
  form.reset();
  ds.textContent = "No boundary drawn yet."; ds.className = "draw-status";

  await loadFields();
  selectField(created.id);
});

document.getElementById("detail-close").onclick = () => {
  collapseDetail();
  document.getElementById("detail").classList.add("hidden");
  document.querySelectorAll("#field-list li").forEach((li) => li.classList.remove("active"));
  state.selectedId = null;
  clearZones();
};

document.getElementById("delete-btn").onclick = async () => {
  if (!state.selectedId) return;
  if (!confirm("Delete this field and its monitoring data?")) return;
  await api.del(`/api/fields/${state.selectedId}`);
  collapseDetail();
  document.getElementById("detail").classList.add("hidden");
  state.selectedId = null;
  clearZones();
  await loadFields();
};

// "wheat · rabi · 1.83 ha · PBW 343 · sown 15 Nov 2026 · Ravi Kumar"
function fieldMeta(f) {
  const bits = [f.crop, f.season, `${Number(f.area_ha).toFixed(2)} ha`];
  if (f.seed_variety) bits.push(f.seed_variety);
  if (f.sowing_date) bits.push(`sown ${formatSowing(f.sowing_date)}`);
  if (f.owner) bits.push(f.owner);
  return bits.join(" · ");
}

function formatSowing(iso) {
  const d = new Date(iso + "T00:00:00");
  if (isNaN(d)) return iso;
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ---- Boot ------------------------------------------------------------------

(async function init() {
  await loadStatus();
  await loadFields();
})();

// ---- Farm credit-readiness --------------------------------------------------

function renderCredit(c) {
  const grade = document.getElementById("cr-grade");
  grade.textContent = c.available ? `Grade ${c.grade} · ${c.grade_label}` : "insufficient record";
  grade.className = "cr-grade" + (c.available ? " g-" + c.grade : "");
  document.getElementById("cr-summary").textContent = c.summary;
  document.getElementById("cr-score").textContent = c.available ? Math.round(c.score) : "—";
  document.getElementById("cr-bar-fill").style.width = (c.available ? c.score : 0) + "%";

  const box = document.getElementById("cr-components");
  box.innerHTML = "";
  (c.components || []).forEach((k) => {
    const d = document.createElement("div");
    d.className = "cr-comp";
    d.innerHTML =
      `<div class="cr-comp-top"><span>${escapeHtml(k.name)} <span class="w">${k.weight}%</span></span>` +
      `<span>${Math.round(k.score)}</span></div>` +
      `<div class="cr-comp-bar"><div class="cr-comp-fill" style="width:${k.score}%"></div></div>` +
      `<div class="cr-comp-detail">${escapeHtml(k.detail)}</div>`;
    box.appendChild(d);
  });

  document.getElementById("cr-kcc").innerHTML = c.available
    ? `🏦 <b>Indicative KCC entitlement: ₹${fmtN(c.kcc_entitlement)}</b><br>` +
      `Scale of Finance ₹${fmtN(c.sof_per_ha)}/ha × ${c.area_ha} ha, +10% post-harvest +20% upkeep. ` +
      `What you may <i>apply</i> for — the bank decides the sanction.`
    : "";
  const crBtn = document.getElementById("cr-pdf");
  crBtn.removeAttribute("href");
  crBtn.onclick = (e) => { e.preventDefault();
    downloadPdf(`/api/fields/${c.field_id}/credit.pdf`, `farm_credit_${c.field_id}.pdf`)
      .catch(() => alert("Could not generate the report.")); };
}

// ---- Tabbed detail dashboard ------------------------------------------------

function setTab(tab) {
  state.tab = tab;
  document.querySelectorAll("#detail-tabs button").forEach((b) =>
    b.classList.toggle("on", b.dataset.tab === tab));
  document.querySelectorAll("#detail-full > [data-tab]").forEach((el) =>
    el.classList.toggle("tab-hidden", el.dataset.tab !== tab));

  // Charts can't size themselves while hidden — redraw when their tab appears.
  if (tab === "health") {
    if (state.report) renderChart(state.report.series);
    if (state.radar) renderRadarChart(state.radar.series);
  }
}

document.getElementById("detail-tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-tab]");
  if (b) setTab(b.dataset.tab);
});

// ---- Top status cards: weather + pest --------------------------------------

function renderWeatherCard(w) {
  const temp = document.getElementById("c-w-temp");
  const icon = document.getElementById("c-w-icon");
  const sub = document.getElementById("c-w-sub");
  if (!w.available || !w.current) {
    temp.textContent = "—"; icon.textContent = ""; sub.textContent = "unavailable";
    return;
  }
  const c = w.current;
  icon.textContent = c.icon;
  temp.textContent = `${Math.round(c.temp_c)}°C`;
  sub.textContent = `${c.description} · 💧${c.humidity}% · 🌬️${Math.round(c.wind_kph)} km/h`;
}

function renderPestCard(pr) {
  const lvl = document.getElementById("c-p-level");
  const sub = document.getElementById("c-p-sub");
  if (!pr.available) { lvl.textContent = "—"; lvl.className = "big"; sub.textContent = "unavailable"; return; }
  lvl.textContent = pr.overall_level;
  lvl.className = "big p-" + pr.overall_level;
  const top = (pr.threats || [])[0];
  sub.textContent = pr.overall_level === "low"
    ? "routine scouting is enough"
    : (top ? `watch: ${top.name}` : "elevated risk");
}

// Loaded on field select (not just on expand) so the top cards fill in the
// compact sidebar; the same payload also drives the full detail panels.
function loadWeather(id) {
  setLoading("weather", true);
  api.get(`/api/fields/${id}/weather`)
    .then((w) => { if (state.selectedId === id) { renderWeather(w); renderWeatherCard(w); } })
    .catch(() => {
      if (state.selectedId === id)
        document.getElementById("w-summary").textContent = "Weather unavailable right now.";
    })
    .finally(() => { if (state.selectedId === id) setLoading("weather", false); });
}

function loadPest(id) {
  setLoading("pest", true);
  api.get(`/api/fields/${id}/pest-risk`)
    .then((pr) => { if (state.selectedId === id) { renderPestRisk(pr); renderPestCard(pr); } })
    .catch(() => {
      if (state.selectedId === id)
        document.getElementById("pr-summary").textContent = "Pest/disease assessment unavailable.";
    })
    .finally(() => { if (state.selectedId === id) setLoading("pest", false); });
}


// "Show my fields": list the fields saved under a mobile number.
document.getElementById("my-fields-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = e.target.phone;
  const msg = document.getElementById("my-fields-msg");
  const digits = input.value.replace(/\D/g, "").slice(-10);
  if (digits.length !== 10) { msg.textContent = "Enter a 10-digit mobile number."; return; }
  const found = await api.get(`/api/fields?phone=${digits}`).catch(() => null);
  if (found === null) { msg.textContent = "Could not look up that number — try again."; return; }
  if (!found.length) { msg.textContent = "No fields saved under that number yet."; return; }
  rememberPhone(digits);
  input.value = "";
  msg.textContent = `Showing ${found.length} field${found.length === 1 ? "" : "s"} for ${digits}.`;
  await loadFields();
});
