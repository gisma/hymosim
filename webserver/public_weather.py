"""Public read-only access to the released DWD precipitation product."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from analysis.data_acquisition.precipitation import shared_weather

ROUTE = "/api/public/weather/icon-d2"
ATTRIBUTION = "Datenbasis: Deutscher Wetterdienst, ICON-D2 Open Data"
TERMS = "https://www.dwd.de/copyright"


def serve(handler, route):
    if not shared_weather.configured():
        handler.json({"error": "Public ICON-D2 forecasts are unavailable."}, 404)
        return
    try:
        report = shared_weather.forecast_status()
        if not report.get("public"):
            handler.json({"error": "Public ICON-D2 forecasts are unavailable."}, 404)
            return
        if route == ROUTE:
            latest = report["latest_complete_run_utc"]
            token = datetime.fromisoformat(latest).strftime("%Y%m%dT%H%MZ") if latest else None
            previous = report.get("previous_complete_run_utc")
            previous_token = datetime.fromisoformat(previous).strftime("%Y%m%dT%H%MZ") if previous else None
            visible = [(stamp, entry) for stamp, entry in sorted(report["runs"].items(), reverse=True)
                       if entry["state"] != "retired"]
            runs = [{"forecast_reference_time_utc": stamp, "state": entry["state"],
                     "verified_leads": entry.get("verified_leads", 0), "overdue": entry.get("overdue", False)}
                    for stamp, entry in visible[:8]]
            valid_until = (datetime.fromisoformat(latest) + timedelta(hours=48)).isoformat() if latest else None
            handler.json({"product": shared_weather.FORECAST_PRODUCT, "provider": "DWD", "model": "ICON-D2",
                          "field": "TOT_PREC", "step_minutes": 15, "horizon_hours": 48,
                          "state": report["state"], "forecast_reference_time_utc": latest,
                          "valid_until_utc": valid_until, "recent_runs": runs, "attribution": ATTRIBUTION,
                          "licence_url": TERMS,
                          "latest": ROUTE + "/latest.zip" if report["state"] == "ready" else None,
                          "bundle": f"{ROUTE}/{token}.zip" if token else None,
                          "series": f"{ROUTE}/{token}/series" if token else None,
                          "previous_complete_run_utc": previous,
                          "previous_bundle": f"{ROUTE}/{previous_token}.zip" if previous_token else None})
            return
        match = re.fullmatch(ROUTE + r"/(latest|\d{8}T\d{4}Z)(\.zip|/series)", route)
        if not match:
            handler.json({"error": "Forecast not found."}, 404)
            return
        selector = match[1]
        if selector == "latest":
            if report["state"] != "ready":
                handler.json({"error": "A current complete forecast is unavailable."}, 503)
                return
            run = report["latest_complete_run_utc"]
        else:
            run = datetime.strptime(selector, "%Y%m%dT%H%MZ").replace(tzinfo=timezone.utc).isoformat()
            if report["runs"].get(run, {}).get("state") != "complete":
                handler.json({"error": "Complete forecast not found."}, 404)
                return
        if match[2] == "/series":
            request = [sys.executable, "-B", "-m", "analysis.data_acquisition.precipitation.forecast_hyetograph",
                       "--data", str(handler.server.data), "--run", run]
            result = subprocess.run(request, capture_output=True, text=True, timeout=20)
            if result.returncode:
                raise ValueError(result.stderr.strip() or "Catchment series could not be calculated.")
            handler.json(json.loads(result.stdout))
            return
        with TemporaryDirectory(prefix="public-icon-d2-") as directory:
            output = Path(directory) / "bundle"
            manifest = shared_weather.export(shared_weather.FORECAST_PRODUCT, output, run=run)
            if manifest.get("provider") != "DWD" or manifest.get("field") != "TOT_PREC":
                raise ValueError("Unexpected public forecast source")
            manifest.update(attribution=ATTRIBUTION, licence="GeoNutzV", licence_url=TERMS,
                            processing="Spatial subset; interval depths derived from ICON-D2 TOT_PREC.")
            buffer = BytesIO()
            with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
                for name in ("data.nc", "grid.nc"):
                    archive.write(output / name, name)
            token = datetime.fromisoformat(run).strftime("%Y%m%dT%H%MZ")
            handler.send_body(buffer.getvalue(), "application/zip", extra_headers={
                "Content-Disposition": f'attachment; filename="dwd-icon-d2-{token}.zip"'})
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        handler.log_error("Public ICON-D2 request failed: %s", error)
        handler.json({"error": "The requested verified forecast is unavailable."}, 503)
