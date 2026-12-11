"use strict";
const settingsForm = document.getElementById("forecast-settings"), settingsMessage = document.getElementById("settings-message");
let settingsRevision;
const selectedCatchments = () => [...document.querySelectorAll('#settings-catchments input[data-case]:checked')].map(input => input.dataset.case);
function renderCatchments(value) {
  const rows = [...value.catchments];
  for (const identifier of value.cases) if (!rows.some(row => row.case === identifier)) rows.push({case: identifier, station: identifier.replace(/^station_/, ''), status: "unknown"});
  const body = document.querySelector('#settings-catchments tbody'); body.replaceChildren();
  for (const item of rows) {
    const row = document.createElement('tr'), cell = document.createElement('td'), box = document.createElement('input');
    box.type = 'checkbox';box.dataset.case = item.case;box.dataset.status = item.status;
    box.disabled = !['ready', 'available', 'unknown'].includes(item.status);
    box.checked = !box.disabled && value.cases.includes(item.case);
    appI18n.set(box, appI18n.t('Select catchment {case}', {case: item.station}), 'aria-label');cell.append(box);
    const name = document.createElement('td');name.textContent = item.station + (item.watercourse ? ' · ' + item.watercourse : '');
    const state = document.createElement('td');appI18n.set(state, () => appI18n.known(item.status));
    if (item.review_text?.length) state.title = item.review_text.join(' ');
    row.append(cell, name, state);body.append(row);
  }
  settingsForm.elements.prepare_missing.checked = value.prepare_missing;
}
const settingsNumbers = ["daily_hour", "heavy_check_hours", "threshold_1h_mm", "threshold_6h_mm", "retention_days", "itzi_threads"];
function settingsNotice(text) { appI18n.set(settingsMessage, text); settingsMessage.hidden = false; }
function showSettings(value) {
  settingsForm.querySelector("button").disabled = !value.configured;
  if (!value.configured) {settingsNotice(appI18n.t("The forecast consumer is not configured. Configure the existing weather adapter first.")); return;}
  settingsRevision = value.revision;
  renderCatchments(value);
  settingsForm.elements.enabled.checked = value.enabled;
  for (const key of settingsNumbers) settingsForm.elements[key].value = ["retention_days", "itzi_threads"].includes(key) ? value[key] : value.run_policy[key];
  settingsForm.elements.itzi_threads.max = value.available_threads;
  appI18n.set(document.getElementById("settings-cpu-limit"), appI18n.t("Available logical CPUs for this process: {count}. Threads are not memory channels.", {count: value.available_threads}));
  const status = document.getElementById("settings-status"); status.replaceChildren();
  const row = (label, text) => {
    const term = document.createElement("dt"), definition = document.createElement("dd");
    appI18n.set(term, appI18n.t(label));appI18n.set(definition, text);status.append(term, definition);
  };
  row("Automatic forecasts", appI18n.t(value.enabled ? "Enabled" : "Disabled"));
  row("Operating rule", appI18n.t(value.policy_active ? "Daily and rainfall-triggered · provisional" : "Legacy polling · save to adopt the provisional rule"));
  row("Status", () => appI18n.known(value.status.state || "—"));
  row("Last automatic check", () => value.status.last_poll_utc ? appI18n.date(value.status.last_poll_utc, "instant") + " UTC" : "—");
  row("Last rotation", () => value.retention.checked_utc ? appI18n.date(value.retention.checked_utc, "instant") + " UTC" : "—");
}
async function loadSettings() {
  const response = await workspaceFetch("/api/operations/forecast");
  const value = await response.json();
  if (!response.ok) throw Error(value.error);
  showSettings(value);
}
settingsForm.addEventListener("submit", async event => {
  event.preventDefault();
  const button = settingsForm.querySelector("button"); button.disabled = true;
  try {
    const body = {revision: settingsRevision, enabled: settingsForm.elements.enabled.checked};
    body.cases = selectedCatchments();body.prepare_missing = settingsForm.elements.prepare_missing.checked;
    for (const key of settingsNumbers) body[key] = Number(settingsForm.elements[key].value);
    const response = await workspaceFetch("/api/operations/forecast", {method: "POST", body: JSON.stringify(body)});
    const value = await response.json();
    if (!response.ok) throw Error(value.error);
    showSettings(value);settingsNotice(appI18n.t("Forecast settings saved. Existing jobs continue; the next scheduler check uses these settings."));
  } catch (error) {settingsNotice(appI18n.error(error.message));}
  finally {button.disabled = false;}
});
document.getElementById("settings-refresh").addEventListener("click", () => loadSettings().catch(error => settingsNotice(appI18n.error(error.message))));
document.getElementById('settings-all-ready').addEventListener('click', () => {
  document.querySelectorAll('#settings-catchments input[data-case]').forEach(box => {box.checked = !box.disabled && box.dataset.status === 'ready';});
});
document.getElementById('settings-all-eligible').addEventListener('click', () => {
  document.querySelectorAll('#settings-catchments input[data-case]').forEach(box => {box.checked = !box.disabled;});
  settingsForm.elements.prepare_missing.checked = true;
});
document.getElementById('settings-batch-action').addEventListener('change', event => {document.getElementById('settings-batch').disabled = !event.target.value;});
document.getElementById('settings-batch').addEventListener('click', async event => {
  event.target.disabled = true;
  try {
    const response = await workspaceFetch('/api/tasks', {method: 'POST', body: JSON.stringify({task: 'catchment_batch', params: {
      cases: selectedCatchments(), action: document.getElementById('settings-batch-action').value}})});
    const value = await response.json();if (!response.ok) throw Error(value.error);
    settingsNotice(appI18n.t('Catchment batch queued. Follow preparation under Data status and model jobs under Runs.'));
  } catch (error) {settingsNotice(appI18n.error(error.message));}
  finally {event.target.disabled = false;}
});
Promise.all([appI18n.ready, workspaceSession]).then(loadSettings).catch(error => settingsNotice(appI18n.error(error.message)));
