/* Local Web Mercator inventory map. No network requests unless a base map is selected.
   Tile positioning follows the existing workspace MapView; no vendor library is needed. */
"use strict";

class InventoryMap {
  static groups = {
    distance: {label: "Distance / ultrasonic", color: "#006bd6"},
    pressure: {label: "Pressure / water depth", color: "#e13b20"},
    logger: {label: "Logger / HOBO", color: "#8128c8"},
    sensor: {label: "Other sensors", color: "#00864b"},
    gateway: {label: "Gateway", color: "#b97b00"},
    radio: {label: "Radio node", color: "#008b99"},
    other: {label: "Other equipment", color: "#596474"},
    unknown: {label: "Device group unknown", color: "#64717a"},
  };
  groupGlyph(key) {
    const paths = {
      distance: "M5 4h14M12 4v3M8 10a6 6 0 0 0 8 0M5 13a10 10 0 0 0 14 0M3 17h18",
      pressure: "M12 3C10 7 5 11 5 15a7 7 0 0 0 14 0c0-4-5-8-7-12ZM8 15a4 4 0 0 0 4 4",
      logger: "M6 3h12v18H6ZM9 7h6M9 12h2l2 4 2-4",
      sensor: "m12 3 8 9-8 9-8-9ZM12 8v8M8 12h8",
      gateway: "M12 6v15M7 21h10M8 11a6 6 0 0 1 0-8M16 11a6 6 0 0 0 0-8",
      radio: "M3 7a14 14 0 0 1 18 0M6 11a9 9 0 0 1 12 0M9 15a4 4 0 0 1 6 0M12 19h.01",
      other: "M5 5h14v14H5ZM9 9h6v6H9Z",
      unknown: "M8 8a4 4 0 1 1 6 3c-2 1-2 2-2 4M12 19h.01",
      multiple: "M6 12h12M12 6v12",
    };
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("focusable", "false");
    svg.setAttribute("aria-hidden", "true"); svg.dataset.glyph = key;
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", paths[key]); svg.append(path);
    return svg;
  }
  groupFor(family, kind = "sensor") {
    const known = {"DDS75-LB": "distance", "PS-LB": "pressure", "HOBO": "logger"};
    return known[family] || {sensor: "sensor", logger: "logger", gateway: "gateway", radio_node: "radio", other: "other"}[kind] || "other";
  }
  siteGroups(data, site) {
    const groups = new Map(), now = Date.parse(data.as_of_utc);
    const devices = new Map((data.devices || []).map(device => [device.device_id, device]));
    const streams = data.streams || [];
    for (const deployment of data.deployments || []) {
      const start = Date.parse(deployment.start_utc), end = deployment.end_utc ? Date.parse(deployment.end_utc) : null;
      if (deployment.site_id !== site.site_id || !Number.isFinite(now) || !Number.isFinite(start) || start > now ||
          (end !== null && (!Number.isFinite(end) || end <= now))) continue;
      const device = devices.get(deployment.device_id);
      if (!device) continue;
      // Use explicit family/model metadata; never infer type from an inventory ID,
      // manufacturer, source-number suffix or receiving gateway.
      const families = streams.filter(stream => stream.device_id === device.device_id).map(stream => stream.sensor_family);
      for (const family of families.length ? families : [device.model]) groups.set(this.groupFor(family, device.kind), "deployed");
    }
    for (const family of site.sensor_families || []) {
      const group = this.groupFor(family);
      if (!groups.has(group)) groups.set(group, "planned");
    }
    if (!groups.size) groups.set("unknown", "unknown");
    return Object.keys(InventoryMap.groups).filter(key => groups.has(key)).map(key => ({key, basis: groups.get(key)}));
  }
  groupSymbol(key, basis = "deployed") {
    const definition = InventoryMap.groups[key], symbol = document.createElement("span");
    symbol.className = `device-group-symbol ${basis}`;
    symbol.dataset.group = key; symbol.dataset.basis = basis;
    symbol.style.setProperty("--group-color", definition.color);
    symbol.setAttribute("aria-hidden", "true");
    symbol.append(this.groupGlyph(key));
    return symbol;
  }
  renderGroupLegend(keys) {
    if (!this.groupLegend) return;
    this.groupLegend.replaceChildren();
    for (const key of Object.keys(InventoryMap.groups).filter(key => keys.has(key))) {
      const item = document.createElement("span"); item.className = "device-group-legend-item";
      const label = document.createElement("span"); label.textContent = this.message(InventoryMap.groups[key].label);
      item.append(this.groupSymbol(key, key === "unknown" ? "unknown" : "deployed"), label);
      this.groupLegend.append(item);
    }
  }
  message(key, values = {}) {
    return window.stationI18n ? String(stationI18n.t(key, values)) : key.replace(/\{(\w+)\}/g, (match, name) => String(values[name] ?? match));
  }
  constructor(onSelect) {
    this.canvas = document.querySelector("#station-map-canvas");
    this.context = this.canvas.getContext("2d");
    this.box = document.querySelector("#station-map");
    this.layer = document.querySelector("#station-map-markers");
    this.groupLegend = document.querySelector("#station-device-legend");
    this.onSelect = onSelect;
    this.center = [0.5, 0.5]; this.zoom = 2; this.points = []; this.markers = new Map(); this.tiles = new Map();
    this.positionKey = "";
    this.canvas.addEventListener("wheel", event => {
      event.preventDefault(); const rect = this.canvas.getBoundingClientRect();
      this.zoomAt(event.deltaY < 0 ? 1 : -1, event.clientX - rect.left, event.clientY - rect.top);
    }, {passive: false});
    this.canvas.addEventListener("pointerdown", event => {
      this.drag = {x: event.clientX, y: event.clientY, center: [...this.center]};
      this.canvas.setPointerCapture(event.pointerId);
    });
    this.canvas.addEventListener("pointermove", event => {
      const rect = this.canvas.getBoundingClientRect();
      if (this.drag) {
        const scale = 256 * 2 ** this.zoom;
        this.center = [this.drag.center[0] - (event.clientX - this.drag.x) / scale,
          this.drag.center[1] - (event.clientY - this.drag.y) / scale];
        this.draw();
      }
      const point = this.unproject(this.world(event.clientX - rect.left, event.clientY - rect.top));
      document.querySelector("#station-map-position").textContent = this.message("{latitude}°, {longitude}° · latitude, longitude", {latitude: point[1].toFixed(5), longitude: point[0].toFixed(5)});
    });
    for (const action of ["pointerup", "pointercancel", "lostpointercapture"]) this.canvas.addEventListener(action, () => { this.drag = null; });
    this.canvas.addEventListener("keydown", event => {
      if (["+", "="].includes(event.key)) this.zoomAt(1);
      else if (event.key === "-") this.zoomAt(-1);
      else if (event.key === "Home") this.fit();
      else if (event.key.startsWith("Arrow")) {
        const delta = 80 / (256 * 2 ** this.zoom);
        if (event.key === "ArrowLeft") this.center[0] -= delta;
        if (event.key === "ArrowRight") this.center[0] += delta;
        if (event.key === "ArrowUp") this.center[1] -= delta;
        if (event.key === "ArrowDown") this.center[1] += delta;
        this.draw();
      } else return;
      event.preventDefault();
    });
    document.querySelector("#station-map-in").addEventListener("click", () => this.zoomAt(1));
    document.querySelector("#station-map-out").addEventListener("click", () => this.zoomAt(-1));
    document.querySelector("#station-map-fit").addEventListener("click", () => this.fit());
    document.querySelector("#station-basemap").addEventListener("change", () => { document.querySelector("#station-map-position").textContent = ""; this.draw(); });
    document.querySelector("#station-labels").addEventListener("change", () => this.draw());
    new ResizeObserver(() => this.draw()).observe(this.box);
  }

  project(lon, lat) {
    const r = Math.max(-85.05112878, Math.min(85.05112878, lat)) * Math.PI / 180;
    return [(lon + 180) / 360, (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2];
  }
  unproject([x, y]) { return [x * 360 - 180, Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180 / Math.PI]; }
  screen([x, y]) { const scale = 256 * 2 ** this.zoom; return [(x - this.center[0]) * scale + this.width / 2, (y - this.center[1]) * scale + this.height / 2]; }
  world(x, y) { const scale = 256 * 2 ** this.zoom; return [(x - this.width / 2) / scale + this.center[0], (y - this.height / 2) / scale + this.center[1]]; }
  zoomAt(delta, x = this.width / 2, y = this.height / 2) {
    const anchor = this.world(x, y);
    this.zoom = Math.max(2, Math.min(19, this.zoom + delta));
    const scale = 256 * 2 ** this.zoom;
    this.center = [anchor[0] - (x - this.width / 2) / scale, anchor[1] - (y - this.height / 2) / scale];
    this.draw();
  }
  fit() {
    if (!this.points.length) { this.draw(); return; }
    const points = this.points.map(site => this.project(site.longitude, site.latitude));
    const minX = Math.min(...points.map(p => p[0])), maxX = Math.max(...points.map(p => p[0]));
    const minY = Math.min(...points.map(p => p[1])), maxY = Math.max(...points.map(p => p[1]));
    this.center = [(minX + maxX) / 2, (minY + maxY) / 2];
    const rect = this.box.getBoundingClientRect();
    this.zoom = Math.max(2, Math.min(17, Math.log2(Math.min(
      Math.max(100, rect.width - 90) / (256 * Math.max(maxX - minX, 0.00001)),
      Math.max(100, rect.height - 70) / (256 * Math.max(maxY - minY, 0.00001))))));
    this.draw();
  }
  setData(data, table, selected) {
    this.points = data.sites.filter(site => site.longitude !== null && site.latitude !== null);
    const nextKey = this.points.map(site => `${site.site_id}:${site.longitude}:${site.latitude}`).join("|");
    this.layer.replaceChildren(); this.markers.clear();
    const visibleGroups = new Set();
    for (const site of this.points) {
      const marker = document.createElement("button");
      marker.type = "button"; marker.dataset.siteId = site.site_id;
      const label = document.createElement("span"); label.className = "map-label";
      marker.title = `${site.name} · ${this.message(site.record_status.replace(/^./, c => c.toUpperCase()))}`;
      if (this.groupLegend) {
        const groups = this.siteGroups(data, site);
        marker.dataset.groups = groups.map(group => group.key).join(" ");
        marker.dataset.groupStates = groups.map(group => `${group.key}:${group.basis}`).join(" ");
        const disc = document.createElement("span"); disc.className = "device-group-disc";
        disc.setAttribute("aria-hidden", "true");
        const colors = groups.map(group => InventoryMap.groups[group.key].color);
        disc.style.background = colors.length === 1 ? colors[0] : `conic-gradient(${colors.map((color, i) => `${color} ${i / colors.length * 100}% ${(i + 1) / colors.length * 100}%`).join(", ")})`;
        disc.append(this.groupGlyph(groups.length === 1 ? groups[0].key : "multiple"));
        marker.append(disc);
        for (const group of groups) {
          visibleGroups.add(group.key);
          const basis = {deployed: "Recorded deployment", planned: "Planned equipment", unknown: "No device group recorded"}[group.basis];
          marker.title += ` · ${this.message(InventoryMap.groups[group.key].label)} (${this.message(basis)})`;
        }
      } else {
        const dot = document.createElement("span"); dot.className = "map-dot"; marker.append(dot);
      }
      marker.append(label);
      marker.setAttribute("aria-label", marker.title);
      let active = table === "sites" && selected === site.site_id;
      if (table === "stations") active = selected === site.station_id;
      if (table === "devices") active = data.deployments.some(row => row.device_id === selected && row.site_id === site.site_id &&
        Date.parse(row.start_utc) <= Date.parse(data.as_of_utc) && (!row.end_utc || Date.parse(row.end_utc) > Date.parse(data.as_of_utc)));
      if (table === "deployments") active = data.deployments.some(row => row.deployment_id === selected && row.site_id === site.site_id);
      marker.className = `site-marker ${site.record_status}${this.groupLegend ? " with-device-groups" : ""}${active ? " selected" : ""}`;
      marker.addEventListener("click", () => this.onSelect(site.site_id));
      for (const name of ["pointerenter", "focus"]) marker.addEventListener(name, () => { this.hovered = site.site_id; this.draw(); });
      for (const name of ["pointerleave", "blur"]) marker.addEventListener(name, () => { this.hovered = null; this.draw(); });
      this.markers.set(site.site_id, marker); this.layer.append(marker);
    }
    this.renderGroupLegend(visibleGroups);
    const planned = this.points.filter(site => site.record_status === "planned").length;
    document.querySelector("#map-summary").textContent = this.message(this.groupLegend ?
      "{count} located sites · {planned} planned · color: device group; segments: multiple groups. Hover for planning and deployment details." :
      "{count} located sites · {planned} planned · select a marker to open its record. Equipment without a confirmed assignment is not placed on the map.", {count: this.points.length, planned});
    if (nextKey !== this.positionKey) { this.positionKey = nextKey; this.fit(); } else this.draw();
  }
  drawGrid() {
    const ctx = this.context;
    const [left, top] = this.unproject(this.world(0, 0));
    const [right, bottom] = this.unproject(this.world(this.width, this.height));
    const steps = [.0001, .0002, .0005, .001, .002, .005, .01, .02, .05, .1, .2, .5, 1, 2, 5, 10, 20, 45, 90];
    const step = steps.find(value => value >= Math.max(right - left, top - bottom) / 7) || 90;
    ctx.strokeStyle = "#d3dfd1"; ctx.fillStyle = "#81987e"; ctx.font = "11px system-ui"; ctx.lineWidth = 1;
    const decimals = Math.max(0, Math.ceil(-Math.log10(step)));
    for (let lon = Math.ceil(left / step) * step; lon <= right; lon += step) {
      const x = this.screen(this.project(lon, 0))[0];
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, this.height); ctx.stroke(); ctx.fillText(lon.toFixed(decimals) + "°", x + 3, 17);
    }
    for (let lat = Math.ceil(bottom / step) * step; lat <= top; lat += step) {
      const y = this.screen(this.project(0, lat))[1];
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(this.width, y); ctx.stroke(); ctx.fillText(lat.toFixed(decimals) + "°", 5, y - 5);
    }
  }
  drawTiles() {
    const source = document.querySelector("#station-basemap").value;
    const level = Math.floor(this.zoom), n = 2 ** level, size = 256 * 2 ** (this.zoom - level), origin = this.screen([0, 0]);
    const x0 = Math.max(0, Math.floor(-origin[0] / size)), y0 = Math.max(0, Math.floor(-origin[1] / size));
    const x1 = Math.min(n - 1, Math.floor((this.width - origin[0]) / size)), y1 = Math.min(n - 1, Math.floor((this.height - origin[1]) / size));
    for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) {
      const url = source === "topo" ? `https://tile.opentopomap.org/${level}/${x}/${y}.png` : `https://tile.openstreetmap.org/${level}/${x}/${y}.png`;
      let image = this.tiles.get(url);
      if (!image) {
        image = new Image(); image.onload = () => this.draw(); image.src = url;
        image.onerror = () => { document.querySelector("#station-map-position").textContent = this.message("Background unavailable. Choose another map."); };
        this.tiles.set(url, image);
        if (this.tiles.size > 256) this.tiles.delete(this.tiles.keys().next().value);
      }
      if (image.complete && image.naturalWidth) this.context.drawImage(image, origin[0] + x * size, origin[1] + y * size, size, size);
    }
  }
  draw() {
    const rect = this.box.getBoundingClientRect();
    this.width = rect.width; this.height = rect.height;
    const ratio = window.devicePixelRatio || 1;
    this.canvas.width = Math.round(this.width * ratio); this.canvas.height = Math.round(this.height * ratio);
    this.context.setTransform(ratio, 0, 0, ratio, 0, 0);
    this.context.fillStyle = "#eaf0e9"; this.context.fillRect(0, 0, this.width, this.height);
    this.drawGrid();
    const source = document.querySelector("#station-basemap").value;
    const online = source !== "none";
    const attribution = document.querySelector("#station-map-attribution");
    attribution.hidden = !online;
    attribution.textContent = source === "topo" ? "© OpenStreetMap contributors · SRTM · OpenTopoMap (CC BY-SA)" : "© OpenStreetMap contributors";
    this.canvas.style.filter = source === "osm-grey" ? "grayscale(1)" : "none";
    if (online && this.points.length) this.drawTiles();
    this.box.dataset.zoom = String(this.zoom);
    for (const site of this.points) {
      const [x, y] = this.screen(this.project(site.longitude, site.latitude));
      const marker = this.markers.get(site.site_id);
      const mode = document.querySelector("#station-labels").value;
      const show = mode !== "none" && (mode !== "auto" || this.hovered === site.site_id || marker.classList.contains("selected"));
      const label = marker.querySelector(".map-label");
      label.hidden = !show;
      label.textContent = mode === "code" ? String(site.station_id || this.message("Unnumbered")) : site.name.replace(/ · planned location$/, "");
      const offset = marker.offsetWidth + 8;
      label.style.left = x > this.width - 275 ? "auto" : `${offset}px`;
      label.style.right = x > this.width - 275 ? `${offset}px` : "auto";
      marker.style.left = `${x}px`; marker.style.top = `${y}px`;
      marker.hidden = x < -20 || x > this.width + 20 || y < -20 || y > this.height + 20;
    }
  }
}
