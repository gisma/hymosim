"use strict";
// Burgwaldhydro workspace: rainfall events, guided runs, results, comparison, monitoring, data status.

const state = {case: "station_demo", catchments: [], products: [], standard: null, checkedProducts: new Set(), jobs: [], selected: new Set(), network: null, devices: []};
const withCase = (path, c = state.case) => path + (path.includes("?") ? "&" : "?") + "case=" + encodeURIComponent(c);
const stationOf = c => (c || state.case).replace(/^station_/, "").replace(/_/g, " ");

async function api(path, options) {
  const r = await workspaceFetch(path, options);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || r.statusText);
  return body;
}
const post = (path, body) => api(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
async function frame(path) { const r = await workspaceFetch(path); if (!r.ok) throw new Error("Frame unavailable"); return new Float32Array(await r.arrayBuffer()); }

// ------------------------------------------------------------------ tabs
document.querySelectorAll(".tabs button").forEach(b => b.addEventListener("click", () => openTab(b.dataset.tab)));
function openTab(name) {
  if (!document.querySelector(`.tabs button[data-tab="${name}"]`)) return;
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  document.querySelectorAll(".tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
  document.querySelectorAll(".panel").forEach(p => p.hidden = p.id !== "tab-" + name);
  if (name === "events") loadEvents();
  if (name === "simulate") loadEvents().then(fillProducts);
  if (name === "runs") loadRuns();
  if (name === "compare") drawComparison();
  if (name === "network") { state.network = null; loadNetwork(); loadDevices(); }
  if (name === "pipeline") loadPipeline();
}
document.addEventListener("workspace-help-navigate", event => {
  openTab(event.detail);
  document.querySelector(`.tabs [data-tab="${event.detail}"]`)?.focus();
});
window.addEventListener("hashchange", () => {
  const tab = location.hash.slice(1);
  openTab(tab);
});

// ------------------------------------------------------------------ charts
// ------------------------------------------------------------------ rainfall events
const STATION_PARAMS = {
  nearest: [], idw: [["power", T("Power"), 2, 0.5, 4, 0.5], ["neighbours", T("Neighbours"), 4, 1, 20, 1], ["radius_km", T("Radius (km)"), 50, 5, 150, 5]],
  ordinary_kriging: [["model", T("Variogram"), ["exponential", "spherical"]], ["neighbours", T("Neighbours"), 16, 3, 40, 1], ["radius_km", T("Radius (km)"), 50, 5, 150, 5]],
  ked: [["model", T("Variogram"), ["exponential", "spherical"]], ["neighbours", T("Neighbours"), 16, 4, 40, 1], ["radius_km", T("Radius (km)"), 50, 5, 150, 5]],
};
const RADAR_PARAMS = {nearest: [], bilinear: []};
const ICON_PARAMS = {triangle: []};
const paramsFor = src => src === "stations" ? STATION_PARAMS : src.startsWith("icon_") ? ICON_PARAMS : RADAR_PARAMS;
const evForm = $("ev-form");
function evMethods() {
  const src = evForm.source.value, table = paramsFor(src), sel = $("ev-method"), prev = sel.value;
  sel.replaceChildren(...Object.keys(table).map(k => option(() => (METHOD_LABEL[k]), k)));
  if (table[prev]) sel.value = prev; else if (src === "stations") sel.value = "ordinary_kriging";
  evParams();
}
function evParams() {
  const src = evForm.source.value, m = $("ev-method").value, spec = paramsFor(src)[m] || [];
  $("ev-params").replaceChildren(...spec.map(([key, label, def, lo, hi, step]) => {
    const l = make("label", () => (appI18n.known(label))); let input;
    if (Array.isArray(def)) { input = make("select"); def.forEach(v => input.append(option(() => uiLabel(v), v))); }
    else { input = make("input"); input.type = "number"; input.value = def; input.min = lo; input.max = hi; input.step = step; }
    input.name = "p_" + key;
    input.dataset.help = {power: "power", neighbours: "neighbours", radius_km: "radius", model: "variogram"}[key];
    l.append(input);
    return l;
  }));
  workspaceHelp.attach($("ev-params"));
}
evForm.addEventListener("change", e => { if (e.target.name === "source") evMethods(); if (e.target.id === "ev-method") evParams(); });
evForm.addEventListener("submit", async e => {
  e.preventDefault();
  const f = new FormData(evForm), parameters = {};
  for (const [k, v] of f.entries()) if (k.startsWith("p_")) parameters[k.slice(2)] = isNaN(Number(v)) ? v : Number(v);
  try {
    const t = await post("/api/tasks", {task: "build_event", params: {start: f.get("start"), end: f.get("end"), source: f.get("source"), method: f.get("method"), parameters, fetch: f.get("fetch") === "on", case: state.case}});
    uiText($("ev-status"), () => (T("Queued: {v0}. The list updates when the worker has finished.", {v0: (taskLabel(t))})));
    watchTask(t.id, () => loadEvents(), $("ev-status"));
  } catch (err) { uiText($("ev-status"), () => (appI18n.error(err.message))); }
});
async function watchTask(id, done, statusEl) {
  const list = await api("/api/tasks").catch(() => []); const t = list.find(x => x.id === id);
  if (t && ["queued", "running"].includes(t.status)) { if (statusEl) uiText(statusEl, () => (`${taskLabel(t)}: ${uiLabel(t.status)}${t.status === "queued" ? String(T(" (is the worker running?)")) : "…"}`)); setTimeout(() => watchTask(id, done, statusEl), 2000); return; }
  if (statusEl && t) {
    const detail = t.message || (t.log_tail || "").trim().split("\n").slice(-2).join(" ");
    uiText(statusEl, () => (`${taskLabel(t)}: ${uiLabel(t.status)}` + (t.status === "failed" && detail ? ` — ${taskMessage(detail)}` : "")));
  }
  if (done) done(t);
}

async function loadEvents() {
  const r = await api(withCase("/api/events")).catch(() => ({products: []}));
  $("ev-fetch").hidden = !!r.shared_weather;
  evForm.elements.fetch.disabled = !!r.shared_weather;
  state.products = r.products; state.standard = r.standard_day;
  const sd = r.standard_day;
  if (sd) {
    uiText($("sd-title"), () => (T("{v0} · station {v1}", {v0: appI18n.known(sd.title), v1: stationOf(state.case)})));
    uiText($("sd-purpose"), () => (T("{v0} Event {v1}–{v2} UTC.", {v0: appI18n.known(sd.purpose), v1: utc(sd.event.start), v2: hm(sd.event.end + ":00")})));
    let allReady = true;
    for (const [model, m] of Object.entries(sd.models)) {
      const run = m.run, ready = r.products.some(p => p.id === run.event_product); allReady = allReady && ready;
      uiText($("sd-" + model), () => (T("Intervals {v0}–{v1} ({v2} min), infiltration {v3} mm/h. {v4}", {v0: run.event_start, v1: run.event_start + run.event_steps - 1, v2: run.event_steps * 5, v3: run.infiltration, v4: appI18n.known(m.note)})));
      document.querySelector(`[data-sd="${model}"]`).disabled = !ready;
    }
    uiText($("sd-status"), () => (allReady ? T("Rainfall products ready.") : T("Prepare the rainfall products first.")));
  }
  if (!state.checkedProducts.size && r.products.length) r.products.slice(0, 3).forEach(p => state.checkedProducts.add(p.id));
  const tb = $("ev-table").querySelector("tbody"); tb.replaceChildren();
  const groups = {}; r.products.forEach(p => (groups[p.event] = groups[p.event] || []).push(p));
  Object.values(groups).forEach(list => {
    const station = list.filter(p => p.loocv); const best = station.length ? station.reduce((a, b) => a.loocv.rmse_mm < b.loocv.rmse_mm ? a : b).id : null;
    list.forEach(p => {
      const tr = make("tr", undefined, state.checkedProducts.has(p.id) ? "sel" : "");
      const cb = make("input"); cb.type = "checkbox"; cb.checked = state.checkedProducts.has(p.id);
      appI18n.set(cb, () => (T("Compare {v0} {v1} for {v2} UTC", {v0: SOURCE_LABEL[p.source] || p.source, v1: METHOD_LABEL[p.method], v2: utc(p.start_utc)})), "aria-label");
      cb.onchange = () => { cb.checked ? state.checkedProducts.add(p.id) : state.checkedProducts.delete(p.id); drawProducts(); tr.className = cb.checked ? "sel" : ""; };
      const c0 = make("td"); c0.append(cb);
      const params = () => Object.entries(p.parameters || {}).map(([k, v]) => `${uiLabel(k)} ${typeof v === "number" ? fmt(v) : uiLabel(v)}`).join(", ");
      const name = make("td"); name.append(make("strong", () => (`${SOURCE_LABEL[p.source] || p.source} · ${METHOD_LABEL[p.method]}`))); if (params()) name.append(make("div", () => params(), "muted"));
      if (p.variogram && p.variogram.fitted) name.append(make("div", () => (T("variogram {v0}, range {v1} km, nugget {v2} %", {v0: uiLabel(p.variogram.model), v1: fmt(p.variogram.range_m / 1000, 1), v2: fmt(p.variogram.nugget * 100, 0)})), "muted"));
      const rm = make("td", () => (p.loocv ? fmt(p.loocv.rmse_mm, 3) : "—"), "num"); if (p.id === best && station.length > 1) { rm.append(" "); rm.append(make("span", () => (T("best")), "pill best")); }
      const open = make("td"); const a = make("button", () => (T("Map")), "btn secondary"); a.type = "button"; a.onclick = () => openProductMap(p.id); open.append(a);
      tr.append(c0, make("td", () => (`${utc(p.start_utc)} – ${hm(p.end_utc)}`)), name, make("td", () => (fmt(p.mean_depth_mm, 2)), "num"), make("td", () => (fmt(p.volume_m3, 0)), "num"), rm, make("td", () => (p.loocv ? fmt(p.loocv.bias_mm, 4) : "—"), "num"), open);
      tb.append(tr);
    });
  });
  if (!r.products.length) { const tr = make("tr"); tr.append(make("td", () => (T("No products for station {v0} yet. Prepare the standard day or fetch an event.", {v0: stationOf(state.case)})))); tb.append(tr); }
  drawProducts();
}
function drawProducts() {
  const ps = state.products.filter(p => state.checkedProducts.has(p.id));
  const series = ps.map((p, i) => ({x: p.series.end_utc.map(t => Date.parse(t) - 150000), y: p.series.mean_mm, color: PALETTE[i % PALETTE.length], bars: 300000, barIndex: i}));
  chart($("ev-hyeto"), series, {xlabel: timeLabel, ytitle: T("catchment mean (mm / 5 min)"), barGroups: ps.length, empty: T("Tick products in the table")});
  chart($("ev-cum"), ps.map((p, i) => { let s = 0; return {x: p.series.end_utc.map(t => Date.parse(t)), y: p.series.mean_mm.map(v => s += v), color: PALETTE[i % PALETTE.length]}; }), {xlabel: timeLabel, ytitle: T("cumulative (mm)")});
  $("ev-legend").replaceChildren(...ps.map((p, i) => { const s = make("span"); const d = make("i"); d.style.background = PALETTE[i % PALETTE.length]; s.append(d, make("span", () => `${SOURCE_LABEL[p.source] || p.source} · ${METHOD_LABEL[p.method]} · ${fmt(p.mean_depth_mm, 1)} mm`)); return s; }));
}
$("ev-refresh").addEventListener("click", loadEvents);
$("sd-prepare").addEventListener("click", async () => {
  try { const ts = await post("/api/standard-day", {action: "prepare", case: state.case}); uiText($("sd-status"), () => (T("Queued {v0} preparation tasks.", {v0: ts.length}))); ts.forEach(t => watchTask(t.id, () => loadEvents(), $("sd-status"))); }
  catch (e) { uiText($("sd-status"), () => (appI18n.error(e.message))); }
});
document.querySelectorAll("[data-sd]").forEach(b => b.addEventListener("click", async () => {
  try { const js = await post("/api/standard-day", {action: "run", model: b.dataset.sd, case: state.case}); uiText($("sd-status"), () => (T("Queued {v0} standard day ({v1}). See “Runs and results”.", {v0: MODEL[b.dataset.sd], v1: js[0].id.slice(0, 8)}))); js.forEach(j => state.selected.add(j.id)); }
  catch (e) { uiText($("sd-status"), () => (appI18n.error(e.message))); }
}));

const RAIN_STOPS = [[0, [255, 255, 255, 0]], [0.05, [214, 234, 248, 210]], [0.3, [116, 176, 226, 230]], [1, [33, 102, 172, 240]], [2.5, [106, 52, 160, 250]], [5, [200, 30, 120, 255]]];
const evMap = new MapView($("ev-map"));
let evPlayer = null;
async function openProductMap(id) {
  const d = await api(withCase("/api/event/" + id)); state.mapProduct = d; state.grids[state.case] = d.grid;
  uiText($("ev-map-title"), () => (T("Rain field · {v0} · {v1}", {v0: SOURCE_LABEL[d.source] || d.source, v1: METHOD_LABEL[d.method]})));
  const vg = d.variogram && d.variogram.fitted ? T(" Variogram {v0}: range {v1} km, nugget {v2} % of sill, from {v3} rainy intervals.", {v0: uiLabel(d.variogram.model), v1: fmt(d.variogram.range_m / 1000, 1), v2: fmt(d.variogram.nugget * 100, 0), v3: d.variogram.intervals_used}) : "";
  uiText($("ev-map-note"), () => (T("{v0} – {v1} UTC · {v2} intervals.{v3}", {v0: utc(d.start_utc), v1: hm(d.end_utc), v2: d.intervals, v3: vg})));
  const s = $("ev-time"); s.max = d.frames.times.length - 1; s.value = Math.max(0, d.series_peak ?? peakIndex(d)); showProductFrame();
  scaleBar($("ev-scale"), RAIN_STOPS, "mm / 5 min", T("Rain"));
  document.querySelector("#tab-events .mapbox").scrollIntoView({behavior: "smooth", block: "nearest"});
}
function peakIndex(d) { const v = d.intervals_table.map(r => Number(r.catchment_mean_mm)); return v.indexOf(Math.max(...v)); }
async function showProductFrame() {
  const d = state.mapProduct; if (!d) return; const i = Number($("ev-time").value), row = d.intervals_table[i];
  uiText($("ev-time-label"), () => ((T("{v0}–{v1} · mean {v2} mm", {v0: utc(row.start_utc), v1: hm(row.end_utc), v2: fmt(Number(row.catchment_mean_mm), 3)})) + (row.stations ? T(" · {v0} stations", {v0: row.stations}) : "")));
  evMap.setRaster(d.grid, await frame(withCase(`/api/event/${d.event}/${d.product}/frame/${i}`, d.case)), ramp(RAIN_STOPS), "mm / 5 min");
}
$("ev-time").addEventListener("input", showProductFrame);
$("ev-play").addEventListener("click", () => {
  if (evPlayer) { clearInterval(evPlayer); evPlayer = null; uiText($("ev-play"), () => ("▶")); return; }
  uiText($("ev-play"), () => ("❚❚")); evPlayer = setInterval(() => { const s = $("ev-time"); s.value = (Number(s.value) + 1) % (Number(s.max) + 1); showProductFrame(); }, 700);
});

// ------------------------------------------------------------------ run setup
const form = $("recipe");
let parameterRevision = 0;
const parameterMaps = new Map();
const PARAMETER_HELP = {
  saturated_conductivity: "How quickly saturated soil can absorb water. Higher values allow more infiltration. This is a soil parameter, not the infiltration rate at every moment.",
  suction_deficit: "Suction head multiplied by the initial moisture deficit. Higher values strengthen the initial uptake of rain; this effect decreases as water infiltrates. Initial soil moisture is assumed, not measured.",
  impervious_fraction: "Estimated sealed fraction of each cell from land cover. This share of the rain bypasses soil infiltration. 0% means no sealing; 100% means fully sealed.",
};
$("rc-show-parameters").addEventListener("click", () => $("rc-infiltration-preview").scrollIntoView({behavior: "smooth", block: "start"}));
async function showSetupParameters() {
  const revision = ++parameterRevision, selectedCase = state.case;
  const active = $("rc-product").value !== "synthetic" && form.infiltration_method.value === "green_ampt";
  $("rc-infiltration-preview").hidden = $("rc-show-parameters").hidden = !active;
  const mapAction = $("rc-show-parameters").closest(".help-field");
  if (mapAction) mapAction.hidden = !active;
  if (!active) return;
  $("rc-parameter-maps").hidden = true;
  $("rc-parameter-details").hidden = true;
  uiText($("rc-parameter-source"), () => "");
  uiText($("rc-parameter-status"), () => T("Loading saved parameter maps…"));
  try {
    const response = await api(withCase("/api/infiltration?product=" + encodeURIComponent($("rc-product").value), selectedCase));
    if (revision !== parameterRevision) return;
    const info = response.infiltration;
    if (!info) {
      uiText($("rc-parameter-status"), () => T("No saved parameter maps are available for this catchment yet. The analysis worker prepares them when a Green-Ampt run starts."));
      return;
    }
    const frames = await Promise.all(info.layers.map(key => frame(withCase("/api/infiltration/" + key + "?product=" + encodeURIComponent(info.product), selectedCase))));
    if (revision !== parameterRevision) return;
    uiText($("rc-parameter-status"), () => T("Saved parameters for the selected catchment. A new run records its own parameters; the saved dataset below is a preview."));
    uiText($("rc-parameter-source"), () => T("Catchment: {case}. Saved dataset: {product}.", {case: selectedCase, product: info.product}));
    for (const [index, key] of info.layers.entries()) {
      let entry = parameterMaps.get(key);
      if (!entry) {
        const card = make("section", undefined, "infiltration-preview-card"), title = make("h3");
        const heading = make("span", () => T(INFILTRATION_DISPLAY[key].label), "help-heading");
        heading.dataset.help = "infiltration-" + key.replaceAll("_", "-");
        title.append(heading);
        const explanation = make("p", () => T(PARAMETER_HELP[key]));
        const box = make("div", undefined, "mapbox"), canvas = make("canvas"), legend = make("div", undefined, "scale");
        canvas.width = 700; canvas.height = 460;
        uiText(canvas, () => T(INFILTRATION_DISPLAY[key].label), "aria-label");
        box.append(canvas, make("div", undefined, "maptip"));
        card.append(title, explanation, box, legend);
        $("rc-parameter-maps").append(card);
        workspaceHelp.attach(card);
        entry = {card, legend, map: new MapView(canvas, {basemap: "osm"})};
        parameterMaps.set(key, entry);
      }
      entry.card.hidden = false;
      drawInfiltration(entry.map, entry.legend, info.grid, frames[index], key);
    }
    for (const [key, entry] of parameterMaps) entry.card.hidden = !info.layers.includes(key);
    $("rc-parameter-maps").hidden = false;
    infiltrationTable($("rc-parameter-table"), info.parameters);
    $("rc-parameter-details").hidden = false;
  } catch (error) {
    if (revision === parameterRevision) uiText($("rc-parameter-status"), () => appI18n.error(error.message));
  }
}
const MODEL_NOTE = {"itzi": T("Itzï receives the rainfall field per 10 m cell. The maximum surface-flow step caps the adaptive solver step (CFL 0.4).")};
function modelChanged() {
  const m = form.model.value;
  form.querySelectorAll("[data-model]").forEach(el => el.hidden = el.dataset.model !== m);
  uiText($("rc-model-title"), () => (T("{v0} settings", {v0: (MODEL[m])}))); uiText($("rc-model-note"), () => (MODEL_NOTE[m]));
  const sd = standardFor($("rc-product").value);
  if (sd) form.dtmax.value = sd.dtmax ?? form.dtmax.value;
}
form.querySelectorAll('[name="model"]').forEach(el => el.addEventListener("change", modelChanged));
function standardFor(id) {
  const m = state.standard && state.standard.models[form.model.value];
  return m && m.run.event_product === id ? m.run : null;
}
function fillProducts() {
  const sel = $("rc-product"), prev = sel.value;
  sel.replaceChildren(...state.products.map(p => option(() => (T("{v0}–{v1} · {v2} · {v3} · {v4} mm", {v0: utc(p.start_utc), v1: hm(p.end_utc), v2: SOURCE_LABEL[p.source] || p.source, v3: METHOD_LABEL[p.method], v4: fmt(p.mean_depth_mm, 1)})), p.id)), option(() => (T("Uniform test pulse (numerical control)")), "synthetic"));
  const sdp = state.standard && state.standard.models[form.model.value].run.event_product;
  if ([...sel.options].some(o => o.value === prev)) sel.value = prev; else if (sdp && state.products.some(p => p.id === sdp)) sel.value = sdp;
  fillWindow(); modelChanged();
}
function fillWindow() {
  const id = $("rc-product").value, p = state.products.find(x => x.id === id), synth = id === "synthetic";
  $("rc-window").hidden = synth;
  $("rc-pulse").hidden = !synth;
  const alreadyPrepared = p?.infiltration?.method === "green_ampt";
  if (alreadyPrepared) form.infiltration_method.value = "green_ampt";
  form.infiltration_method.disabled = synth || alreadyPrepared;
  uiText($("rc-infiltration-note"), () => synth
    ? T("The test pulse uses zero infiltration. Select a prepared rainfall product above to use spatial Green-Ampt. If none is listed, prepare rainfall in step 2 first.")
    : alreadyPrepared ? T("This rainfall product already includes Green-Ampt infiltration. Its method is fixed to prevent a second infiltration loss.")
    : T("Select spatial Green-Ampt or constant infiltration for this rainfall product."));
  const spatial = !synth && form.infiltration_method.value === "green_ampt";
  form.infiltration.disabled = synth || spatial;
  $("rc-infiltration-rate").hidden = form.infiltration.disabled;
  if (spatial) form.rain_pattern.value = "field";
  form.rain_pattern.disabled = synth || spatial;
  $("start").disabled = !synth && !p;
  showSetupParameters();
  if (!p) return;
  const start = $("rc-start"), prev = start.value; start.replaceChildren(...p.series.end_utc.map((t, i) => option(() => (T("{v0} · {v1}–{v2} · {v3} mm", {v0: String(i).padStart(3, "0"), v1: hm(new Date(Date.parse(t) - 300000).toISOString()), v2: hm(t), v3: fmt(p.series.mean_mm[i], 2)})), i)));
  const sd = standardFor(id);
  start.value = prev && Number(prev) < p.series.end_utc.length ? prev : sd ? sd.event_start : 0;
  if (sd && !prev) $("rc-steps").value = sd.event_steps;
  $("rc-steps").max = p.series.end_utc.length; windowNote();
}
function windowNote() {
  const p = state.products.find(x => x.id === $("rc-product").value); if (!p) return;
  const a = Number($("rc-start").value), n = Number($("rc-steps").value), sum = p.series.mean_mm.slice(a, a + n).reduce((s, v) => s + v, 0);
  uiText($("rc-window-note"), () => (a + n > p.series.end_utc.length ? T("Window extends past the product.") : T("{v0} min, {v1} mm catchment mean", {v0: n * 5, v1: fmt(sum, 2)})));
}
$("rc-product").addEventListener("change", fillWindow);
form.infiltration_method.addEventListener("change", fillWindow);
form.addEventListener("input", e => {
  if (["event_start", "event_steps"].includes(e.target.name)) windowNote();
  $("recipe-result").replaceChildren();
  uiText($("recipe-status"), () => "");
});
function recipes() {
  const f = new FormData(form), id = f.get("product"), model = f.get("model");
  const step = {dtmax: Number(f.get("dtmax")), ...(id !== "synthetic" ? {rain_pattern: f.get("rain_pattern") || "field"} : {})};
  const base = id === "synthetic"
    ? {source: "synthetic", intensity: Number(f.get("intensity")), rain_minutes: Number(f.get("rain_minutes")), dry_minutes: Number(f.get("dry_minutes"))}
    : {source: "event", event_product: id, event_start: Number(f.get("event_start")), event_steps: Number(f.get("event_steps")), infiltration: Number(f.get("infiltration"))};
  const effective = id !== "synthetic" && form.infiltration_method.value === "green_ampt";
  return [{model, ...base, ...step, ...(effective ? {infiltration_method:"green_ampt",infiltration:0}: {})}];
}
$("check").addEventListener("click", async () => {
  try {
    const rs = recipes(), res = await Promise.all(rs.map(s => post("/api/recipe/check", {settings: s, case: state.case})));
    const r = res[0], box = $("recipe-result"); box.replaceChildren();
    const dl = make("dl", undefined, "kv"), add = (a, b) => dl.append(make("dt", a), make("dd", b));
    add(T("Model"), () => (res.map(x => MODEL[x.model]).join(" + "))); add(T("Catchment"), () => (T("station {v0} ({v1}) · {v2} km², {v3} cells", {v0: r.station, v1: r.case, v2: fmt(r.area_km2, 2), v3: fmt(r.active_cells, 0)})));
    add(T("Period"), () => (r.period.clock === "UTC" ? T("{v0} min, {v1}–{v2} UTC", {v0: r.period.duration_minutes, v1: utc(new Date(Date.parse(r.period.end_utc) - r.period.duration_minutes * 60000).toISOString()), v2: hm(r.period.end_utc)}) : T("{v0} min model time", {v0: r.period.duration_minutes})));
    add(T("Rain"), () => (T("{v0} m³ = {v1} mm catchment mean", {v0: fmt(r.rain_volume_m3, 0), v1: fmt(r.mean_rain_depth_mm, 2)})));
    add(T("Infiltration"), () => (r.settings.source === "synthetic" ? T("0 (control)") : infiltrationLabel(r.settings))); r.model === "itzi" ? add(T("Max. surface-flow step"), () => (r.settings.dtmax + " s")) : add(T("Initial time step"), () => (r.settings.initial_tstep + " s"));
    add(T("Rain pattern"), () => (r.settings.rain_pattern === "field" ? T("field per cell") : T("catchment mean per interval")));
    const ul = make("ul", undefined, "notes"); [...new Set(res.flatMap(x => x.notes_messages || x.notes.map(key => ({key, values: {}}))).map(JSON.stringify))].forEach(n => ul.append(make("li", () => appI18n.message(JSON.parse(n)))));
    box.append(dl, ul); uiText($("recipe-status"), () => (T("Recipe valid.")));
  } catch (e) { uiText($("recipe-status"), () => (appI18n.error(e.message))); }
});
$("start").addEventListener("click", async () => {
  if (!form.reportValidity()) return;
  const [settings] = recipes(), runCase = state.case;
  $("start").disabled = true;
  try {
    await post("/api/recipe/check", {settings, case: runCase});
    const job = await post("/api/jobs", {case: runCase, scenario: "synthetic", settings});
    uiText($("recipe-status"), () => T("Queued {v0}.", {v0: job.id.slice(0, 8)}));
    openTab("runs");
  } catch (error) {
    uiText($("recipe-status"), () => appI18n.error(error.message));
  } finally {
    if (state.case === runCase) $("start").disabled = false;
  }
});

// ------------------------------------------------------------------ runs and results
function infiltrationLabel(settings) {
  return settings?.infiltration_method === "green_ampt"
    ? T("Spatial Green-Ampt") : T("{v0} mm/h constant", {v0: settings?.infiltration ?? 0});
}
function rainLabel(s) {
  if (!s || s.source === "synthetic" || !s.source) return T("pulse {v0} mm/h", {v0: s?.intensity ?? 20});
  if (s.source === "event" && String(s.event_product || "").includes("icon_forecast")) return T("ICON-D2 forecast");
  if (s.source === "event") { const p = state.products.find(x => x.id === s.event_product); return p ? `${SOURCE_LABEL[p.source] || p.source} · ${METHOD_LABEL[p.method]}` : T("Prepared rainfall event"); }
  return T("{v0} (legacy)", {v0: s.source});
}
function windowLabel(s, j) {
  if (s?.event_product && String(s.event_product).includes("icon_forecast")) {
    const match=String(s.event_product).match(/(\d{8}T\d{4})_(\d{8}T\d{4})/);
    if(match){const format=value=>value.slice(6,8)+"."+value.slice(4,6)+". "+value.slice(9,11)+":"+value.slice(11,13);return format(match[1])+"–"+format(match[2])+" UTC · 48 h";}
  }
  if (!s || s.source === "synthetic" || !s.source) return T("{v0} min model time", {v0: (s?.rain_minutes ?? 30) + (s?.dry_minutes ?? 30)});
  return j.result && j.result.start_utc ? `${utc(j.result.start_utc)}–${hm(j.result.end_utc)}` : T("{v0} min from #{v1}", {v0: s.event_steps * 5, v1: s.event_start});
}
async function loadRuns() {
  if (!state.products.length) await loadEvents();
  state.jobs = await api("/api/jobs").catch(() => []);
  const tb = $("run-table").querySelector("tbody"); tb.replaceChildren();
  state.jobs.forEach(j => {
    const s = j.settings || {}, r = j.result || {}, tr = make("tr", undefined, "clickable" + (state.openRun === j.id ? " sel" : ""));
    const box = make("input"); box.type = "checkbox"; box.checked = state.selected.has(j.id); box.disabled = !["completed", "review"].includes(j.status);
    appI18n.set(box, () => (T("Compare run {v0}", {v0: j.id.slice(0, 8)})), "aria-label");
    box.onclick = e => e.stopPropagation(); box.onchange = () => box.checked ? state.selected.add(j.id) : state.selected.delete(j.id);
    const c0 = make("td"); c0.append(box);
    const cls = j.status === "completed" ? "ok" : j.status === "failed" ? "bad" : "warn";
    const stopping = j.cancel_requested && ["queued", "running"].includes(j.status);
    const st = make("td"); st.append(make("span", () => ((uiLabel(stopping ? "stopping" : j.status)) + (j.progress !== undefined ? ` ${fmt(j.progress, 0)}%` : "")), "pill " + cls));
    if (j.status === "review") st.append(make("p", () => noOutletFlow(j) ? T("No outlet discharge") : T("Open the result to inspect the checks."), "run-status-note"));
    else if (j.message) st.append(make("p", () => appI18n.known(j.message), "run-status-note"));
    st.append(make("p", () => T("Water balance") + ": " + (r.passed === undefined ? "—" : r.passed ? T("balance closes") : T("check balance")), "run-meta"));
    const actions = make("td");
    actions.className = "run-actions";
    if (j.status === "review") {
      const inspect = make("button", () => T("Inspect result"), "btn secondary");
      inspect.onclick = event => { event.stopPropagation(); openRun(j); $("run-detail").scrollIntoView({behavior: "smooth", block: "start"}); };
      actions.append(inspect);
    }
    if (j.status === "queued" || j.status === "running") {
      const b = make("button", () => (stopping ? T("Stopping…") : T("Stop")), "btn secondary"); b.disabled = stopping;
      b.onclick = async e => { e.stopPropagation(); b.disabled = true; uiText(b, () => (T("Stopping…")));
        try { await post(`/api/jobs/${j.id}/cancel`, {}); uiText($("runs-status"), () => (T("Stop requested for {v0}; the worker ends the model within a few seconds.", {v0: j.id.slice(0, 8)}))); }
        catch (x) { uiText($("runs-status"), () => (appI18n.error(x.message))); } loadRuns(); };
      actions.append(b);
      if (j.status === "queued") {
        const remove = make("button", () => (T("Remove from queue")), "btn secondary");
        remove.onclick = async e => { e.stopPropagation(); if (!confirm(String(T("Move run {v0} to the trash folder (data/trash/jobs)?", {v0:j.id.slice(0,8)})))) return;
          remove.disabled = true;
          try { await post(`/api/jobs/${j.id}/delete`, {}); state.selected.delete(j.id); uiText($("runs-status"), () => T("Run {v0} moved to trash/jobs/ in the data directory.", {v0:j.id.slice(0,8)})); }
          catch (x) { uiText($("runs-status"), () => appI18n.error(x.message)); }
          loadRuns(); };
        actions.append(remove);
      }
    } else {
      const b = make("button", () => (T("Delete")), "btn secondary");
      b.onclick = async e => { e.stopPropagation(); if (!confirm(String(T("Move run {v0} to the trash folder (data/trash/jobs)?", {v0: j.id.slice(0, 8)})))) return;
        try { await post(`/api/jobs/${j.id}/delete`, {}); state.selected.delete(j.id); uiText($("runs-status"), () => (T("Run {v0} moved to trash/jobs/ in the data directory.", {v0: j.id.slice(0, 8)}))); }
        catch (x) { uiText($("runs-status"), () => (appI18n.error(x.message))); } loadRuns(); };
      actions.append(b);
    }
    const identity = make("td", undefined, "run-identity");
    identity.append(make("strong", j.id.slice(0, 8)), make("span", () => T("{model} · catchment {catchment}", {model: MODEL[s.model || "itzi"], catchment: stationOf(j.case)}), "run-meta"));
    if (j.operational) identity.append(make("span", () => T("Automatic forecast"), "run-meta"));
    const updated = make("td", undefined, "run-updated"), stamp = j.updated_at || "";
    if (stamp) {
      const time = make("time"); time.dateTime = stamp;
      time.append(make("span", stamp.slice(0, 10)), make("span", stamp.slice(11, 16) + " UTC", "run-meta"));
      updated.append(time);
    } else updated.textContent = "—";
    tr.append(c0, identity, make("td", () => rainLabel(s)), make("td", () => windowLabel(s, j)),
      make("td", () => infiltrationLabel(s)), st, updated, actions);
    if (["completed", "review"].includes(j.status) || s.infiltration_method === "green_ampt") tr.onclick = () => openRun(j);
    tb.append(tr);
  });
  if (!state.jobs.length) { const tr = make("tr"), cell = make("td", () => T("No runs yet.")); cell.colSpan = 8; tr.append(cell); tb.append(tr); }
  if (state.jobs.some(j => ["queued", "running"].includes(j.status)) && !$("tab-runs").hidden) setTimeout(loadRuns, 4000);
}
function noOutletFlow(job) {
  return job.result?.checks?.outlet_passed_water === false
    || job.message === "No water left the outlet during the run; check the outlet before using it.";
}
function showRunReview(job) {
  const box = $("rd-review"); box.replaceChildren(); box.hidden = job.status !== "review";
  if (box.hidden) return;
  box.append(make("h3", () => T("Why this run needs review")));
  if (noOutletFlow(job)) {
    box.append(make("p", () => T("The model recorded no discharge at its outlet. A closed water balance does not establish that the outlet is connected correctly; zero discharge can also occur under low effective rainfall.")));
    const result = job.result || {}, partition = result.rainfall_partition;
    box.append(make("p", () => T("Outlet volume: {outflow} m³. Surface storage at the end: {stored} m³.", {outflow: fmt(Math.abs(result.outflow_m3 || 0), 1), stored: fmt(result.stored_m3, 1)})));
    if (partition) box.append(make("p", () => T("Gross rain: {gross} m³; infiltration loss: {loss} m³; effective rain: {effective} m³.", {gross: fmt(partition.gross_rain_m3, 0), loss: fmt(partition.infiltrated_m3, 0), effective: fmt(partition.effective_rain_m3, 0)})));
    const steps = make("ol");
    steps.append(make("li", () => T("Read the outlet-discharge curve below: check whether it stays at zero throughout the run.")),
      make("li", () => T("In the result map, select Water depth at time and move to the last frame. Inspect where water remains; use the parameter maps to assess the assumed rainfall losses.")),
      make("li", () => T("Have the prepared outlet cell, boundary condition and terrain connection checked before interpreting zero discharge as a catchment forecast. The automatic flag alone does not prove an outlet defect.")));
    box.append(steps);
  } else {
    box.append(make("p", () => job.message ? appI18n.known(job.message) : T("Inspect the numerical water balance and rainfall checks before using this result.")));
  }
  const link = make("a", () => T("Read the full chapter in the manual")); link.href = "/help#results"; box.append(link);
}
function showRunRainfallPartition(job) {
  const box = $("rd-partition"), partition = job.result?.rainfall_partition;
  box.replaceChildren(); box.hidden = job.settings?.infiltration_method !== "green_ampt";
  if (box.hidden) return;
  box.append(make("h3", () => T("Rainfall partition over this run")));
  if (!partition) {
    box.append(make("p", () => T("No saved rainfall partition is available for this selected run window.")));
    return;
  }
  const values = make("dl", undefined, "kv"), add = (label, value) => values.append(make("dt", () => T(label)), make("dd", value));
  add("Gross rain", () => fmt(partition.gross_rain_m3, 0) + " m³");
  add("Infiltration loss", () => T("{volume} m³ ({share}%)", {volume: fmt(partition.infiltrated_m3, 0), share: fmt(partition.gross_rain_m3 > 0 ? partition.infiltrated_m3 / partition.gross_rain_m3 * 100 : 0, 1)}));
  add("Effective rainfall", () => fmt(partition.effective_rain_m3, 0) + " m³");
  box.append(values, make("p", () => T("These are modelled rainfall losses before hydraulic routing, not measured soil infiltration. Parameter maps show assumptions; they do not show these infiltrated amounts.")));
}
$("refresh-runs").addEventListener("click", loadRuns);

const DEPTH_STOPS = [[0, [255, 255, 255, 0]], [0.005, [255, 255, 255, 0]], [0.01, [130, 210, 250, 235]], [0.03, [40, 160, 230, 245]], [0.1, [20, 90, 200, 255]], [0.3, [10, 40, 140, 255]], [1, [110, 30, 160, 255]], [2, [200, 20, 110, 255]]];   // fixed, below 5 mm transparent
const Q_STOPS = [[0, [255, 255, 255, 0]], [0.0002, [255, 255, 255, 0]], [0.001, [255, 210, 120, 235]], [0.01, [250, 150, 40, 250]], [0.05, [230, 80, 20, 255]], [0.3, [190, 20, 30, 255]], [1.5, [110, 0, 60, 255]]];
const rd = {job: null, grid: null, max: null, maxStops: null, layers: {}, player: null, revision: 0, openRevision: 0};
const rdMap = new MapView($("rd-map"), {onClick: ([x, y]) => runPoint(x, y), opacity: 1, bgOpacity: 0.8, basemap: "basemapde_grau"});
const RUN_TOTAL_LABELS = {
  rain_gross_total: "Gross rainfall · whole run (mm)",
  rain_effective_total: "Effective rainfall · whole run (mm)",
  infiltration_total: "Infiltrated amount · whole run (mm)",
};
function resultFrames(mode) {
  const minutes = Number($("rd-resolution").value), suffix = {15: "15min", 30: "30min", 60: "hourly", 1440: "24h"}[minutes];
  const rain = mode === "rain_effective" || mode === "rain_gross";
  const key = rain ? (mode === "rain_gross" ? "rain_gross_" : "run_rain_") + suffix
    : mode === "discharge" ? "flow_east" : "water_depth";
  const meta = rd.layers[key];
  if (!meta) return {key, meta, indices: []};
  const indices = meta.times.flatMap((time, index) => {
    const date = new Date(time), atBoundary = (date.getUTCHours() * 60 + date.getUTCMinutes()) % minutes === 0 && date.getUTCSeconds() === 0;
    return rain || index === 0 || index === meta.times.length - 1 || atBoundary ? [index] : [];
  });
  return {key, meta, indices};
}
async function showRunLayer() {
  const mode = $("rd-layer").value, j = rd.job, g = rd.grid; if (!j || !g) return;
  const revision = ++rd.revision;
  const parameterLayer = Object.hasOwn(INFILTRATION_DISPLAY, mode), totalLayer = Object.hasOwn(RUN_TOTAL_LABELS, mode);
  const fixed = !mode || mode === "max" || parameterLayer || totalLayer;
  const rain = mode === "rain_effective" || mode === "rain_gross";
  $("rd-time").disabled = $("rd-play").disabled = $("rd-resolution").disabled = fixed;
  if (fixed) { clearInterval(rd.player); rd.player = null; uiText($("rd-play"), () => "▶"); }
  uiText($("rd-layer-note"), () => parameterLayer ? T("Soil and land-cover parameter. This is not an infiltrated water amount.")
    : totalLayer ? mode === "infiltration_total"
      ? T("Modelled infiltration loss per cell, summed over the entire selected run. Static map in mm; not conductivity or observed soil moisture.")
      : T("Rainfall depth per cell, summed over the entire selected run. Static map in mm.")
    : rain ? mode === "rain_gross"
      ? T("Gross precipitation before infiltration losses. Values are sums over the displayed UTC interval, in mm. Partial first and last intervals are included.")
      : j.settings?.infiltration_method === "green_ampt"
        ? T("Effective rainfall after Green-Ampt losses, supplied to Itzï. Values are sums over the displayed UTC interval, in mm. This is not gross precipitation.")
        : T("Rainfall supplied to Itzï before any constant infiltration loss. Values are sums over the displayed UTC interval, in mm.")
    : mode === "max" ? T("Maximum water depth over the whole run, including peaks between displayed times.")
    : T("Instantaneous model result at the displayed time; not an interval sum or mean. Display steps do not change the solver or stored five-minute results. Short peaks can lie between displayed times."));
  if (!mode) return;
  if (parameterLayer || totalLayer) {
    uiText($("rd-time-label"), () => totalLayer ? T("Whole run: {start} – {end} UTC", {start: utc(rd.layers[mode].start_utc), end: utc(rd.layers[mode].end_utc)}) : "");
    const values = await frame("/api/layers/" + mode + "/0?run=" + j.id);
    if (revision !== rd.revision) return;
    if (parameterLayer) drawInfiltration(rdMap, $("rd-scale"), g, values, mode);
    else {
      const maximum = Math.max(1, rd.layers[mode].range?.[1] || 1);
      const stops = [[0, [238, 249, 246, 245]], [maximum/2, [74, 173, 168, 255]], [maximum, [11, 80, 107, 255]]];
      rdMap.setRaster(g, values, ramp(stops), "mm"); scaleBar($("rd-scale"), stops, "mm", T(RUN_TOTAL_LABELS[mode]));
    }
    return;
  }
  if (mode === "max") { rdMap.setRaster(g, rd.max, ramp(rd.maxStops), "m"); scaleBar($("rd-scale"), rd.maxStops, "m", T("Max. depth")); uiText($("rd-time-label"), () => ""); return; }
  const {key, meta, indices} = resultFrames(mode);
  if (!meta || !indices.length) {
    $("rd-time").disabled = $("rd-play").disabled = true;
    clearInterval(rd.player); rd.player = null; uiText($("rd-play"), () => "▶");
    rdMap.raster = null; rdMap.draw(); $("rd-scale").replaceChildren();
    uiText($("rd-time-label"), () => T("This output interval has not been prepared for this run.")); return;
  }
  $("rd-time").max = indices.length - 1;
  const position = Math.min(Number($("rd-time").value), indices.length - 1), i = indices[position];
  uiText($("rd-time-label"), () => rain && meta.bounds
    ? T("{start} – {end} UTC · interval sum (mm)", {start: utc(meta.bounds[i][0]), end: utc(meta.bounds[i][1])})
    : T("{v0} UTC · {v1} of {v2}", {v0: utc(meta.times[i]), v1: position + 1, v2: indices.length}));
  if (rain) {
    const values = await frame(`/api/layers/${key}/${i}?run=${j.id}`);
    if (revision !== rd.revision) return;
    const reference = rd.layers[key.replace("run_rain_", "rain_gross_")] || meta, maximum = Math.max(.1, reference.range?.[1] || 5);
    const stops = [[0,[240,248,255,0]],[maximum*.25,[119,184,227,160]],[maximum*.6,[31,102,171,220]],[maximum,[76,24,124,245]]];
    rdMap.setRaster(g, values, ramp(stops), "mm");
    scaleBar($("rd-scale"), stops, "mm", mode === "rain_gross" ? T("Gross precipitation") : j.settings?.infiltration_method === "green_ampt" ? T("Effective rainfall") : T("Rainfall input"));
  } else if (mode === "depth") {
    const values = await frame(`/api/layers/water_depth/${i}?run=${j.id}`);
    if (revision !== rd.revision) return;
    rdMap.setRaster(g, values, ramp(rd.maxStops), "m"); scaleBar($("rd-scale"), rd.maxStops, "m", T("Depth"));
  } else {
    const [e, s] = await Promise.all([frame(`/api/layers/flow_east/${i}?run=${j.id}`), frame(`/api/layers/flow_south/${i}?run=${j.id}`)]);
    if (revision !== rd.revision) return;
    rdMap.setRaster(g, throughflow(e, s, g), ramp(Q_STOPS), "m³/s"); scaleBar($("rd-scale"), Q_STOPS, "m³/s", T("Discharge"));
  }
}
function updateRunLayer() {
  showRunLayer().catch(error => uiText($("rd-time-label"), () => appI18n.error(error.message)));
}
$("rd-layer").addEventListener("change", () => { $("rd-time").value = 0; updateRunLayer(); });
$("rd-resolution").addEventListener("change", () => { $("rd-time").value = 0; updateRunLayer(); });
$("rd-time").addEventListener("input", updateRunLayer);
$("rd-play").addEventListener("click", () => {
  if (rd.player) { clearInterval(rd.player); rd.player = null; uiText($("rd-play"), () => ("▶")); return; }
  uiText($("rd-play"), () => ("❚❚")); rd.player = setInterval(() => { const t = $("rd-time"); t.value = (Number(t.value) + 1) % (Number(t.max) + 1); updateRunLayer(); }, 900);
});
async function runPoint(x, y) {
  const g = rd.grid, j = rd.job; if (!g || !j) return;
  if (Object.hasOwn(INFILTRATION_DISPLAY, $("rd-layer").value) || Object.hasOwn(RUN_TOTAL_LABELS, $("rd-layer").value)) return;
  const col = Math.floor((x - g.west) / g.step), row = Math.floor((g.north - y) / g.step);
  try {
    const p = await api(`/api/runs/${j.id}/point?row=${row}&column=${col}`);
    uiText($("rd-point"), () => ((T("Cell {v0}/{v1} · E {v2} N {v3} (EPSG:25832)", {v0: row, v1: col, v2: fmt(p.easting, 0), v3: fmt(p.northing, 0)})) + (p.discharge ? T(" · peak discharge {v0} l/s (cell throughflow)", {v0: fmt(Math.max(...p.discharge.values) * 1000, 1)}) : T(" · no edge flows stored for this run"))));
    chart($("rd-pdepth"), [{x: p.depth.times.map(Date.parse), y: p.depth.values.map(v => v === null ? null : v * 1000), color: "#126dc2"}], {xlabel: timeLabel, ytitle: T("water depth (mm)")});
    chart($("rd-pq"), p.discharge ? [{x: p.discharge.times.map(Date.parse), y: p.discharge.values.map(v => v * 1000), color: "#c2412d"}] : [], {xlabel: timeLabel, ytitle: T("discharge (l/s)"), empty: T("No edge flows stored for this run")});
  } catch (e) { uiText($("rd-point"), () => (appI18n.error(e.message))); }
}
async function openRun(j) {
  state.openRun = j.id; $("run-detail").hidden = false; loadRuns();
  showRunReview(j);
  showRunRainfallPartition(j);
  const s = j.settings || {};
  uiText($("rd-title"), () => (T("{v0} · {v1} · station {v2}", {v0: MODEL[s.model || "itzi"], v1: j.id.slice(0, 8), v2: stationOf(j.case)}))); uiText($("rd-sub"), () => [rainLabel(s), windowLabel(s, j), infiltrationLabel(s)].join(" · "));
  openRunMap(j).catch(error => {
    if (state.openRun === j.id) uiText($("rd-map-note"), () => appI18n.error(error.message));
  });
  for (const id of ["rd-kv", "rd-notes", "rd-links"]) $(id).replaceChildren();
  for (const id of ["rd-rain", "rd-flow", "rd-pdepth", "rd-pq"]) chart($(id), []);
  uiText($("rd-point"), () => "");
  uiText($("rd-verdict"), () => "");
  if (!["completed", "review"].includes(j.status)) return;
  let o; try { o = await api(`/api/runs/${j.id}/outlet`); } catch (e) { uiText($("rd-verdict"), () => (appI18n.error(e.message))); return; }
  if (state.openRun !== j.id) return;
  const b = o.budget, start = Date.parse(o.start_utc || "2000-01-01T00:00:00Z");
  const peak = Math.max(...o.discharge_m3s), share = b.expected_rain_m3 ? b.outflow_m3 / b.expected_rain_m3 * 100 : 0;
  uiText($("rd-verdict"), () => (T("{v0} m³ rain → {v1} m³ left the outlet ({v2} %), {v3} m³ still on the surface at the end. Peak outlet discharge {v4} l/s. Numerical water balance {v5} (residual {v6} m³, tolerance {v7} m³).", {v0: fmt(b.expected_rain_m3, 0), v1: fmt(b.outflow_m3, 1), v2: fmt(share, 2), v3: fmt(b.stored_m3, 0), v4: fmt(peak * 1000, 1), v5: b.passed ? T("closes") : T("needs checking"), v6: fmt(b.residual_m3, 1), v7: fmt(b.tolerance_m3, 1)})));
  // rain over the same clock
  let rainX = [], rainY = [];
  if (s.source === "event") { const p = (j.case || state.case) === state.case ? state.products.find(x => x.id === s.event_product) : null; if (p) { const a = s.event_start, n = s.event_steps; rainX = p.series.end_utc.slice(a, a + n).map(t => Date.parse(t) - 150000); rainY = p.series.mean_mm.slice(a, a + n); } }
  else if (s.source === "synthetic" || !s.source) { const n = (s.rain_minutes ?? 30) / 5; for (let i = 0; i < ((s.rain_minutes ?? 30) + (s.dry_minutes ?? 30)) / 5; i++) { rainX.push(start + i * 300000 + 150000); rainY.push(i < n ? (s.intensity ?? 20) / 12 : 0); } }
  const xmax = start + Math.max(...o.seconds, (rainX.length ? rainX[rainX.length - 1] + 150000 - start : 0) / 1000) * 1000;
  chart($("rd-rain"), [{x: rainX.map(x => x - 150000), y: rainY, color: "#6aa3d8", bars: 300000}], {xmin: start, xmax, noX: true, ytitle: T("rain, catchment mean (mm / 5 min)"), empty: T("Rain series unavailable for this source")});
  chart($("rd-flow"), [{x: o.seconds.map(t => start + t * 1000), y: o.discharge_m3s.map(q => q * 1000), color: s.model === "lisflood_fp" ? "#c2412d" : "#126dc2"}], {xmin: start, xmax, xlabel: timeLabel, ytitle: T("outlet discharge (l/s)")});
  const kv = $("rd-kv"); kv.replaceChildren(); const add = (a, v) => kv.append(make("dt", a), make("dd", v));
  add(T("Rain input"), () => (fmt(b.expected_rain_m3, 1) + " m³")); add(T("Outflow"), () => (fmt(b.outflow_m3, 2) + " m³")); add(T("Stored at end"), () => (fmt(b.stored_m3, 1) + " m³")); add(T("Residual"), () => (T("{v0} m³ (tolerance {v1})", {v0: fmt(b.residual_m3, 2), v1: fmt(b.tolerance_m3, 1)})));
  add(T("Outflow record"), () => (uiLabel(o.kind))); add(T("Rain pattern"), () => (uiLabel(o.rain_spatial)));
  const notes = $("rd-notes"); notes.replaceChildren();
  if (share < 1) notes.append(make("li", () => (T("Less than 1 % of the rain reached the outlet in this window: most water is still travelling over the slopes or ponding. Extend the window or add a dry follow-up to see the recession."))));
  if (s.infiltration_method !== "green_ampt" && (s.infiltration || 0) === 0 && s.source !== "synthetic") notes.append(make("li", () => (T("Zero infiltration: an upper bound for surface runoff, not a realistic forest response."))));
  const links = $("rd-links"); links.replaceChildren();
  const a1 = make("a", () => (T("Summary (JSON)"))); a1.href = `/download/run/settings?run=${j.id}`; links.append(a1);
  const a3 = make("a", () => (T("Results (NetCDF)"))); a3.href = `/download/run/netcdf?run=${j.id}`; links.append(" · ", a3);
}

async function openRunMap(job) {
  const request = ++rd.openRevision;
  ++rd.revision;
  clearInterval(rd.player);
  rd.player = null;
  rd.job = null;
  rdMap.raster = null;
  rdMap.draw();
  $("rd-scale").replaceChildren();
  $("rd-infiltration").hidden = true;
  const select = $("rd-layer");
  select.replaceChildren();
  $("rd-time").disabled = $("rd-play").disabled = true;
  uiText($("rd-time-label"), () => "");
  uiText($("rd-map-note"), () => "");
  const [explorer, maximum] = await Promise.all([
    api("/api/explorer?run=" + job.id),
    ["completed", "review"].includes(job.status) ? frame("/api/runs/" + job.id + "/maxdepth").catch(() => null) : null,
  ]);
  if (state.openRun !== job.id || request !== rd.openRevision) return;
  Object.assign(rd, {job, grid: explorer.grid, max: maximum, maxStops: DEPTH_STOPS, layers: explorer.layers});
  configureSoilBackground(rdMap, explorer.grid, explorer.infiltration,
    key => frame("/api/layers/" + key + "/0?run=" + job.id));
  const group = label => { const node = make("optgroup"); uiText(node, () => T(label), "label"); select.append(node); return node; };
  const temporal = group("Time-dependent results · selected display interval");
  if (rd.layers.water_depth) temporal.append(option(T("Water depth at time"), "depth"));
  if (rd.layers.flow_east && rd.layers.flow_south) temporal.append(option(T("Discharge at time"), "discharge"));
  if (rd.layers.rain_gross_hourly) temporal.append(option(T("Gross precipitation · interval sum (mm)"), "rain_gross"));
  if (rd.layers.run_rain_hourly) temporal.append(option(job.settings?.infiltration_method === "green_ampt" ? T("Effective rainfall · interval sum (mm)") : T("Rainfall input · interval sum (mm)"), "rain_effective"));
  const totals = group("Static results · whole run");
  if (maximum) totals.append(option(T("Maximum water depth"), "max"));
  for (const [key, label] of Object.entries(RUN_TOTAL_LABELS)) if (rd.layers[key]) totals.append(option(T(key === "rain_effective_total" && job.settings?.infiltration_method !== "green_ampt" ? "Rainfall input · whole run (mm)" : label), key));
  if (explorer.infiltration) {
    const parameters = group("Soil and land-cover parameters · not water amounts");
    for (const key of explorer.infiltration.layers) parameters.append(option(T(INFILTRATION_DISPLAY[key].label), key));
    infiltrationTable($("rd-infiltration-table"), explorer.infiltration.parameters);
    $("rd-infiltration").hidden = false;
  } else if (job.settings?.infiltration_method === "green_ampt") {
    uiText($("rd-map-note"), () => T("Infiltration layers are not available for this run yet."));
  }
  for (const node of [...select.children]) if (!node.children.length) node.remove();
  select.value = rd.layers.rain_gross_hourly ? "rain_gross" : maximum ? "max" : select.options[0]?.value || "";
  $("rd-time").value = 0;
  updateRunLayer();
}

// ------------------------------------------------------------------ comparison
async function drawComparison() {
  const ids = [...state.selected];
  if (!ids.length) { uiText($("cmp-note"), () => (T("Tick completed runs in “Runs and results”."))); chart($("cmp-plot"), [], {empty: T("No runs selected")}); $("cmp-table").replaceChildren(); return; }
  if (!state.products.length) await loadEvents();
  const runs = (await Promise.all(ids.map(id => api(`/api/runs/${id}/outlet`).catch(e => ({run: id, error: e.message}))))).filter(r => !r.error);
  chart($("cmp-plot"), runs.map((r, i) => ({x: r.seconds.map(s => s / 60), y: r.discharge_m3s.map(q => q * 1000), color: PALETTE[i % PALETTE.length], dash: r.model === "lisflood_fp" ? [6, 4] : []})),
    {xlabel: v => fmt(v, 0) + " min", ytitle: T("outlet discharge (l/s)"), empty: T("No completed runs selected")});
  uiText($("cmp-note"), () => (T("Minutes from each run's start. Dashed: LISFLOOD-FP; solid: Itzï.")));
  $("cmp-legend").replaceChildren(...runs.map((r, i) => { const s = make("span"); const d = make("i"); d.style.background = PALETTE[i % PALETTE.length]; s.append(d, make("span", () => `${r.run.slice(0, 8)} · ${MODEL[r.model]} · ${rainLabel(r.settings)}`)); return s; }));
  const rows = [[T("Model"), r => MODEL[r.model]], [T("Rainfall"), r => rainLabel(r.settings)], [T("Rain pattern"), r => uiLabel(r.rain_spatial)], [T("Infiltration"), r => infiltrationLabel(r.settings)],
    [T("Start (UTC)"), r => utc(r.start_utc)], [T("Rain (m³)"), r => fmt(r.budget.expected_rain_m3, 0)], [T("Outflow (m³)"), r => fmt(r.budget.outflow_m3, 2)], [T("Outflow share"), r => fmt(r.budget.outflow_m3 / r.budget.expected_rain_m3 * 100, 2) + " %"],
    [T("Peak (l/s)"), r => fmt(Math.max(...r.discharge_m3s) * 1000, 1)], [T("Stored at end (m³)"), r => fmt(r.budget.stored_m3, 0)], [T("Water balance (numerical)"), r => r.budget.passed ? T("closes") : T("check")]];
  const comparisonTable = $("cmp-table"); comparisonTable.replaceChildren(...[[T("Run"), r => r.run.slice(0, 8)], ...rows].map(([label, f], i) => { const tr = make("tr"); tr.append(make(i ? "td" : "th", () => (label))); runs.forEach(r => tr.append(make(i ? "td" : "th", () => (String(f(r) ?? "—"))))); return tr; }));
  const warn = $("cmp-warn"); warn.replaceChildren();
  ["source", "event_product", "event_start", "event_steps", "infiltration", "intensity", "rain_minutes", "dry_minutes"].forEach(k => { if (new Set(runs.map(r => JSON.stringify((r.settings || {})[k]))).size > 1) warn.append(make("li", () => (T("Runs differ in {v0}: differences are not due to the model alone.", {v0: uiLabel(k)})))); });
  if (new Set(ids.map(id => (state.jobs.find(j => j.id === id) || {}).case || state.case)).size > 1) warn.append(make("li", () => (T("The selected runs belong to different catchments; compare discharge per unit area, not in l/s."))));
  if (new Set(runs.map(r => r.model)).size > 1) warn.append(make("li", () => (T("Itzï receives the rain field per cell, LISFLOOD-FP the catchment mean of the same volume."))));
}

// ------------------------------------------------------------------ monitoring network
const FAMILY_COLOR = {radar: "#126dc2", pressure: "#c2412d", hobo: "#7d8a99"};
const netMap = new MapView($("net-map"), {
  overlay: (ctx, mv) => {
    if (!state.network) return;
    state.network.catchments.forEach(k => {
      ctx.fillStyle = state.network.sites.find(s => s.site_id === state.site)?.station_id === k.site_id || k.case === state.case ? "#cfe3f8aa" : "#e3edf788"; ctx.strokeStyle = k.case_available ? "#17603a" : k.status === "review" ? "#b07800" : "#8aa3bd"; ctx.lineWidth = k.case_available || k.status === "review" ? 2.2 : 1;
      ctx.setLineDash(k.status === "review" ? [6, 4] : []);
      k.rings.forEach(r => { ctx.beginPath(); r.forEach(([x, y], i) => i ? ctx.lineTo(mv.sx(x), mv.sy(y)) : ctx.moveTo(mv.sx(x), mv.sy(y))); ctx.closePath(); ctx.fill(); ctx.stroke(); });
      ctx.setLineDash([]);
    });
    state.network.sites.filter(s => Number.isFinite(s.x) && Number.isFinite(s.y)).forEach(s => {
      ctx.beginPath(); ctx.arc(mv.sx(s.x), mv.sy(s.y), state.site === s.site_id ? 7 : 5, 0, 2 * Math.PI); ctx.fillStyle = FAMILY_COLOR[s.sensors[0] || "hobo"]; ctx.fill();
      if (s.case_available) { ctx.strokeStyle = "#17603a"; ctx.lineWidth = 2.5; ctx.stroke(); }
      ctx.fillStyle = "#12253d"; ctx.font = "11px sans-serif"; ctx.fillText(String(s.station_id || s.name), mv.sx(s.x) + 7, mv.sy(s.y) - 6);
    });
  },
  hoverText: (x, y, mv) => { const s = nearestSite(x, y, mv); return s ? T("Site {v0} · {v1}", {v0: s.site_id, v1: s.watercourse || ""}) : null; },
  onClick: ([x, y], mv) => { const s = nearestSite(x, y, mv); if (s) selectSite(s.site_id); },
});
function nearestSite(x, y, mv) { if (!state.network) return null; let best = null, d = 1e18; state.network.sites.forEach(s => { const e = Math.hypot(s.x - x, s.y - y); if (e < d) { d = e; best = s; } }); return d * mv.scale() < 14 ? best : null; }
async function loadNetwork() {
  if (state.network) return;
  try { state.network = await api("/api/network"); } catch (e) { uiText($("net-source"), () => (appI18n.error(e.message))); return; }
  state.network.sites.forEach(s => { if (s.longitude !== null) [s.x, s.y] = UTM.fromLonLat(s.longitude, s.latitude); });
  const network = state.network;
  uiText($("net-source"), () => (T("{v0} sites, {v1} candidate catchments ({v2})", {v0: network.sites.length, v1: network.catchments.length, v2: appI18n.known(network.source)})));
  const pts = state.network.catchments.flatMap(k => k.rings.flat()).concat(state.network.sites.filter(s => Number.isFinite(s.x) && Number.isFinite(s.y)).map(s => [s.x, s.y]));
  if (!pts.length) return;
  netMap.setBounds([Math.min(...pts.map(p => p[0])), Math.min(...pts.map(p => p[1])), Math.max(...pts.map(p => p[0])), Math.max(...pts.map(p => p[1]))]);
  catMap.setBounds([Math.min(...pts.map(p => p[0])), Math.min(...pts.map(p => p[1])), Math.max(...pts.map(p => p[0])), Math.max(...pts.map(p => p[1]))]);
}
async function selectSite(id) {
  state.site = id; netMap.draw();
  const s = state.network.sites.find(x => x.site_id === id), k = state.network.catchments.find(x => x.site_id === s.station_id);
  uiText($("site-title"), () => (`${s.name} · ${s.watercourse || ""}`));
  const box = $("site-detail"); box.replaceChildren(); const dl = make("dl", undefined, "kv"), add = (a, b) => dl.append(make("dt", a), make("dd", b));
  add(T("Record status"), () => (appI18n.known(s.record_status.replace(/^./, c => c.toUpperCase())))); add(T("Position source"), () => (s.position_method || "—")); add(T("Model geometry"), () => (s.model_stale ? T("outdated — rebuild from registry") : T("separate calculation cell")));
  add(T("Drainage group"), () => (s.drainage_group || "—")); add(T("Planned sensors"), () => (s.sensors.join(", ") || "—")); add(T("Assigned devices"), () => (s.assigned_devices.join(", ") || T("none yet")));
  add(T("Catchment"), () => (k ? T("{v0} km² (candidate outlet)", {v0: fmt(k.area_km2, 2)}) : T("inside another candidate catchment"))); add(T("Hydraulic case"), () => (k ? STATUS[k.status] || k.status : s.case_available ? T("built") : T("not built")));
  if (k && k.review_text && k.review_text.length) add(T("Review"), () => (k.review_text.map(appI18n.known).join(" ") + (k.released ? " " + T("Released {v0}: {v1}", {v0: k.released.released_utc.slice(0, 10), v1: k.released.reason}) : ""))); add(T("Water level values"), () => (s.stage_values ? fmt(s.stage_values, 0) : T("none")));
  box.append(dl);
  const edit = make("a", () => (T("Open site in station management"))); edit.href = "/stations#site=" + encodeURIComponent(id); box.append(edit);
  if (s.stage_values) { const cv = make("canvas", undefined, "plot"); cv.width = 700; cv.height = 220; box.append(cv); const st = await api("/api/stage/" + id); chart(cv, [{x: st.times.map(Date.parse), y: st.values, color: "#126dc2"}], {xlabel: dateLabel, ytitle: T("stage (m)")}); }
}
async function loadDevices() {
  const d = await api("/api/devices").catch(() => ({coverage: []})); state.devices = d.coverage;
  $("dev-select").replaceChildren(...d.coverage.map(c => option(() => (`${c.name || c.device_id} (${c.family}) · ${appI18n.known(c.record_status.replace(/^./, c => c.toUpperCase()))}`), c.device_id)));
  if (d.sources && d.sources.length) uiText($("dev-note"), () => ((T("Retrieved {v0}", {v0: d.sources[0].retrieved_at_utc})) + (d.sources[0].revision ? T(" · commit {v0}", {v0: d.sources[0].revision.slice(0, 8)}) : "")));
  if (d.coverage.length) showDevice();
}
async function showDevice(variable) {
  const dev = $("dev-select").value; if (!dev) return; const fam = (state.devices.find(c => c.device_id === dev) || {}).family;
  variable = variable || (fam === "PS-LB" ? "water_depth" : fam === "SenseCAP" ? "rainfall_as_reported" : "distance");
  try {
    const s = await api(`/api/device/${dev}?variable=${variable}`); const vs = $("dev-var"); vs.replaceChildren(...s.variables.map(v => option(() => uiLabel(v), v))); vs.value = variable;
    chart($("dev-plot"), [{x: s.times.map(Date.parse), y: s.values, flags: s.qc, color: "#126dc2"}], {xlabel: dateLabel, ytitle: () => String(uiLabel(variable)) + " (" + s.unit + ")"});
    const bad = s.qc.filter(q => q !== "ok").length; uiText($("dev-meta"), () => (T("{v0} values; {v1} flagged (red, not joined).", {v0: fmt(s.total, 0), v1: bad})));
  } catch (e) { uiText($("dev-meta"), () => (appI18n.error(e.message))); }
}
$("dev-select").addEventListener("change", () => showDevice());
$("dev-var").addEventListener("change", e => showDevice(e.target.value));
document.querySelectorAll("[data-task]").forEach(b => b.addEventListener("click", async () => { b.disabled = true; try { const t = await post("/api/tasks", {task: b.dataset.task}); watchTask(t.id, () => { b.disabled = false; state.network = null; loadDevices(); loadNetwork(); }, $("dev-meta")); } catch (e) { alert(String(appI18n.error(e.message))); b.disabled = false; } }));

// ------------------------------------------------------------------ catchments
const STATUS = {outdated: T("registry position changed · rebuild model geometry"), ready: T("ready"), available: T("not prepared"), review: T("review flag open"), blocked: T("terrain coverage open"), on_hold: T("on hold")};
const STATUS_CLASS = {outdated: "bad", ready: "ok", available: "", review: "warn", blocked: "bad", on_hold: ""};
async function loadCatchments() {
  state.catchments = await api("/api/catchments").catch(() => []);
  let stored = null; try { stored = localStorage.getItem("burgwaldhydro.case"); } catch (e) { /* storage unavailable */ }
  const known = state.catchments.map(k => k.case), ready = state.catchments.filter(k => k.status === "ready");
  state.case = [stored, state.case].find(c => known.includes(c)) || (ready[0] || {case: state.case}).case;
  const sel = $("case");
  sel.replaceChildren(...state.catchments.map(k => option(() => (T("{v0} · {v1} · {v2} km²{v3}", {v0: k.station, v1: k.watercourse || "", v2: fmt(k.area_km2, 1), v3: k.status === "ready" ? "" : " — " + STATUS[k.status]})), k.case)));
  sel.value = state.case; caseNote(); drawCatchmentTable();
  if (!state.network) api("/api/network").then(n => { state.network = n; catMap.draw(); netMap.draw(); }).catch(() => {});
  else catMap.draw();
}
function caseNote() {
  const k = state.catchments.find(x => x.case === state.case), n = state.catchments.filter(x => x.status === "ready").length;
  uiText($("case-note"), () => (T("{v0} of {v1} catchments prepared. Rainfall products, runs and the standard day refer to the selected one.", {v0: n, v1: state.catchments.length})));
  const hint = !k ? "" : k.status === "ready" ? "" : k.status === "available" ? T(" · not prepared yet: “Prepare” in step 1") : k.status === "review" ? T(" · review flag open: “Release…” in step 1, then “Prepare”") : k.status === "on_hold" ? T(" · on hold by project decision") : T(" · terrain coverage open: cannot be prepared");
  uiText($("outlet-note"), () => (((k ? T("Station {v0} · {v1}", {v0: k.station, v1: STATUS[k.status]}) : state.case) + (k && k.released ? T(" · released {v0}", {v0: k.released.released_utc.slice(0, 10)}) : "")) + (hint)));
  $("outlet-note").className = k && k.status !== "ready" ? "pill warn" : "muted";
}
function drawCatchmentTable() {
  const tb = $("cat-table").querySelector("tbody"); tb.replaceChildren();
  state.catchments.forEach(k => {
    const tr = make("tr", undefined, k.case === state.case ? "sel" : ""), review = make("td");
    if (!k.review.length) uiText(review, () => ("—"));
    k.review.forEach((f, i) => { review.append(make("strong", () => (f))); review.append(make("span", () => appI18n.known(k.review_text[i]), "flag")); });
    if (k.released) review.append(make("span", () => (T("Released {v0}: {v1}", {v0: k.released.released_utc.slice(0, 10), v1: k.released.reason})), "flag"));
    if (k.hold) review.append(make("span", () => (T("On hold since {v0}: {v1}", {v0: k.hold.held_utc.slice(0, 10), v1: k.hold.reason})), "flag"));
    const st = make("td"); st.append(make("span", () => (STATUS[k.status] || k.status), "pill " + (STATUS_CLASS[k.status] || "")));
    const act = make("td");
    { const b = make("button", () => (k.case === state.case ? T("Selected") : T("Select")), "btn secondary"); b.disabled = k.case === state.case; b.onclick = () => selectCase(k.case); act.append(b, " "); }
    if (k.status === "available") { const b = make("button", () => (T("Prepare")), "btn secondary"); b.dataset.help = "catchment-prepare"; b.onclick = () => prepareCatchment(k, b); act.append(b); }
    if (k.status === "review") { const b = make("button", () => (T("Release…")), "btn secondary"); b.dataset.help = "catchment-release"; b.onclick = () => releaseCatchment(k); act.append(b); }
    tr.append(make("td", () => (k.station)), make("td", () => (k.watercourse || "")), make("td", () => (fmt(k.area_km2, 2)), "num"), review, st, act);
    tb.append(tr);
  });
  workspaceHelp.attach(tb);
}
function selectCase(c) {
  if (c === state.case) return;
  ++parameterRevision;
  $("rc-infiltration-preview").hidden = true;
  state.case = c; try { localStorage.setItem("burgwaldhydro.case", c); } catch (e) { /* storage unavailable */ }
  $("case").value = c; state.products = []; state.checkedProducts.clear(); state.mapProduct = null;
  $("start").disabled = true; uiText($("recipe-status"), () => ("")); caseNote(); drawCatchmentTable(); netMap.draw(); catMap.draw();
  loadEvents().then(() => { if (!$("tab-simulate").hidden) fillProducts(); });
  if (!$("tab-runs").hidden) loadRuns();
}
$("case").addEventListener("change", e => selectCase(e.target.value));
// catchment map in step 1: polygons from /api/network, coloured by status
function insideRing(x, y, ring) { let hit = false; for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) { const [xi, yi] = ring[i], [xj, yj] = ring[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) hit = !hit; } return hit; }
function catchmentAt(x, y) { if (!state.network) return null; const hits = state.network.catchments.filter(k => k.rings.some(r => insideRing(x, y, r))); return hits.sort((a, b) => a.area_km2 - b.area_km2)[0] || null; }
const catMap = new MapView($("cat-map"), {
  overlay: (ctx, mv) => {
    if (!state.network) return;
    state.network.catchments.slice().sort((a, b) => b.area_km2 - a.area_km2).forEach(k => {
      const selected = k.case === state.case;
      ctx.fillStyle = selected ? "#145da655" : k.case_available ? "#dff3e6aa" : k.status === "review" ? "#fff1d6aa" : "#e6edf5aa";
      ctx.strokeStyle = selected ? "#145da6" : k.case_available ? "#17603a" : k.status === "review" ? "#b07800" : "#8aa3bd";
      ctx.lineWidth = selected ? 3 : 1.5; ctx.setLineDash(k.status === "review" ? [6, 4] : []);
      k.rings.forEach(r => { ctx.beginPath(); r.forEach(([x, y], i) => i ? ctx.lineTo(mv.sx(x), mv.sy(y)) : ctx.moveTo(mv.sx(x), mv.sy(y))); ctx.closePath(); ctx.fill(); ctx.stroke(); });
      ctx.setLineDash([]);
    });
    state.network.catchments.forEach(k => { const s = state.network.calculation_cells.find(x => x.station_id === k.site_id); if (!s) return;
      ctx.fillStyle = "#12253d"; ctx.beginPath(); ctx.arc(mv.sx(s.x), mv.sy(s.y), 4, 0, 2 * Math.PI); ctx.fill(); ctx.font = "12px sans-serif"; ctx.fillText(String(k.site_id), mv.sx(s.x) + 6, mv.sy(s.y) - 6); });
  },
  hoverText: (x, y) => { const k = catchmentAt(x, y); return k ? `${k.site_id} · ${k.watercourse || ""} · ${fmt(k.area_km2, 1)} km² · ${STATUS[k.status] || k.status}` : null; },
  onClick: ([x, y]) => { const k = catchmentAt(x, y); if (k && k.case) selectCase(k.case); },
});
async function prepareCatchment(k, button) {
  button.disabled = true;
  try { const t = await post("/api/tasks", {task: "prepare_catchment", params: {station: k.station}}); watchTask(t.id, () => { state.network = null; loadCatchments(); }, $("cat-status")); }
  catch (e) { uiText($("cat-status"), () => (appI18n.error(e.message))); button.disabled = false; }
}
async function releaseCatchment(k) {
  const dialog = $("release-dialog"), form = dialog.querySelector("form");
  uiText($("release-title"), () => (T("Release station {v0}", {v0: k.station})));
  $("release-flags").replaceChildren(...k.review_text.map(text => make("li", () => (text))));
  form.reset();
  dialog.returnValue = "";
  dialog.showModal();
  await new Promise(resolve => dialog.addEventListener("close", resolve, {once: true}));
  if (dialog.returnValue !== "release") return;
  const reason = form.elements.reason.value;
  try { await post("/api/catchments/release", {station: k.station, reason}); uiText($("cat-status"), () => (T("Station {v0} released.", {v0: k.station}))); state.network = null; await loadCatchments(); }
  catch (e) { uiText($("cat-status"), () => (appI18n.error(e.message))); }
}
$("cat-refresh").addEventListener("click", () => { state.network = null; loadCatchments(); loadNetwork(); });

// ------------------------------------------------------------------ data status
async function loadPipeline() {
  const p = await api("/api/pipeline");
  $("pipe-table").querySelector("tbody").replaceChildren(...p.products.map(x => { const tr = make("tr"), st = make("td"); const label = x.status || (x.exists ? "present" : "missing"); st.append(make("span", () => (appI18n.known(label)), "pill " + (["missing", "outdated"].includes(label) ? "bad" : ["incomplete", "recorded"].includes(label) ? "warn" : "ok"))); const product = make("td"); if (x.href) { const a = make("a", () => appI18n.known(x.product)); a.href = x.href; product.append(a); } else uiText(product, () => appI18n.known(x.product)); tr.append(make("td", () => (x.module)), product, st, make("td", () => x.detail_message ? appI18n.message(x.detail_message) : appI18n.known(x.detail || x.path)), make("td", () => ((x.updated_utc || "").slice(0, 16).replace("T", " ")))); return tr; }));
  const taskButtons = $("task-buttons");
  const taskHelp = {
    mikrotik_ingest: "task-sensor-fetch", derive_stage: "task-derive-stage",
    init_assignment: "task-init-assignment", sync_icon_archive: "task-sync-icon",
    operational_forecast: "task-operational-forecast",
  };
  taskButtons.replaceChildren(...p.tasks.filter(t => !["build_event", "prepare_catchment", "catchment_batch"].includes(t.task)).map(t => {
    const b = make("button", () => (taskLabel(t)), "btn secondary");
    b.dataset.help = taskHelp[t.task] || "data-tasks";
    b.onclick = async () => {
      await post("/api/tasks", {task: t.task}).catch(e => alert(String(appI18n.error(e.message))));
      loadPipeline();
    };
    return b;
  }));
  workspaceHelp.attach(taskButtons);
  const list = await api("/api/tasks"), box = $("task-list"); box.replaceChildren();
  if (!list.length) box.append(make("p", () => (T("No tasks yet.")), "muted"));
  list.slice(0, 10).forEach(t => { const head = make("p"); head.append(make("strong", () => (taskLabel(t) + " ")), make("span", () => (uiLabel(t.status)), "pill " + (t.status === "completed" ? "ok" : t.status === "failed" ? "bad" : "warn")), make("span", () => (" · " + (t.updated_at || "").slice(0, 19)), "muted")); box.append(head); if (t.message) box.append(make("p", () => (taskMessage(t.message)))); if (t.log_tail) { box.append(make("p", T("Technical log (English)")), make("pre", () => (t.log_tail), "log")); } });
}

// ------------------------------------------------------------------ start
appI18n.ready.then(async function init() {
  const application = await api("/api/application").catch(() => null);
  if (application) { state.case = application.default_case; document.title = application.title; }
  const now = new Date(), d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - 1, 6));
  evForm.start.value = d.toISOString().slice(0, 16); evForm.end.value = new Date(d.getTime() + 6 * 3600e3).toISOString().slice(0, 16);
  evMethods(); await loadCatchments(); loadNetwork();
  const tab = location.hash.slice(1);
  openTab(tab);

});

const TASK_LABELS = {catchment_batch: "Prepare or calculate selected catchments", operational_forecast: "Run the operational ICON-D2 forecast lane", mikrotik_ingest: "Fetch Mikrotik sensor data", derive_stage: "Derive water level per site", init_assignment: "Export assignments from station registry", build_event: "Fetch and prepare a rainfall event", prepare_catchment: "Prepare a catchment for model runs", sync_icon_archive: "Check the shared weather archive"};
function taskLabel(task) {
  const sharedArchiveCheck = task.task === "sync_icon_archive" && task.title === "Check the shared weather archive";
  const name = appI18n.known(sharedArchiveCheck ? task.title : TASK_LABELS[task.task] || task.title);
  const params = task.params || {};
  if (params.start && params.end) return T("{task} · {source} · {start}–{end}", {task: name, source: SOURCE_LABEL[params.source] || params.source || "", start: params.start, end: params.end});
  if (params.station) return T("{task} · station {station}", {task: name, station: params.station});
  return name;
}
function taskMessage(value) { return appI18n.known(value) === value && appI18n.language !== "en" ? T("See technical log for details.") : appI18n.known(value); }
