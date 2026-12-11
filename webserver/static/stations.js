/* Local station administration. All record values are rendered as text. */
"use strict";

const {t} = window.stationI18n;
const uiText = (node, value) => stationI18n.set(node, value);
const $ = selector => document.querySelector(selector);
const state = {data: null, table: "devices", selected: null, unlocated: false};
const ids = {devices: "device_id", sites: "site_id", stations: "station_id", deployments: "deployment_id", streams: "stream_id", assignments: "assignment_id"};
const singular = {devices: "device", sites: "site", stations: "station", deployments: "deployment", streams: "source stream", assignments: "measurement assignment"};
const descriptions = {
  devices: t("Sensors, loggers, radio nodes and gateways, regardless of manufacturer."),
  sites: t("Actual measurement, storage and infrastructure locations. Coordinates can remain unknown."),
  deployments: t("Who installed which device, where, and when. Earlier installations remain in the history."),
  stations: t("Optional organisational groups. A site or device does not need a parent station."),
  streams: t("A collector's source identifier linked to its hardware record. Receiving gateways are independent."),
  assignments: t("Reviewed source, installation, reference geometry and validity used by the analysis. Imported planning rows remain unverified.")
};
const title = value => t(String(value).replaceAll("_", " ").replace(/^./, c => c.toUpperCase()));
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) uiText(node, text);
  if (className) node.className = className;
  return node;
};
const button = (label, action, className = "button secondary") => {
  const node = element("button", label, className);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
};
const find = (table, id) => state.data[table].find(row => row[ids[table]] === id);
const recordName = (table, id) => find(table, id)?.name || id || t("Not assigned");
const when = (value, precision) => stationI18n.date(value, precision);
const current = row => Date.parse(row.start_utc) <= Date.parse(state.data.as_of_utc) &&
  (!row.end_utc || Date.parse(row.end_utc) > Date.parse(state.data.as_of_utc));
const deviceLocation = id => {
  const deployment = state.data.deployments.find(row => row.device_id === id && current(row));
  return deployment ? recordName("sites", deployment.site_id) : t("No recorded current deployment");
};
const deviceIssues = row => [row.record_status !== "confirmed" && t("Physical identity needs confirmation"),
  !row.serial_number && t("Serial number not recorded"), !row.custodian && t("Custodian not recorded"),
  row.condition === "unknown" && t("Current condition unknown"),
  !state.data.deployments.some(item => item.device_id === row.device_id && current(item)) && t("Current location not recorded")].filter(Boolean);
const siteIssues = row => [row.record_status === "planned" && t("Planning location; actual site not confirmed"),
  row.record_status === "unverified" && t("Site needs verification"), row.longitude === null && t("Coordinates not recorded"),
  !row.source && t("Source reference not recorded")].filter(Boolean);
const inventoryMap = new InventoryMap(siteId => { switchTable("sites"); state.selected = siteId; render(); });

async function request(path, body) {
  const options = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  const response = await workspaceFetch(path, options);
  const value = await response.json();
  if (!response.ok) throw Error(value.error || t("The request could not be completed."));
  return value;
}

function notify(text, error = false) {
  const node = $("#message");
  uiText(node, text);
  node.className = "message" + (error ? " error" : "");
  node.hidden = false;
}

async function load() {
  await stationI18n.ready;
  state.user = await window.workspaceSession;
  state.data = await request("/api/stations");
  if (!state.mapInitialised && state.data.demo) $("#station-basemap").value = "none";
  state.mapInitialised = true;
  $("#preview-notice").hidden = !state.data.demo;
  uiText($(".local-label"), state.data.demo ? t("Temporary synthetic preview") : t("Persistent local inventory"));
  $("#setup").hidden = state.data.initialised;
  $("#add-record").disabled = !state.data.initialised || state.user.role === "viewer";
  $("#initialise").hidden = state.user.role === "viewer";
  $("#count-devices").textContent = state.data.devices.length;
  $("#count-sites").textContent = state.data.sites.length;
  $("#count-current").textContent = state.data.deployments.filter(current).length;
  $("#count-attention").textContent = state.data.devices.filter(row => ["needs_check", "faulty"].includes(row.condition)).length;
  uiText($("#review-summary"), t("{devices} device records and {sites} sites to complete or verify.", {devices: state.data.devices.filter(row => deviceIssues(row).length).length, sites: state.data.sites.filter(row => siteIssues(row).length).length}));
  if (!find(state.table, state.selected)) state.selected = state.data[state.table][0]?.[ids[state.table]] || null;
  render();
}

function switchTable(table) {
  state.table = table;
  state.unlocated = false;
  state.selected = state.data?.[table][0]?.[ids[table]] || null;
  $("#search").value = "";
  document.querySelectorAll("[data-table]").forEach(node => {
    const active = node.dataset.table === table;
    node.setAttribute("aria-selected", String(active));
    node.tabIndex = active ? 0 : -1;
  });
  $("#inventory-panel").setAttribute("aria-labelledby", `tab-${table}`);
  uiText($("#add-record"), table === "deployments" ? t("Record deployment") : t(`Add ${singular[table]}`));
  uiText($("#table-description"), descriptions[table]);
  uiText($("#table-caption"), title(table));
  render();
}

function render() {
  if (!state.data) return;
  const table = state.table;
  const search = $("#search").value.trim().toLowerCase();
  const rows = state.data[table].filter(row => Object.values(row).some(value => String(value ?? "").toLowerCase().includes(search)))
    .filter(row => !state.unlocated || !state.data.deployments.some(item => item.device_id === row.device_id && current(item)))
    .filter(row => !$("#review-only").checked || (table === "devices" ? deviceIssues(row).length : table === "sites" ? siteIssues(row).length : true));
  const heads = {devices: [t("Device"), t("Review"), t("Condition"), t("Current location")], sites: [t("Site"), t("Review"), t("Station"), t("Position")],
    deployments: [t("Device / deployment"), t("Site"), t("Start"), t("End")], stations: [t("Station"), t("Sites"), t("Description")],
    streams: [t("Source stream"), t("Device"), t("Collector"), t("Family")], assignments: [t("Assignment"), t("Site"), t("Family"), t("Review")]};
  const heading = element("tr");
  heads[table].forEach(label => { const th = element("th", label); th.scope = "col"; heading.append(th); });
  $("#records thead").replaceChildren(heading);
  const body = $("#records tbody");
  body.replaceChildren();
  for (const row of rows) {
    const id = row[ids[table]];
    const tr = element("tr");
    tr.classList.toggle("selected", id === state.selected);
    const first = element("td");
    const label = table === "deployments" ? recordName("devices", row.device_id) : row.name || row[ids[table]];
    first.append(button(label, () => { state.selected = id; render(); }, "record-link"));
    first.append(element("span", table === "devices" && row.model ? `${id} · ${row.model}` : id, "cell-subtitle"));
    tr.append(first);
    let cells;
    if (table === "devices") cells = [title(row.record_status), element("span", title(row.condition), `status-tag ${row.condition}`), deviceLocation(id)];
    else if (table === "sites") cells = [title(row.record_status), recordName("stations", row.station_id), row.longitude === null ? t("Not recorded") : `${row.latitude}, ${row.longitude}`];
    else if (table === "deployments") cells = [recordName("sites", row.site_id), when(row.started_at, row.start_precision), when(row.ended_at, row.end_precision)];
    else if (table === "streams") cells = [recordName("devices", row.device_id), row.collector, row.sensor_family];
    else if (table === "assignments") cells = [recordName("sites", row.site_id), row.sensor_family, row.issues.map(stationI18n.issue).join(", ") || t("Confirmed binding")];
    else cells = [String(state.data.sites.filter(site => site.station_id === id).length), row.description || "—"];
    for (const value of cells) { const td = element("td"); td.append((typeof value === "string" || value instanceof stationI18n.Message) ? document.createTextNode(String(value)) : value); tr.append(td); }
    body.append(tr);
  }
  $("#empty-state").hidden = rows.length > 0;
  uiText($("#empty-state h3"), search ? t("No matching records") : t(`No ${table} yet`));
  uiText($("#empty-state p"), search ? t("Try a different name, model or inventory ID.") :
    table === "devices" ? t("Add your first piece of equipment. You can record its installation later.") : t(`Use the button above to add your first ${singular[table]}.`));
  uiText($("#record-count"), t("{shown} of {total} {table}", {shown: rows.length, total: state.data[table].length, table: t(table)}));
  renderDetail();
  inventoryMap.setData(state.data, state.table, state.selected);
}

function renderDetail() {
  const panel = $("#record-detail");
  panel.replaceChildren(element("p", t(`${singular[state.table]} record`), "eyebrow"));
  const row = find(state.table, state.selected);
  if (!row) {
    panel.append(element("h2", t(`Select a ${singular[state.table]}`)), element("p", t("Open a record to see its details and deployment history."), "detail-hint"));
    return;
  }
  panel.append(element("h2", row.name || (state.table === "deployments" ? recordName("devices", row.device_id) : row[ids[state.table]])));
  const details = element("dl");
  const field = (label, value) => {
    const group = element("div");
    group.append(element("dt", label), element("dd", value === null || value === "" || value === undefined ? t("Not recorded") : value));
    details.append(group);
  };
  field(title(ids[state.table]), row[ids[state.table]]);
  const actions = element("div", undefined, "detail-actions");
  if (["devices", "sites"].includes(state.table)) {
    const issues = state.table === "devices" ? deviceIssues(row) : siteIssues(row);
    if (issues.length) {
      panel.append(element("h3", t("Information to complete"), "history-title"));
      const list = element("ul", undefined, "review-list");
      for (const issue of issues) list.append(element("li", issue));
      panel.append(list);
    }
    field(t("Record status"), title(row.record_status)); field(t("Source reference"), row.source);
  }
  if (state.table === "devices") {
    field(t("Kind"), title(row.kind)); field(t("Manufacturer / model"), [row.manufacturer, row.model].filter(Boolean).join(" · "));
    field(t("Serial number"), row.serial_number); field(t("Custodian"), row.custodian); field(t("Condition"), title(row.condition));
    field(t("Current location"), deviceLocation(row.device_id)); field(t("Field notes"), row.notes);
    if (state.user.role !== "viewer") actions.append(button(t("Record deployment"), () => openDeployment(row.device_id)), button(t("Edit device"), () => openDevice(row)));
    if (row.kind === "gateway") panel.append(element("p", t("This gateway has its own location. No sensor assignments are maintained."), "detail-hint"));
  } else if (state.table === "sites") {
    field(t("Kind"), title(row.kind)); field(t("Station"), recordName("stations", row.station_id));
    field(t("Position · WGS84 · latitude, longitude"), row.longitude === null ? null : `${row.latitude}°, ${row.longitude}°`);
    field(t("Positioning method"), row.position_method); field(t("Horizontal uncertainty"), row.accuracy_m === null ? null : `${row.accuracy_m} m`);
    field(t("Description"), row.description);
    field(t("Watercourse"), row.watercourse); field(t("Drainage group"), row.drainage_group);
    field(t("Planned sensor families"), row.sensor_families.join(", ")); field(t("Model reference site"), row.model_reference ? t("Yes") : t("No"));
    if (state.user.role !== "viewer") {
      actions.append(button(t("Edit site"), () => openSite(row)));
      if (row.record_status !== "planned") actions.append(button(t("Record deployment"), () => openDeployment(null, row.site_id)));
    }
    if (state.user.role === "admin") actions.append(button(t("Public settings"), () => openPublication(row)));
  } else if (state.table === "streams") {
    field(t("Hardware"), recordName("devices", row.device_id)); field(t("Collector"), row.collector);
    field(t("Source device identifier"), row.source_device_id); field(t("Sensor family"), row.sensor_family); field(t("Source"), row.source);
  } else if (state.table === "assignments") {
    field(t("Site"), recordName("sites", row.site_id)); field(t("Source stream"), row.stream_id); field(t("Deployment"), row.deployment_id);
    field(t("Sensor family"), row.sensor_family); field(t("Reference height · m"), row.reference_height_m); field(t("Sensor offset · m"), row.sensor_offset_m);
    field(t("Barometrically corrected"), title(row.baro_corrected)); field(t("Valid from · UTC"), row.valid_from_utc); field(t("Valid until · UTC (exclusive)"), row.valid_to_utc);
    field(t("Review"), row.issues.map(stationI18n.issue).join(", ") || t("Confirmed binding")); field(t("Source"), row.source); field(t("Notes"), row.note);
    if (state.user.role !== "viewer") actions.append(button(t("Edit assignment"), () => openAssignment(row)));
  } else if (state.table === "stations") field(t("Description"), row.description);
  else {
    field(t("Device"), recordName("devices", row.device_id)); field(t("Site"), recordName("sites", row.site_id));
    field(t("Start"), when(row.started_at, row.start_precision)); field(t("End"), when(row.ended_at, row.end_precision));
    field(t("Date timezone"), row.date_timezone); field(t("Recorded by"), row.recorded_by); field(t("Source"), row.source);
    field(t("End recorded by"), row.end_recorded_by); field(t("End source"), row.end_source); field(t("Installation notes"), row.notes);
    if (!row.ended_at && state.user.role !== "viewer") actions.append(button(t("Record removal"), () => openClosure(row)));
  }
  panel.append(details, actions);
  let history = [];
  if (state.table === "devices") history = state.data.deployments.filter(item => item.device_id === row.device_id);
  if (state.table === "sites") history = state.data.deployments.filter(item => item.site_id === row.site_id);
  if (["devices", "sites"].includes(state.table)) {
    panel.append(element("h3", t("Deployment history"), "history-title"));
    if (!history.length) panel.append(element("p", t("No deployments recorded."), "detail-hint"));
    for (const item of history.sort((a, b) => b.start_utc.localeCompare(a.start_utc))) {
      const entry = element("div", undefined, "history-entry");
      entry.append(element("strong", recordName(state.table === "devices" ? "sites" : "devices", state.table === "devices" ? item.site_id : item.device_id)));
      entry.append(element("p", `${when(item.started_at, item.start_precision)} → ${when(item.ended_at, item.end_precision)}`));
      entry.append(element("p", t("Recorded by {name}{source}", {name: item.recorded_by, source: item.source ? ` · ${item.source}` : ""})));
      if (item.notes) entry.append(element("p", item.notes));
      if (!item.ended_at && state.user.role !== "viewer") entry.append(button(t("Record removal"), () => openClosure(item)));
      panel.append(entry);
    }
  }
  if (state.table === "stations") {
    panel.append(element("h3", t("Sites"), "history-title"));
    const sites = state.data.sites.filter(site => site.station_id === row.station_id);
    if (!sites.length) panel.append(element("p", t("No sites assigned."), "detail-hint"));
    for (const site of sites) panel.append(element("p", site.name, "history-entry"));
  }
}

function inputField(name, label, options = {}) {
  const wrapper = element("label", undefined, options.full ? "full" : undefined);
  wrapper.append(element("span", label));
  if (options.required) wrapper.append(document.createTextNode(" *"));
  let input;
  if (options.options) {
    input = element("select");
    options.options.forEach(value => {
      const [id, label] = Array.isArray(value) ? value : [value, title(value)];
      const option = element("option", label); option.value = id; input.append(option);
    });
  } else {
    input = element(options.area ? "textarea" : "input");
    if (!options.area) input.type = options.type || "text";
    if (input.type === "number") input.step = "any";
  }
  input.name = name;
  input.id = `field-${name}`;
  input.required = Boolean(options.required);
  if (options.value !== undefined && options.value !== null) input.value = options.value;
  if (options.placeholder) stationI18n.set(input, options.placeholder, "placeholder");
  wrapper.append(input);
  if (options.help) wrapper.append(element("small", options.help));
  $("#form-fields").append(wrapper);
  return input;
}

function openForm(heading, description, route, build, transform = values => values, success = t("Record saved.")) {
  uiText($("#dialog-title"), heading);
  uiText($("#form-description"), description);
  $("#form-fields").replaceChildren();
  $("#form-error").hidden = true;
  uiText($("#save-record"), heading.startsWith("Add ") ? t(heading.replace("Add ", "Save ")) : t("Save record"));
  build();
  const form = $("#record-form");
  form.onsubmit = async event => {
    event.preventDefault();
    $("#save-record").disabled = true;
    $("#form-error").hidden = true;
    try {
      const saved = await request(route, transform(Object.fromEntries(new FormData(form))));
      if (saved[ids[state.table]]) state.selected = saved[ids[state.table]];
      $("#record-dialog").close();
      await load();
      notify(success);
    } catch (error) {
      if ($("#record-dialog").open) {
        uiText($("#form-error"), stationI18n.error(error.message));
        $("#form-error").hidden = false;
      } else notify(stationI18n.error(error.message), true);
    } finally { $("#save-record").disabled = false; }
  };
  $("#record-dialog").showModal();
  $("#form-fields input, #form-fields select, #form-fields textarea")?.focus();
}

function openDevice(row = null) {
  openForm(row ? t("Edit device") : t("Add device"), t("Record the physical instrument or hardware. A hub, radio ID and measurement connection are not required."),
    `/api/stations/${row ? "update-device" : "add-device"}`, () => {
      if (!row) inputField("device_id", t("Inventory ID"), {required: true, placeholder: t("Your equipment identifier")});
      inputField("name", t("Name"), {required: true, value: row?.name});
      if (!row) inputField("kind", t("Kind"), {required: true, options: state.data.device_kinds});
      for (const [field, label] of [["manufacturer", t("Manufacturer")], ["model", t("Model")], ["serial_number", t("Serial number")], ["custodian", t("Custodian")]]) inputField(field, label, {value: row?.[field]});
      inputField("condition", t("Condition"), {options: state.data.conditions, value: row?.condition || "unknown"});
      inputField("record_status", t("Record status"), {options: state.data.device_record_states, value: row?.record_status || "unverified", help: t("Confirm only after checking physical identity and Burgwald ownership.")});
      inputField("source", t("Source reference"), {value: row?.source, full: true, help: t("Evidence for the hardware record; required for confirmed records.")});
      inputField("notes", t("Field notes"), {area: true, full: true, value: row?.notes});
    }, values => row ? {...values, device_id: row.device_id} : values, row ? t("Device updated.") : t("Device added. You can now record its deployment."));
}

function openSite(row = null) {
  openForm(row ? t("Edit site") : t("Add site"), t("Keep planning locations distinct from confirmed sensor positions. Leave unknown coordinates empty. A model outlet is a separate location."), `/api/stations/${row ? "update-site" : "add-site"}`, () => {
    if (!row) inputField("site_id", t("Site ID"), {required: true});
    inputField("name", t("Name"), {required: true, value: row?.name});
    inputField("kind", t("Kind"), {options: state.data.site_kinds, value: row?.kind || "measurement"});
    inputField("station_id", t("Station"), {options: [["", t("No station assigned")], ...state.data.stations.map(item => [item.station_id, item.name])], value: row?.station_id});
    inputField("longitude", t("Longitude · WGS84 degrees"), {type: "number", value: row?.longitude});
    inputField("latitude", t("Latitude · WGS84 degrees"), {type: "number", value: row?.latitude});
    inputField("position_method", t("Positioning method"), {help: t("Required when coordinates are supplied."), value: row?.position_method});
    inputField("accuracy_m", t("Horizontal uncertainty · m"), {type: "number", value: row?.accuracy_m});
    inputField("record_status", t("Record status"), {options: state.data.site_record_states, value: row?.record_status || "unverified"});
    inputField("source", t("Source reference"), {full: true, value: row?.source, help: t("Required for a confirmed site.")});
    inputField("description", t("Description"), {area: true, full: true, value: row?.description});
    inputField("watercourse", t("Watercourse"), {value: row?.watercourse});
    inputField("drainage_group", t("Drainage group"), {value: row?.drainage_group});
    inputField("sensor_families", t("Planned sensor families · comma separated"), {value: row?.sensor_families.join(", ")});
    inputField("model_reference", t("Model reference site"), {options: [["false", t("No")], ["true", t("Yes · one site per station")]], value: String(row?.model_reference || false), help: t("Position changes require rebuilding model geometry.")});
  }, values => {
    values.station_id ||= null;
    values.sensor_families = values.sensor_families.split(",").map(v => v.trim()).filter(Boolean);
    values.model_reference = values.model_reference === "true";
    for (const key of ["longitude", "latitude", "accuracy_m"]) {
      values[key] = values[key] === "" ? null : Number(values[key]);
      if (values[key] !== null && !Number.isFinite(values[key])) throw Error(t("Enter finite coordinates and uncertainty."));
    }
    return row ? {...values, site_id: row.site_id} : values;
  }, row ? t("Site updated. Planning and verification status are preserved explicitly.") : t("Site added."));
}

function timeFields(name, label) {
  const precision = inputField("precision", t("Time precision"), {options: [["day", t("Calendar date · day known")], ["instant", t("Exact time · UTC")]], full: true});
  const value = inputField(name, label, {type: "date", required: true,
    help: t("A calendar date stays day-precise. Exact times are entered in UTC.")});
  const zone = inputField("date_timezone", t("Calendar-date timezone"), {value: "Europe/Berlin"});
  precision.addEventListener("change", () => {
    value.value = "";
    value.type = precision.value === "day" ? "date" : "datetime-local";
    if (precision.value === "instant") value.step = "1";
    zone.closest("label").hidden = precision.value === "instant";
  });
}

function timeBody(values, name) {
  if (values.precision === "instant") values[name] += values[name].length === 16 ? ":00Z" : "Z";
  delete values.precision;
  return values;
}

function openDeployment(device = null, site = null) {
  const eligible = state.data.sites.filter(row => row.record_status !== "planned");
  if (!state.data.devices.length || !eligible.length) {
    notify(t("Add a device and review an actual site before recording a deployment. Planning locations must first be reviewed in Edit site."), true); return;
  }
  openForm(t("Record deployment"), t("Record where this physical device is installed. Close its previous deployment first if it has moved. No receiving gateway is assigned."), "/api/stations/deploy", () => {
    inputField("deployment_id", t("Deployment ID"), {required: true});
    inputField("device_id", t("Device"), {required: true, options: state.data.devices.map(row => [row.device_id, `${row.name} · ${row.device_id}`]), value: device || undefined});
    inputField("site_id", t("Site"), {required: true, options: eligible.map(row => [row.site_id, row.name]), value: site || undefined});
    timeFields("started_at", t("Start"));
    inputField("recorded_by", t("Recorded by"), {required: true});
    inputField("source", t("Source reference"), {help: t("For example, the dated field record.")});
    inputField("notes", t("Installation notes"), {area: true, full: true});
  }, values => timeBody(values, "started_at"), t("Deployment recorded. Earlier installations are preserved."));
}

function openClosure(row) {
  openForm(t("Record removal"), t("End the deployment of {device} at {site}. Its original location and start remain in the history.", {device: recordName("devices", row.device_id), site: recordName("sites", row.site_id)}),
    "/api/stations/close-deployment", () => {
      timeFields("ended_at", t("End"));
      const zone = $("#field-date_timezone"); zone.value = row.date_timezone; zone.readOnly = true;
      inputField("recorded_by", t("Recorded by"), {required: true}); inputField("source", t("Removal source reference"));
    }, values => { timeBody(values, "ended_at"); delete values.date_timezone; return {...values, deployment_id: row.deployment_id}; }, t("Removal recorded. The deployment remains in the history."));
}

function openPublication(row) {
  const existing = (state.data.publication || []).find(item => item.site_id === row.site_id);
  openForm(t("Public station settings"), t("Only the public ID, public name and record status are released. Coordinates need a separate selection. Internal IDs, hardware details, notes and sources remain private."), "/api/stations/publication", () => {
    const id = inputField("public_id", t("Stable public ID"), {required: true, value: existing?.public_id || "station-" + crypto.randomUUID().slice(0, 12)});
    id.readOnly = Boolean(existing);
    inputField("label", t("Public name"), {required: true, value: existing?.label || t("Monitoring station"), full: true});
    const enabled = inputField("enabled", t("Publish this station"), {type: "checkbox"}); enabled.checked = Boolean(existing?.enabled);
    const coords = inputField("release_coordinates", t("Release coordinates"), {type: "checkbox"}); coords.checked = Boolean(existing?.release_coordinates);
  }, values => ({site_id: row.site_id, public_id: values.public_id, label: values.label,
    enabled: $("#field-enabled").checked, release_coordinates: $("#field-release_coordinates").checked}), t("Public station selection updated."));
}

function openStream() {
  if (!state.data.devices.length) return notify(t("Add hardware first."), true);
  openForm(t("Add source stream"), t("Link a collector identifier to its hardware record. Check identity before confirming measurement assignments."), "/api/stations/add-stream", () => {
    inputField("stream_id", t("Source stream ID"), {required: true});
    inputField("device_id", t("Hardware"), {options: state.data.devices.map(r => [r.device_id, r.name]), required: true});
    inputField("collector", t("Collector"), {required: true, value: "mikrotik"});
    inputField("source_device_id", t("Source device identifier"), {required: true});
    inputField("sensor_family", t("Sensor family"), {required: true});
    inputField("source", t("Evidence for identity"), {required: true, full: true});
  });
}

function openAssignment(row = null) {
  if (!state.data.sites.length) return notify(t("Add a site first."), true);
  openForm(row ? t("Edit assignment") : t("Add measurement assignment"), t("Only confirmed bindings with checked hardware, site and exact installation times enter the analysis. Geometry is in metres relative to the site's stage datum."), "/api/stations/save-assignment", () => {
    if (!row) inputField("assignment_id", t("Assignment ID"), {required: true});
    inputField("site_id", t("Site"), {options: state.data.sites.map(r => [r.site_id, r.name]), value: row?.site_id});
    inputField("stream_id", t("Data source"), {options: [["", t("Not assigned")], ...state.data.streams.map(r => [r.stream_id, `${r.source_device_id} · ${recordName("devices", r.device_id)}`])], value: row?.stream_id});
    inputField("deployment_id", t("Deployment"), {options: [["", t("Not recorded")], ...state.data.deployments.map(r => [r.deployment_id, `${r.deployment_id} · ${recordName("devices", r.device_id)} · ${recordName("sites", r.site_id)}`])], value: row?.deployment_id});
    inputField("sensor_family", t("Sensor family"), {required: true, value: row?.sensor_family});
    inputField("reference_height_m", t("Sensor face above stage datum · m"), {type: "number", value: row?.reference_height_m});
    inputField("sensor_offset_m", t("Probe above stage datum · m"), {type: "number", value: row?.sensor_offset_m});
    inputField("baro_corrected", t("Barometric correction"), {options: ["unknown", "yes", "no"], value: row?.baro_corrected});
    inputField("valid_from_utc", t("Valid from · ISO timestamp with UTC offset"), {value: row?.valid_from_utc, placeholder: "2025-09-01T00:00:00Z"});
    inputField("valid_to_utc", t("Valid until · exclusive · optional"), {value: row?.valid_to_utc});
    inputField("record_status", t("Review"), {options: ["unverified", "confirmed"], value: row?.record_status});
    inputField("source", t("Source reference"), {value: row?.source, full: true});
    inputField("note", t("Notes"), {value: row?.note, area: true, full: true});
  }, values => {
    for (const key of ["reference_height_m", "sensor_offset_m"]) values[key] = values[key] === "" ? null : Number(values[key]);
    return {...values, ...(row ? {assignment_id: row.assignment_id} : {})};
  });
}

document.querySelectorAll("[data-table]").forEach(node => node.addEventListener("click", () => switchTable(node.dataset.table)));
$(".inventory-tabs").addEventListener("keydown", event => {
  if (!["ArrowLeft", "ArrowRight", "Home", t("End")].includes(event.key)) return;
  const tabs = [...document.querySelectorAll("[data-table]")];
  const index = tabs.findIndex(node => node.dataset.table === state.table);
  const next = event.key === "Home" ? 0 : event.key === t("End") ? tabs.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
  switchTable(tabs[next].dataset.table); tabs[next].focus(); event.preventDefault();
});
$("#add-record").addEventListener("click", () => {
  if (state.table === "devices") openDevice();
  else if (state.table === "sites") openSite();
  else if (state.table === "deployments") openDeployment();
  else if (state.table === "streams") openStream();
  else if (state.table === "assignments") openAssignment();
  else openForm(t("Add station"), t("Group related sites under a station. Independent sites do not need a station."), "/api/stations/add-station", () => {
    inputField("station_id", t("Station ID"), {required: true}); inputField("name", t("Name"), {required: true});
    inputField("description", t("Description"), {area: true, full: true});
  }, undefined, t("Station added."));
});
$("#search").addEventListener("input", render);
$("#review-only").addEventListener("change", render);
$("#show-unlocated").addEventListener("click", () => { switchTable("devices"); state.unlocated = true; render(); $("#records").scrollIntoView({behavior: "smooth", block: "start"}); notify(t("Showing devices without a current recorded location. No placement is inferred from device numbering.")); });
$("#refresh").addEventListener("click", () => load().catch(error => notify(stationI18n.error(error.message), true)));
$("#initialise").addEventListener("click", async () => {
  $("#initialise").disabled = true;
  try { await request("/api/stations/init", {}); await load(); notify(t("Empty registry created. Start by adding your equipment.")); }
  catch (error) { notify(stationI18n.error(error.message), true); }
  finally { $("#initialise").disabled = false; }
});
for (const selector of ["#close-dialog", "#cancel-dialog"]) $(selector).addEventListener("click", () => $("#record-dialog").close());
document.addEventListener("station-language-change", () => { if (state.data) render(); });
load().then(() => {
  if (location.hash === "#assignments") switchTable("assignments");
  if (location.hash.startsWith("#site=")) { switchTable("sites"); state.selected = decodeURIComponent(location.hash.slice(6)); render(); }
}).catch(error => notify(t("Could not load the station registry: {detail}", {detail: stationI18n.error(error.message)}), true));
