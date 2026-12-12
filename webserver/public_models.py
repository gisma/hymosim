"""Read-only, allowlisted public projections of prepared public-weather runs."""

import csv
from datetime import datetime
import gzip
import io
import json
import math
from pathlib import Path
import re
import sqlite3
import struct

from spec import cases
from spec.pilot_recipe import PRODUCT
from webserver import monitoring
from webserver.layers import DISPLAY, INFILTRATION, infiltration_frame, infiltration_layers, read_point

RUN = re.compile(r"[a-f0-9]{32}")
LAYERS = {"water_depth": "m", "flow_east": "m3/s", "flow_south": "m3/s", "run_rain": "mm"}
LAYERS.update({key: "mm" for key in DISPLAY})
WEATHER = {
    "radar": "DWD RADOLAN YW",
    "stations": "DWD station precipitation",
    "icon_archive": "DWD ICON-D2 archive",
    "icon_openmeteo": "DWD ICON-D2 via Open-Meteo",
    "icon_forecast": "DWD ICON-D2 forecast",
}
PROVIDERS = {
    "radar": "DWD RADOLAN YW (quasi gauge-adjusted 5-min, 1 km)",
    "stations": "DWD Climate Data Center, 5-minute precipitation (RS_05)",
    "icon_archive": "Own ICON-D2 archive (icon-d2-archive), DWD open data, TOT_PREC",
    "icon_openmeteo": "Open-Meteo Historical Forecast API, model dwd_icon_d2 (DWD ICON-D2), CC BY 4.0",
    "icon_forecast": "DWD ICON-D2 operational forecast, TOT_PREC",
}
NUMBERS = ("duration_minutes", "expected_rain_m3", "reported_rain_m3", "outflow_m3",
           "stored_m3", "residual_m3", "tolerance_m3", "reported_numerical_volume_error_m3")
SETTING_NUMBERS = ("intensity", "rain_minutes", "dry_minutes", "event_start", "event_steps",
                   "infiltration", "dtmax")


def read(data, path):
    root = Path(data).resolve()
    path = Path(path)
    if not path.resolve().is_relative_to(root):
        raise ValueError("Result is outside the workspace.")
    return json.loads(path.read_text(encoding="utf-8"))


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return None
    return value


def forcing(data, case, settings):
    """Source IDs here name the existing DWD adapters, never project hardware."""
    source = settings.get("source")
    if source == "synthetic":
        return {"source": source, "provider": "Numerical control", "kind": "simulation"}
    if source in ("radar", "stations"):
        return {"source": source, "provider": WEATHER[source], "kind": "simulation"}
    if source != "event" or not isinstance(settings.get("event_product"), str) or not PRODUCT.fullmatch(settings["event_product"]):
        raise ValueError("The forcing is not an admitted public source.")
    product = read(data, cases.paths(data, case).events / settings["event_product"] / "product.json")
    source = product.get("source")
    provider = (product.get("provenance") or {}).get("provider", "")
    if source not in WEATHER or provider != PROVIDERS[source]:
        raise ValueError("Public-weather provenance is missing.")
    # A provider label alone never grants publication of private/mixed inputs.
    if product.get("private_inputs") or product.get("station_inputs") or product.get("data_visibility", "public") != "public":
        raise ValueError("Station-derived inputs require a separate release.")
    result = {"source": source, "provider": WEATHER[source], "kind": "simulation"}
    if source == "icon_forecast":
        reference = timestamp(product.get("forecast_reference_time_utc"))
        if not reference:
            raise ValueError("Forecast reference time is missing.")
        result.update(kind="forecast", forecast_reference_time_utc=reference)
    return result


def record(data, identifier):
    if not RUN.fullmatch(identifier):
        raise ValueError("Unknown public result.")
    folder = Path(data) / "jobs" / identifier
    job = read(data, folder / "status.json")
    if job.get("id") != identifier or job.get("status") not in ("completed", "review"):
        raise ValueError("No finished public result.")
    case = cases.check_case(job.get("case", cases.DEFAULT_CASE))
    summary = read(data, folder / "result/summary.json")
    settings = job.get("settings") or summary.get("settings") or {}
    if not isinstance(settings, dict) or settings.get("model", "itzi") != "itzi":
        raise ValueError("Unknown result model.")
    for metadata in (job, summary, settings):
        if metadata.get("private_inputs") or metadata.get("station_inputs") or metadata.get("data_visibility", "public") != "public":
            raise ValueError("Private/mixed inputs require a separate release.")
    if summary.get("settings") and ({"infiltration_method":"constant", **summary["settings"]}
                                    != {"infiltration_method":"constant", **settings}):
        raise ValueError("Result and recorded input settings differ.")
    source = forcing(data, case, settings)
    safe_settings = {key: number(settings[key]) for key in SETTING_NUMBERS if key in settings}
    safe_settings.update(model=settings.get("model", "itzi"), source=settings.get("source"))
    if settings.get("source") == "event" and isinstance(settings.get("event_product"), str) and PRODUCT.fullmatch(settings["event_product"]):
        safe_settings["event_product"] = settings["event_product"]
    if settings.get("rain_pattern") in ("field", "catchment_mean"):
        safe_settings["rain_pattern"] = settings["rain_pattern"]
    safe_settings["infiltration_method"] = settings.get("infiltration_method", "constant")
    result = {"id": identifier, "case": case, "status": job["status"], "settings": safe_settings,
              "input": source, "quantity_type": source["kind"],
              "summary": {key: number(summary.get(key)) for key in NUMBERS},
              "checks_passed": summary.get("passed") is True,
              "start_utc": timestamp(summary.get("start_utc")), "end_utc": timestamp(summary.get("end_utc")),
              "updated_utc": timestamp(job.get("updated_at"))}
    result["experimental"] = summary.get("experimental") is True
    version = summary.get("itzi_version")
    result["software"] = {"itzi": version} if isinstance(version, str) and re.fullmatch(r"\d{1,3}\.\d{1,3}(?:\.\d{1,3})?(?:[-+][A-Za-z0-9._-]{1,20})?", version) else {}
    result["outlet_passed_water"] = (summary.get("checks") or {}).get("outlet_passed_water") is True
    try:
        domain = read(data, cases.paths(data, case).domain / "domain.json")
        name = domain.get("watercourse")
        if isinstance(name,str) and len(name) <= 160:
            result["catchment_name"] = name
    except (OSError,ValueError):
        pass
    result["rainfall_partition"] = {key:number(value) for key,value in
                                    (summary.get("rainfall_partition") or {}).items()
                                    if key in ("gross_rain_m3","effective_rain_m3","infiltrated_m3")}
    return result


def listing(data):
    records = []
    for path in (Path(data) / "jobs").glob("*/status.json"):
        try:
            records.append(record(data, path.parent.name))
        except (ValueError, KeyError, OSError, TypeError):
            continue
    status_file = Path(data) / "operations/forecast-status.json"
    try:
        status = read(data,status_file)
        operation = {"state": status.get("state"),
                     "updated_utc": timestamp(status.get("updated_utc")),
                     "forecast_reference_time_utc": timestamp(status.get("forecast_reference_time_utc"))}
        metrics = status.get("trigger_metrics")
        operation["below_rain_threshold"] = bool(
            operation["state"] == "ready" and isinstance(metrics, dict) and metrics
            and all(isinstance(value, dict) and value.get("triggered") is False
                    for value in metrics.values()))
    except (OSError,ValueError):
        operation = {"state":"unconfigured"}
    # Model summaries are derived only from already admitted public results.
    # Never expose private/unfinished job identifiers through scheduler metadata.
    latest = {}
    for result in sorted(records, key=lambda row: (row["input"].get("forecast_reference_time_utc") or "",
                                                  row["updated_utc"] or ""), reverse=True):
        if result["quantity_type"] != "forecast" or result["case"] in latest:
            continue
        latest[result["case"]] = {key: result[key] for key in
                                  ("case", "status", "start_utc", "end_utc", "updated_utc")}
        latest[result["case"]]["forecast_reference_time_utc"] = result["input"]["forecast_reference_time_utc"]
    operation["latest_public_model_runs"] = list(latest.values())
    return {"schema_version": 1, "runs": sorted(records, key=lambda row: row["updated_utc"] or "", reverse=True),
            "operational": operation}


def catchment_geometry(data, case):
    """Project only a public result's prepared catchment, never station attributes."""
    path = cases.paths(data, case).domain / "domain.gpkg"
    if not path.resolve().is_relative_to(Path(data).resolve()):
        raise ValueError("Catchment is outside the workspace.")
    if not path.is_file():
        return None
    try:
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            if db.execute("SELECT srs_id FROM gpkg_geometry_columns WHERE table_name='catchment' AND column_name='geom'").fetchone() != (25832,):
                return None
            rows = db.execute("SELECT geom FROM catchment WHERE length(geom)<=16000000 LIMIT 2").fetchall()
        if len(rows) != 1:
            return None
        geometry = monitoring.gpkg_geometry(rows[0][0])
        if not geometry or geometry.get("type") not in ("Polygon", "MultiPolygon"):
            return None
        polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        if not polygons or any(not polygon for polygon in polygons):
            return None
        for polygon in polygons:
            for ring in polygon:
                if len(ring) < 4 or ring[0] != ring[-1] or any(len(point) != 2 or any(number(v) is None for v in point) for point in ring):
                    return None
        return geometry
    except (sqlite3.Error, ValueError, KeyError, TypeError, IndexError, struct.error):
        return None


def detail(data, identifier, *, include_geometry=True):
    result = record(data, identifier)
    grid = read(data, cases.paths(data, result["case"]).viewer / "grid.json")
    if not all(number(grid.get(key)) is not None for key in ("width", "height", "west", "north", "step")):
        raise ValueError("Invalid prepared result grid.")
    if type(grid["width"]) is not int or type(grid["height"]) is not int or grid["width"] <= 0 or grid["height"] <= 0 or not 0 < grid["width"] * grid["height"] <= 16_000_000 or grid["step"] <= 0:
        raise ValueError("Invalid prepared result grid dimensions.")
    result["grid"] = {key: grid[key] for key in ("width", "height", "west", "north", "step")}
    result["grid"]["epsg"] = 25832
    if grid.get("epsg", 25832) != 25832:
        raise ValueError("Unsupported prepared spatial reference.")
    layers = {}
    root = Path(data) / "jobs" / identifier / "result"
    for key, unit in LAYERS.items():
        try:
            meta = read(data, root / key / "layer.json")
            times = meta.get("times")
            if not isinstance(times, list) or not times or len(times) > 10000 or any(timestamp(t) is None for t in times):
                raise ValueError("Invalid layer time axis.")
            layers[key] = {"times": times, "unit": unit}
            if key in DISPLAY:
                bounds = meta.get("bounds")
                if bounds is not None:
                    if (not isinstance(bounds, list) or len(bounds) != len(times)
                            or any(not isinstance(pair, list) or len(pair) != 2 or any(timestamp(t) is None for t in pair) for pair in bounds)):
                        raise ValueError("Invalid display interval bounds.")
                    layers[key]["bounds"] = bounds
                for name in ("start_utc", "end_utc"):
                    value = timestamp(meta.get(name))
                    if value:
                        layers[key][name] = value
                extent = meta.get("range")
                if isinstance(extent, list) and len(extent) == 2 and all(number(v) is not None for v in extent):
                    layers[key]["range"] = extent
        except FileNotFoundError:
            continue
    _, result["infiltration"] = infiltration_layers(Path(data), identifier, result["case"], result["settings"], result["grid"])
    if include_geometry:
        result["catchment_geometry"] = catchment_geometry(data, result["case"])
    result.update(layers=layers, has_maximum=(root / "maximum_depth.f32.gz").is_file())
    return result


def frame(data, identifier, key, index):
    result = detail(data, identifier, include_geometry=False)
    if key in INFILTRATION:
        workspace = Path(data)
        root, info = infiltration_layers(workspace, identifier, result["case"], result["settings"], result["grid"])
        if index != 0 or not info or key not in info["layers"]:
            raise ValueError("Unknown infiltration parameter frame.")
        return infiltration_frame(workspace, root, key, result["grid"])
    if key == "maximum":
        if not result["has_maximum"] or index != 0:
            raise ValueError("No prepared maximum layer.")
        path = Path(data) / "jobs" / identifier / "result/maximum_depth.f32.gz"
    else:
        if key not in result["layers"] or not 0 <= index < len(result["layers"][key]["times"]):
            raise ValueError("Unknown result frame.")
        path = Path(data) / "jobs" / identifier / "result" / key / f"{index:03d}.f32.gz"
    if not path.resolve().is_relative_to(Path(data).resolve()):
        raise ValueError("Result frame is outside the workspace.")
    size = result["grid"]["width"] * result["grid"]["height"] * 4
    with gzip.open(path, "rb") as stream:
        payload = stream.read(size + 1)
    if len(payload) != size:
        raise ValueError("Result frame does not match its grid.")
    # Do not publish gzip filename/comment headers from an internal artifact.
    return gzip.compress(payload, mtime=0)


def outlet(data, identifier):
    result = record(data, identifier)
    series = monitoring.outlet_series(Path(data), identifier)
    seconds, flows = series["seconds"], series["discharge_m3s"]
    if len(seconds) != len(flows) or any(number(v) is None for v in seconds + flows):
        raise ValueError("Invalid prepared outlet series.")
    return {"seconds": seconds, "discharge_m3s": flows, "start_utc": timestamp(series.get("start_utc")),
            "quantity_type": result["quantity_type"], "unit": "m3/s"}


def point(data, identifier, row, column):
    result = detail(data, identifier, include_geometry=False)
    grid = result["grid"]
    if not 0 <= row < grid["height"] or not 0 <= column < grid["width"]:
        raise ValueError("Point is outside the result grid.")
    values = {}
    for key, meta in result["layers"].items():
        if key in DISPLAY:
            continue
        root = Path(data) / "jobs" / identifier / "result" / key
        if not root.resolve().is_relative_to(Path(data).resolve()):
            raise ValueError("Result is outside the workspace.")
        prepared = read_point(root, grid, row, column)
        values[key] = {"times": meta["times"], "values": prepared["values"], "unit": meta["unit"]}
    return {"row": row, "column": column, "layers": values}


def outlet_csv(data, identifier):
    series = outlet(data, identifier)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(("seconds_since_start", "simulated_discharge_m3s"))
    writer.writerows(zip(series["seconds"], series["discharge_m3s"]))
    return output.getvalue().encode()
