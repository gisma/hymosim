"use strict";

const byId = id => document.getElementById(id);
const {t, set} = appI18n;
const endpoint = "/api/public/weather/icon-d2";
const runStates = {
  complete: "Complete",
  incomplete: "Still receiving data",
  missing: "Waiting for data",
  error: "Verification or download failed",
};

function showTime(element, value) {
  element.dateTime = value;
  set(element, () => appI18n.date(value));
}

async function loadWeather() {
  const response = await fetch(endpoint);
  if (!response.ok) throw new Error("forecast status unavailable");
  const report = await response.json();
  const status = report.state === "ready" ? "A current forecast is ready."
    : report.state === "stale" ? "The latest complete run is stale."
      : "Waiting for the first complete run.";
  set(byId("weather-status"), t(status));
  if (report.forecast_reference_time_utc) {
    showTime(byId("weather-run"), report.forecast_reference_time_utc);
    showTime(byId("weather-until"), report.valid_until_utc);
    byId("weather-times").hidden = false;
  }
  if (report.bundle) {
    byId("weather-download-link").href = report.bundle;
    byId("weather-download").hidden = false;
  }
  if (report.previous_bundle) {
    byId("weather-previous-link").href = report.previous_bundle;
    showTime(byId("weather-previous-time"), report.previous_complete_run_utc);
    byId("weather-previous").hidden = false;
  }
  const total = 60 * report.horizon_hours / report.step_minutes + 1;
  const rows = byId("weather-runs");
  for (const run of report.recent_runs) {
    const row = rows.tBodies[0].insertRow();
    const time = document.createElement("time");
    showTime(time, run.forecast_reference_time_utc);
    row.insertCell().append(time);
    set(row.insertCell(), t(runStates[run.state] || "Waiting for data"));
    row.insertCell().textContent = `${run.verified_leads} / ${total}`;
  }
  if (report.recent_runs.length) rows.hidden = false;
  if (report.series) await loadSeries(report.series);
}

async function loadSeries(url) {
  const panel = byId("weather-series");
  panel.hidden = false;
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error("forecast series unavailable");
    showSeries(await response.json());
  } catch {
    const banner = byId("weather-series-status");
    set(banner, t("Catchment precipitation is temporarily unavailable."));
    banner.hidden = false;
  }
}

function showSeries(data) {
  const intervalHours = data.intervals.map((_, i) => i / 4);
  const cumulativeHours = [0, ...intervalHours.map(x => x + .25)];
  const cumulative = data.catchments.map(area => {
    let running = 0;
    return [0, ...area.depth_mm.map(value => running += value)];
  });
  const control = byId("weather-interval");
  const legend = byId("weather-series-legend");
  data.catchments.forEach((area, i) => {
    const item = document.createElement("li");
    const swatch = document.createElement("span");
    swatch.className = "swatch";
    swatch.style.backgroundColor = PALETTE[i];
    const label = document.createElement("span");
    set(label, () => `${area.name} · ${fmt(cumulative[i].at(-1))} mm`);
    item.append(swatch, label);
    legend.append(item);
  });
  byId("weather-plots").hidden = false;
  const axis = {xmin: 0, xmax: 48, xlabel: hours => `+${hours} h`};
  chart(byId("weather-depth-plot"), data.catchments.map((area, i) => ({
    x: intervalHours, y: area.depth_mm, color: PALETTE[i], bars: .25, barIndex: i,
  })), {...axis, barGroups: 2, ytitle: () => t("Precipitation per 15 minutes (mm)")});
  chart(byId("weather-sum-plot"), data.catchments.map((area, i) => ({
    x: cumulativeHours, y: cumulative[i], color: PALETTE[i], dash: i ? [5, 3] : [],
  })), {...axis, ytitle: () => t("Cumulative precipitation (mm)")});
  control.max = data.intervals.length - 1;
  control.value = data.catchments[0].depth_mm.indexOf(Math.max(...data.catchments[0].depth_mm));
  const readout = byId("weather-interval-readout");
  const selectedInterval = () => {
    const i = Number(control.value);
    const [begin, end] = data.intervals[i];
    return `${appI18n.date(begin)} – ${appI18n.date(end)} · ` + data.catchments.map(
      area => `${area.name} ${fmt(area.depth_mm[i], 3)} mm`).join(" · ");
  };
  set(readout, selectedInterval);
  control.addEventListener("input", () => set(readout, selectedInterval));
}

appI18n.ready.then(loadWeather).catch(() => {
  set(byId("weather-status"), t("The DWD forecast status is temporarily unavailable."));
});
