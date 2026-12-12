/* Shared prepared-model map and chart rendering; no model execution. */
"use strict";
const T = appI18n.t, uiText = appI18n.set;
const graphs = new Map(), mapViews = new Set();
const uiLabel = value => appI18n.known(value);
const option = (label, value) => { const node = new Option("", value); uiText(node, label); return node; };
const $ = id => document.getElementById(id);
const make = (tag, text, cls) => { const e = document.createElement(tag); if (text !== undefined && text !== null) { const content = document.createTextNode(""); e.append(content); uiText(content, text); } if (cls) e.className = cls; return e; };
const fmt = (v, d = 2) => {
  if (v === null || v === undefined || v === "" || Number.isNaN(Number(v))) return "—";
  const n = Number(v) === 0 ? 0 : Number(v);
  if (n !== 0 && Math.abs(n) < Math.pow(10, -d) * 5) return n.toLocaleString(appI18n.language, {maximumSignificantDigits: 2});
  return n.toLocaleString(appI18n.language, {maximumFractionDigits: d, minimumFractionDigits: 0});
};
const tick = v => { const a = Math.abs(v); return a === 0 ? "0" : a < 0.01 || a >= 1e5 ? v.toExponential(1) : v.toLocaleString(appI18n.language, {maximumSignificantDigits: 3}); };
const utc = s => s ? s.replace("T", " ").replace(/:00(\+00:00|Z)?$/, "").slice(0, 16) : "—";
const hm = s => s ? s.slice(11, 16) : "";
const PALETTE = ["#126dc2", "#c2412d", "#17603a", "#6544a5", "#b07800", "#0f8b8d", "#7a1f5c"];
const MODEL = {itzi: "Itzï"};
const METHOD_LABEL = {nearest: T("nearest"), idw: "IDW", ordinary_kriging: T("ordinary kriging"), ked: T("kriging with ext. drift (elevation)"), bilinear: T("bilinear"), triangle: T("triangle")};
const SOURCE_LABEL = {icon_forecast: T("ICON-D2 forecast"), stations: T("Stations"), radar: "RADOLAN YW", icon_archive: T("ICON-D2 archive"), icon_openmeteo: "ICON-D2 Open-Meteo"};

function chart(canvas, series, o = {}) {
  for (const previous of graphs.keys()) if (!previous.isConnected) graphs.delete(previous);
  graphs.set(canvas, {series, options: o});
  // draw at the displayed size so text is not stretched by CSS scaling
  if (!canvas.dataset.h) canvas.dataset.h = canvas.height;
  const cw = canvas.clientWidth; if (cw > 0 && canvas.width !== cw) { canvas.width = cw; canvas.height = +canvas.dataset.h; }
  const ctx = canvas.getContext("2d"), W = canvas.width, H = canvas.height, m = {l: 70, r: 14, t: 26, b: o.noX ? 12 : 34};
  ctx.clearRect(0, 0, W, H);
  const pts = series.flatMap(s => s.x.map((x, i) => [x, s.y[i]])).filter(p => p[1] !== null && Number.isFinite(p[1]));
  ctx.font = "12px sans-serif"; ctx.fillStyle = "#465a72";
  if (!pts.length) { ctx.fillText(String(o.empty || T("No data")), m.l, H / 2); return; }
  let x0 = o.xmin ?? Math.min(...pts.map(p => p[0])), x1 = o.xmax ?? Math.max(...pts.map(p => p[0]));
  let y0 = Math.min(0, ...pts.map(p => p[1])), y1 = Math.max(...pts.map(p => p[1]));
  if (y1 === y0) y1 = y0 + 1; if (x1 === x0) x1 = x0 + 1; y1 += (y1 - y0) * .05;
  const X = x => m.l + (x - x0) / (x1 - x0) * (W - m.l - m.r), Y = y => H - m.b - (y - y0) / (y1 - y0) * (H - m.t - m.b);
  ctx.strokeStyle = "#dbe5f0"; ctx.lineWidth = 1;
  for (let i = 0; i <= 3; i++) { const v = y0 + (y1 - y0) * i / 3; ctx.beginPath(); ctx.moveTo(m.l, Y(v)); ctx.lineTo(W - m.r, Y(v)); ctx.stroke(); ctx.fillText(String(tick(v)), 4, Y(v) + 4); }
  if (!o.noX) for (let i = 0; i <= 6; i++) { const v = x0 + (x1 - x0) * i / 6; ctx.fillText(String(o.xlabel ? o.xlabel(v) : tick(v)), Math.min(X(v) - 18, W - 70), H - 12); }
  if (o.ytitle) { ctx.font = "bold 12px sans-serif"; ctx.fillText(String(typeof o.ytitle === "function" ? o.ytitle() : o.ytitle), 4, 14); ctx.font = "12px sans-serif"; }
  series.forEach(s => {
    ctx.strokeStyle = ctx.fillStyle = s.color; ctx.lineWidth = s.width || 1.8; ctx.setLineDash(s.dash || []);
    if (s.bars) {
      const w = Math.max(1, (X(x0 + s.bars) - X(x0)) / (o.barGroups || 1) - 1), off = (s.barIndex || 0) * w;
      s.x.forEach((x, i) => { const y = s.y[i]; if (Number.isFinite(y)) ctx.fillRect(X(x) + off, Y(y), w, Y(0) - Y(y)); });
    } else {
      ctx.beginPath(); let open = false;
      s.x.forEach((x, i) => { const y = s.y[i]; const bad = s.flags && s.flags[i] !== "ok"; if (y === null || !Number.isFinite(y) || bad) { open = false; return; } open ? ctx.lineTo(X(x), Y(y)) : ctx.moveTo(X(x), Y(y)); open = true; });
      ctx.stroke();
      if (s.flags) { ctx.fillStyle = "#c2412d"; s.x.forEach((x, i) => { if (s.flags[i] !== "ok" && Number.isFinite(s.y[i])) ctx.fillRect(X(x) - 2, Y(s.y[i]) - 2, 4, 4); }); }
    }
    ctx.setLineDash([]);
  });
}
const timeLabel = ms => new Date(ms).toISOString().slice(11, 16);
const dateLabel = ms => new Intl.DateTimeFormat(appI18n.language, {month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "UTC"}).format(new Date(ms));

// ------------------------------------------------------------------ coordinates (ETRS89 / UTM 32N <-> geographic)
// Krüger series as in analysis/data_acquisition/precipitation/event_fields.py (GRS80).
const UTM = (() => {
  const A = 6378137.0, F = 1 / 298.257222101, N = F / (2 - F), AA = A / (1 + N) * (1 + N * N / 4 + N ** 4 / 64);
  const AL = [N / 2 - 2 * N * N / 3 + 5 * N ** 3 / 16, 13 * N * N / 48 - 3 * N ** 3 / 5, 61 * N ** 3 / 240];
  const BE = [N / 2 - 2 * N * N / 3 + 37 * N ** 3 / 96, N * N / 48 + N ** 3 / 15, 17 * N ** 3 / 480];
  const DE = [2 * N - 2 * N * N / 3 - 2 * N ** 3, 7 * N * N / 3 - 8 * N ** 3 / 5, 56 * N ** 3 / 15];
  const K0 = 0.9996, L0 = 9 * Math.PI / 180, FE = 500000, E = 2 * Math.sqrt(N) / (1 + N);
  return {
    fromLonLat(lon, lat) {
      const p = lat * Math.PI / 180, dl = lon * Math.PI / 180 - L0;
      const t = Math.sinh(Math.atanh(Math.sin(p)) - E * Math.atanh(E * Math.sin(p)));
      const xi = Math.atan2(t, Math.cos(dl)), eta = Math.atanh(Math.sin(dl) / Math.sqrt(1 + t * t));
      let x = eta, y = xi;
      AL.forEach((a, i) => { const j = 2 * (i + 1); x += a * Math.cos(j * xi) * Math.sinh(j * eta); y += a * Math.sin(j * xi) * Math.cosh(j * eta); });
      return [FE + K0 * AA * x, K0 * AA * y];
    },
    toLonLat(x, y) {
      const xi = y / (K0 * AA), eta = (x - FE) / (K0 * AA); let xi2 = xi, eta2 = eta;
      BE.forEach((b, i) => { const j = 2 * (i + 1); xi2 -= b * Math.sin(j * xi) * Math.cosh(j * eta); eta2 -= b * Math.cos(j * xi) * Math.sinh(j * eta); });
      const chi = Math.asin(Math.sin(xi2) / Math.cosh(eta2)); let lat = chi;
      DE.forEach((d, i) => { lat += d * Math.sin(2 * (i + 1) * chi); });
      return [(L0 + Math.atan2(Math.sinh(eta2), Math.cos(xi2))) * 180 / Math.PI, lat * 180 / Math.PI];
    },
  };
})();
// Background: OpenTopoMap raster tiles (Web Mercator), drawn per tile with an affine transform
// fitted to the tile corners in UTM; over one 256 px tile the projection difference is far below a pixel.
// Tiles from tile.opentopomap.org, licence CC-BY-SA; attribution is drawn on every map.
// Keyless official German base maps (BKG/AdV) on the WMTS of sgx.geodatenzentrum.de in Web Mercator:
// basemap.de Web Raster (CC BY 4.0) and TopPlusOpen (dl-de/by-2-0), each also in grey.
const BKG = (service, layer, matrix) => (z, x, y) => `https://sgx.geodatenzentrum.de/${service}/tile/1.0.0/${layer}/default/${matrix}/${z}/${y}/${x}.png`;
const BASEMAP_DE_ATTR = `© GeoBasis-DE / BKG (${new Date().getUTCFullYear()}) CC BY 4.0`;
const TOPPLUS_ATTR = `Kartendarstellung: © BKG (${new Date().getUTCFullYear()}) dl-de/by-2-0, Datenquellen: sgx.geodatenzentrum.de/web_public/gdz/datenquellen/datenquellen_topplusopen.html`;
const BASEMAPS = {
  basemapde_grau: {name: "basemap.de grey (BKG)", url: BKG("wmts_basemapde", "de_basemapde_web_raster_grau", "GLOBAL_WEBMERCATOR"), max: 18, attr: BASEMAP_DE_ATTR},
  basemapde_farbe: {name: "basemap.de colour (BKG)", url: BKG("wmts_basemapde", "de_basemapde_web_raster_farbe", "GLOBAL_WEBMERCATOR"), max: 18, attr: BASEMAP_DE_ATTR},
  topplus_light_grau: {name: "TopPlusOpen light grey (BKG)", url: BKG("wmts_topplus_open", "web_light_grau", "WEBMERCATOR"), max: 18, attr: TOPPLUS_ATTR},
  topplus_grau: {name: "TopPlusOpen grey (BKG)", url: BKG("wmts_topplus_open", "web_grau", "WEBMERCATOR"), max: 18, attr: TOPPLUS_ATTR},
  topo: {name: "OpenTopoMap (topographic)", url: (z, x, y) => `https://tile.opentopomap.org/${z}/${x}/${y}.png`, max: 17,
         attr: "Map data © OpenStreetMap contributors, SRTM · map style © OpenTopoMap (CC-BY-SA)"},
  osm: {name: "OpenStreetMap (standard)", url: (z, x, y) => `https://tile.openstreetmap.org/${z}/${x}/${y}.png`, max: 19, attr: "© OpenStreetMap contributors"},
  none: {name: "No base map"},
};
const tileCache = new Map();

const tileLonLat = (x, y, z) => { const n = 2 ** z; return [x / n * 360 - 180, Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) * 180 / Math.PI]; };
const lonLatTile = (lon, lat, z) => { const n = 2 ** z, r = lat * Math.PI / 180; return [(lon + 180) / 360 * n, (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * n]; };

// ------------------------------------------------------------------ zoomable map
function rasterImage(grid, values, color) {
    const off = document.createElement("canvas"); off.width = grid.width; off.height = grid.height;
    const img = off.getContext("2d").createImageData(grid.width, grid.height);
    for (let i = 0; i < values.length; i++) { const v = values[i]; if (v === -9999 || !Number.isFinite(v)) continue; const [r, g, b, a] = color(v); img.data[4 * i] = r; img.data[4 * i + 1] = g; img.data[4 * i + 2] = b; img.data[4 * i + 3] = a; }
    off.getContext("2d").putImageData(img, 0, 0);
    return off;
}

class MapView {
  constructor(canvas, opts = {}) {
    mapViews.add(this); this.c = canvas; this.ctx = canvas.getContext("2d"); this.box = canvas.parentElement; this.tip = this.box.querySelector(".maptip");
    this.opts = opts; this.k = 1; this.ox = 0; this.oy = 0; this.raster = null; this.bounds = null;
    canvas.addEventListener("wheel", e => { e.preventDefault(); const [px, py] = this.px(e); this.zoomAt(px, py, e.deltaY < 0 ? 1.25 : 0.8); }, {passive: false});
    canvas.addEventListener("pointerdown", e => { this.drag = {x: e.clientX, y: e.clientY, ox: this.ox, oy: this.oy, moved: false}; canvas.setPointerCapture(e.pointerId); canvas.classList.add("dragging"); });
    canvas.addEventListener("pointermove", e => {
      if (this.drag) { const s = this.c.width / this.c.getBoundingClientRect().width; const dx = (e.clientX - this.drag.x) * s, dy = (e.clientY - this.drag.y) * s; if (Math.abs(dx) + Math.abs(dy) > 3) this.drag.moved = true; this.ox = this.drag.ox + dx; this.oy = this.drag.oy + dy; this.draw(); this.opts.onViewChange?.(this); }
      this.hover(e);
    });
    canvas.addEventListener("pointerup", e => { const d = this.drag; this.drag = null; canvas.classList.remove("dragging"); if (d && !d.moved && this.opts.onClick) this.opts.onClick(this.world(...this.px(e)), this); });
    canvas.addEventListener("pointerleave", () => { if (this.tip) this.tip.style.display = "none"; });
    canvas.addEventListener("dblclick", () => this.reset());
    this.box.querySelectorAll(".mapctl button").forEach(b => b.addEventListener("click", () => b.dataset.z === "reset" ? this.reset() : this.zoomAt(this.c.width / 2, this.c.height / 2, b.dataset.z === "in" ? 1.5 : 1 / 1.5)));
    this.opacity = opts.opacity ?? 0.8; this.bgOpacity = opts.bgOpacity ?? 1; this.basemap = opts.basemap || "basemapde_farbe";
    const panel = document.createElement("div"); panel.className = "maplayers";
    panel.innerHTML = `<button type="button" class="maplayers-toggle" data-i18n-title="Base map and opacity" title="Base map and opacity">Layers ▾</button><div class="maplayers-body" hidden><label><span data-i18n="Base map">Base map</span> <select data-help="basemap"></select></label>
      <label><span data-i18n="Base map opacity">Base map opacity</span> <input type="range" data-help="basemap-opacity" min="0" max="1" step="0.05" value="${this.bgOpacity}"></label>
      <label><span data-i18n="Overlay opacity">Overlay opacity</span> <input type="range" data-help="overlay-opacity" min="0" max="1" step="0.05" value="${this.opacity}"></label></div>`;
    const toggle = panel.querySelector(".maplayers-toggle"), body = panel.querySelector(".maplayers-body");
    appI18n.apply(panel);
    const show = open => { body.hidden = !open; uiText(toggle, () => (open ? T("Layers ▴") : T("Layers ▾"))); };
    show(false);
    toggle.addEventListener("click", () => show(body.hidden));
    this.dismissLayers = e => { if (!panel.contains(e.target) && !e.target.closest("#field-help")) show(false); };
    document.addEventListener("pointerdown", this.dismissLayers);
    const base = panel.querySelector("select"), [bgo, op] = panel.querySelectorAll("input");
    base.replaceChildren(...Object.entries(BASEMAPS).map(([k, v]) => option(() => T(v.name), k))); base.value = this.basemap;
    base.addEventListener("change", () => { this.basemap = base.value; this.draw(); show(false); });
    bgo.addEventListener("input", () => { this.bgOpacity = Number(bgo.value); this.draw(); });
    op.addEventListener("input", () => { this.opacity = Number(op.value); this.draw(); });
    ["pointerdown", "wheel", "dblclick"].forEach(t => panel.addEventListener(t, e => e.stopPropagation()));
    this.box.append(panel);
    if (typeof workspaceHelp !== "undefined") workspaceHelp.attach(panel);
  }
  dispose() { document.removeEventListener("pointerdown", this.dismissLayers); mapViews.delete(this); }
  drawTiles(ctx, source, alpha) {
    if (!source || !source.url || !this.bounds || alpha <= 0) return;
    const W = this.c.width, H = this.c.height, mpp = 1 / this.scale();
    const [, latc] = UTM.toLonLat(...this.world(W / 2, H / 2));
    const z = Math.max(8, Math.min(source.max || 17, Math.round(Math.log2(156543.03 * Math.cos(latc * Math.PI / 180) / mpp))));
    const corners = [[0, 0], [W, 0], [0, H], [W, H]].map(([px, py]) => lonLatTile(...UTM.toLonLat(...this.world(px, py)), z));
    const x0 = Math.floor(Math.min(...corners.map(c => c[0]))), x1 = Math.floor(Math.max(...corners.map(c => c[0])));
    const y0 = Math.floor(Math.min(...corners.map(c => c[1]))), y1 = Math.floor(Math.max(...corners.map(c => c[1])));
    if ((x1 - x0 + 1) * (y1 - y0 + 1) > 80) return;
    for (let tx = x0; tx <= x1; tx++) for (let ty = y0; ty <= y1; ty++) {
      const url = source.url(z, tx, ty); let img = tileCache.get(url);
      if (!img) { img = new Image(); img.onload = () => this.draw(); img.src = url; tileCache.set(url, img); }
      if (!img.complete || !img.naturalWidth) continue;
      const screen = (x, y) => { const [ux, uy] = UTM.fromLonLat(...tileLonLat(x, y, z)); return [this.sx(ux), this.sy(uy)]; };
      const nw = screen(tx, ty), ne = screen(tx + 1, ty), sw = screen(tx, ty + 1);
      ctx.save(); ctx.globalAlpha = alpha; ctx.setTransform((ne[0] - nw[0]) / 256, (ne[1] - nw[1]) / 256, (sw[0] - nw[0]) / 256, (sw[1] - nw[1]) / 256, nw[0], nw[1]);
      ctx.drawImage(img, 0, 0, 256.6, 256.6); ctx.restore();
    }
  }
  px(e) { const r = this.c.getBoundingClientRect(); return [(e.clientX - r.left) * this.c.width / r.width, (e.clientY - r.top) * this.c.height / r.height]; }
  setBounds(b) { this.bounds = b; this.reset(); }
  reset() { if (!this.bounds) return; const [x0, y0, x1, y1] = this.bounds; this.base = Math.min((this.c.width - 30) / (x1 - x0), (this.c.height - 30) / (y1 - y0)); this.k = 1; this.ox = (this.c.width - (x1 - x0) * this.base) / 2; this.oy = (this.c.height - (y1 - y0) * this.base) / 2; this.draw(); this.opts.onViewChange?.(this); }
  scale() { return this.base * this.k; }
  sx(x) { return this.ox + (x - this.bounds[0]) * this.scale(); }
  sy(y) { return this.oy + (this.bounds[3] - y) * this.scale(); }
  world(px, py) { return [this.bounds[0] + (px - this.ox) / this.scale(), this.bounds[3] - (py - this.oy) / this.scale()]; }
  zoomAt(px, py, f) { const [wx, wy] = this.world(px, py); this.k = Math.min(200, Math.max(0.5, this.k * f)); this.ox = px - (wx - this.bounds[0]) * this.scale(); this.oy = py - (this.bounds[3] - wy) * this.scale(); this.draw(); this.opts.onViewChange?.(this); }
  setRaster(grid, values, color, unit, background = false) {
    const off = rasterImage(grid, values, color);
    this[background ? "backgroundRaster" : "raster"] = {grid, values, off, unit};
    const b = [grid.west, grid.north - grid.height * grid.step, grid.west + grid.width * grid.step, grid.north];
    if (!this.bounds || this.bounds.join() !== b.join()) this.setBounds(b); else this.draw();
  }
  draw() {
    const ctx = this.ctx; ctx.clearRect(0, 0, this.c.width, this.c.height);
    if (!this.bounds) return;
    const base = BASEMAPS[this.basemap];
    this.drawTiles(ctx, base, this.bgOpacity);
    if (this.backgroundRaster) {
      const {grid: g, off} = this.backgroundRaster;
      ctx.globalAlpha = this.soilOpacity ?? .55;
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(off, this.sx(g.west), this.sy(g.north), g.width * g.step * this.scale(), g.height * g.step * this.scale());
    }
    ctx.globalAlpha = this.opacity;
    if (this.raster) { const g = this.raster.grid; ctx.imageSmoothingEnabled = false; ctx.drawImage(this.raster.off, this.sx(g.west), this.sy(g.north), g.width * g.step * this.scale(), g.height * g.step * this.scale()); }
    if (this.opts.overlay) this.opts.overlay(ctx, this);
    ctx.globalAlpha = 1;
    const ATTRIBUTION = base.attr || "";
    if (ATTRIBUTION) { ctx.font = "11px sans-serif"; const w = ctx.measureText(ATTRIBUTION).width; ctx.fillStyle = "#ffffffcc"; ctx.fillRect(this.c.width - w - 10, this.c.height - 18, w + 10, 18); ctx.fillStyle = "#33475b"; ctx.fillText(String(ATTRIBUTION), this.c.width - w - 5, this.c.height - 5); }
    const metres = 1000, len = metres * this.scale(); let m = metres; while (len * m / metres > 160) m /= 2; while (len * m / metres < 60) m *= 2;
    const L = m * this.scale(); ctx.fillStyle = "#12253d"; ctx.fillRect(14, this.c.height - 40, L, 4); ctx.font = "12px sans-serif"; ctx.fillText(String(m >= 1000 ? T("{v0} km", {v0: (m / 1000)}) : m + " m"), 14, this.c.height - 46);
  }
  hover(e) {
    if (!this.tip || !this.bounds) return;
    const [px, py] = this.px(e), [x, y] = this.world(px, py); let text = this.opts.hoverText ? this.opts.hoverText(x, y, this) : null;
    if (!text && this.raster) { const g = this.raster.grid, col = Math.floor((x - g.west) / g.step), row = Math.floor((g.north - y) / g.step);
      if (col >= 0 && row >= 0 && col < g.width && row < g.height) { const v = this.raster.values[row * g.width + col]; if (v !== -9999 && Number.isFinite(v)) text = `${fmt(v, 3)} ${this.raster.unit}`; } }
    if (!text) { this.tip.style.display = "none"; return; }
    const r = this.c.getBoundingClientRect(); uiText(this.tip, () => (text)); this.tip.style.display = "block";
    this.tip.style.left = (e.clientX - r.left + 12) + "px"; this.tip.style.top = (e.clientY - r.top + 12) + "px";
  }
}
function ramp(stops) {  // stops: [[value, [r,g,b,a]], ...]
  return v => { if (v <= stops[0][0]) return stops[0][1]; for (let i = 1; i < stops.length; i++) if (v <= stops[i][0]) { const [a, ca] = stops[i - 1], [b, cb] = stops[i], f = (v - a) / (b - a); return ca.map((c, j) => Math.round(c + (cb[j] - c) * f)); } return stops[stops.length - 1][1]; };
}
function scaleBar(el, stops, unit, label) {
  el.replaceChildren(make("span", () => (label))); const bar = make("span", undefined, "bar");
  bar.style.background = `linear-gradient(90deg, ${stops.map(s => `rgba(${s[1][0]},${s[1][1]},${s[1][2]},${(s[1][3] / 255).toFixed(2)})`).join(",")})`;
  el.append(make("span", () => (fmt(stops[0][0], 2))), bar, make("span", () => (fmt(stops[stops.length - 1][0], 2) + " " + unit)));
}

const INFILTRATION_DISPLAY = {
  saturated_conductivity: {label: "Saturated conductivity (mm/h)", unit: "mm/h", ticks: [0, 1, 3.4, 6.5, 11]},
  suction_deficit: {label: "Suction head × moisture deficit (mm)", unit: "mm", ticks: [0, 10, 25, 50, 100]},
  impervious_fraction: {label: "Impervious fraction", unit: "%", ticks: [0, 10, 50, 80, 100]},
};
function drawInfiltration(map, legend, grid, values, key) {
  const display = infiltrationColors(values, key);
  map.setRaster(grid, display.values, ramp(display.stops), display.unit);
  scaleBar(legend, display.stops, display.unit, T(INFILTRATION_DISPLAY[key].label));
}
function infiltrationColors(values, key) {
  const {label, unit, ticks} = INFILTRATION_DISPLAY[key];
  if (key === "impervious_fraction") values = values.map(value => value === -9999 ? value : value * 100);
  const colors = [[248, 239, 191, 225], [250, 195, 115, 235], [224, 122, 59, 245],
                  [175, 62, 77, 250], [92, 24, 84, 255]];
  const maximum = values.reduce((max, value) => Number.isFinite(value) ? Math.max(max, value) : max, ticks.at(-1));
  const stops = ticks.map((value, i) => [i === ticks.length - 1 ? maximum : value, colors[i]]);
  return {values, stops, unit};
}

function configureSoilBackground(map, grid, info, loader) {
  map.soilRevision = (map.soilRevision || 0) + 1;
  map.backgroundRaster = null;
  if (!map.soilControls) {
    const root = make("div", undefined, "soil-background-controls");
    const label = make("label"), select = make("select");
    label.append(make("span", () => T("Soil background · parameter map")), select);
    uiText(select, () => T("Soil background · parameter map"), "aria-label");
    const opacityLabel = make("label"), opacity = make("input");
    opacity.type = "range"; opacity.min = "0"; opacity.max = "1"; opacity.step = ".05"; opacity.value = ".55";
    opacityLabel.append(make("span", () => T("Soil background opacity")), opacity);
    const legend = make("div", undefined, "scale soil-background-scale");
    root.append(label, opacityLabel, legend);
    map.box.querySelector(".maplayers-body").append(root);
    map.soilControls = {root, select, opacity, legend};
    opacity.addEventListener("input", () => {map.soilOpacity = Number(opacity.value); map.draw();});
  }
  const {root, select, opacity, legend} = map.soilControls;
  root.hidden = !info;
  legend.replaceChildren();
  const previous = select.value;
  select.replaceChildren(option(() => T("No soil background"), ""),
    ...(info?.layers || []).map(key => option(() => T(INFILTRATION_DISPLAY[key].label), key)));
  select.value = info?.layers.includes(previous) ? previous : "";
  const draw = async () => {
    const request = ++map.soilRevision, key = select.value;
    map.backgroundRaster = null; legend.replaceChildren(); map.draw();
    if (!key) return;
    try {
      const raw = await loader(key);
      if (request !== map.soilRevision || select.value !== key) return;
      const display = infiltrationColors(raw, key);
      map.soilOpacity = Number(opacity.value);
      map.setRaster(grid, display.values, ramp(display.stops), display.unit, true);
      scaleBar(legend, display.stops, display.unit, T(INFILTRATION_DISPLAY[key].label));
    } catch (error) {if (request === map.soilRevision) uiText(legend, () => appI18n.error(error.message));}
  };
  select.onchange = draw;
  if (info) draw(); else map.draw();
}

function infiltrationTable(target, parameters) {
  const labels = {
    soil: "Soil source", land_cover: "Land cover", initial_moisture: "Initial soil moisture",
    soil_texture_proxies: "Soil group → texture proxy", soil_extrapolated_cells: "Cells with extrapolated soil",
    saturated_organic_water_cells: "Peat and water cells treated as saturated",
    assumptions: "Model assumptions", parameter_source: "Parameter reference",
  };
  const table = make("table", undefined, "data"), body = make("tbody");
  for (const [key, value] of Object.entries(parameters)) {
    if (!labels[key]) continue;
    const row = make("tr"), header = make("th", T(labels[key])), cell = make("td");
    header.scope = "row";
    if (key === "parameter_source" && typeof value === "string" && value.startsWith("https://")) {
      const link = make("a", T("Parameter reference"));
      link.href = value;
      cell.append(link);
    } else if (Array.isArray(value)) {
      const list = make("ul");
      for (const item of value) list.append(make("li", () => appI18n.known(item)));
      cell.append(list);
    } else if (value && typeof value === "object") {
      uiText(cell, () => Object.entries(value).map(([id, texture]) => id + " → " + appI18n.known(texture)).join(", "));
    } else {
      uiText(cell, () => typeof value === "number" ? fmt(value, 0) : appI18n.known(value));
    }
    row.append(header, cell);
    body.append(row);
  }
  table.append(body);
  target.replaceChildren(table);
}


function throughflow(e, s, g) {   // cell discharge max(inflow, outflow) from east/south edge flows (m3/s)
  const W = g.width, out = new Float32Array(e.length), v = a => (a === -9999 || !Number.isFinite(a) ? 0 : a);
  for (let i = 0; i < e.length; i++) {
    const c = i % W, east = v(e[i]), west = c > 0 ? v(e[i - 1]) : 0, south = v(s[i]), north = i >= W ? v(s[i - W]) : 0;
    const inflow = Math.max(west, 0) + Math.max(-east, 0) + Math.max(north, 0) + Math.max(-south, 0);
    const outflow = Math.max(east, 0) + Math.max(-west, 0) + Math.max(south, 0) + Math.max(-north, 0);
    out[i] = Math.max(inflow, outflow) || -9999;
  }
  return out;
}

document.addEventListener("station-language-change", () => {
  for (const [canvas, saved] of graphs) if (canvas.isConnected) chart(canvas, saved.series, saved.options);
  for (const map of mapViews) map.draw();
});
