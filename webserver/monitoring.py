"""Read monitoring network, pipeline products and run hydrographs for the workspace.

Standard library only. GeoPackage geometries are decoded from their WKB payload
(points, polygons and multipolygons, 2D, little or big endian).
"""

import csv
import json
import os
import sqlite3
import struct
from datetime import datetime, timezone
from pathlib import Path

from analysis.data_acquisition.precipitation.shared_weather import archive_root, configured
from station_management.registry import Registry
from station_management.storage import private_path
from station_management.projections import assignments, stage_inputs
from spec import cases
from spec.pilot_recipe import PRODUCT
from webserver.layers import job_case, model_result


# ------------------------------------------------------------------ geometry
def _wkb(buf, pos=0):
    order = "<" if buf[pos] == 1 else ">"
    (kind,) = struct.unpack_from(order + "I", buf, pos + 1)
    kind %= 1000
    pos += 5
    if kind == 1:
        x, y = struct.unpack_from(order + "dd", buf, pos)
        return {"type": "Point", "coordinates": [x, y]}, pos + 16
    if kind == 3:
        (rings,) = struct.unpack_from(order + "I", buf, pos)
        pos += 4
        out = []
        for _ in range(rings):
            (n,) = struct.unpack_from(order + "I", buf, pos)
            pos += 4
            pts = struct.unpack_from(order + "d" * (2 * n), buf, pos)
            pos += 16 * n
            out.append([[pts[i], pts[i + 1]] for i in range(0, 2 * n, 2)])
        return {"type": "Polygon", "coordinates": out}, pos
    if kind == 6:
        (parts,) = struct.unpack_from(order + "I", buf, pos)
        pos += 4
        polys = []
        for _ in range(parts):
            geom, pos = _wkb(buf, pos)
            polys.append(geom["coordinates"])
        return {"type": "MultiPolygon", "coordinates": polys}, pos
    raise ValueError(f"Unsupported WKB geometry type {kind}")


def gpkg_geometry(blob):
    if blob is None or blob[:2] != b"GP":
        return None
    flags = blob[3]
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(flags >> 1) & 7]
    return _wkb(blob, 8 + envelope)[0]


def _thin(ring, keep=400):
    step = max(1, len(ring) // keep)
    return ring[::step] + ([ring[-1]] if (len(ring) - 1) % step else [])


def _rows(path, table):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(f'select * from "{table}"')]
    finally:
        con.close()


def _csv(path):
    if not path.is_file():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ------------------------------------------------------------------ network
def network(data):
    gpkg = data / "derived/catchments/delineation.gpkg"
    sites, catchments, calculation_cells = [], [], []
    path = private_path(data, "stations.sqlite3")
    assignment = assignments(data) if path.is_file() else []
    current = stage_current(data) if path.is_file() else False
    stage = {}
    if current:
        for row in _csv(data / "derived/stage/report.csv"):
            if row["status"] == "derived":
                stage[row["site_id"]] = stage.get(row["site_id"], 0) + int(row["values"])
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if path.is_file():
        with Registry(path) as registry:
            deployments = registry.list("deployments")
            devices_by_id = {r["device_id"]: r for r in registry.list("devices")}
            stations = {r["station_id"]: r for r in registry.list("stations")}
            for site in registry.list("sites"):
                installed = [r for r in deployments if r["site_id"] == site["site_id"] and r["start_utc"] <= now
                             and (not r["end_utc"] or r["end_utc"] > now)]
                sensors = [{"DDS75-LB": "radar", "PS-LB": "pressure", "HOBO": "hobo"}.get(f, f) for f in site["sensor_families"]]
                sites.append({**site, "station_name": stations.get(site["station_id"], {}).get("name"), "sensors": sensors,
                              "assigned_devices": [r["device_id"] for r in installed],
                              "device_names": [devices_by_id[r["device_id"]]["name"] for r in installed],
                              "stage_values": stage.get(site["site_id"], 0),
                              "case_available": False, "review": site["record_status"], "outer_candidate": False})
    register = {r["station"]: r for r in cases.register(data)}
    if gpkg.is_file():
        for r in _rows(gpkg, "calculation_cells"):
            sid = str(r["station_id"]) if r["station_id"] is not None else None
            linked = [site for site in sites if site["model_reference"] and site["station_id"] == sid]
            # Unnumbered points require their explicit imported source-row key.
            if sid is None:
                linked = [site for site in linked if site["site_id"] == "planned-source-row-" + str(r.get("source_row"))]
            site = linked[0] if len(linked) == 1 else None
            stale = (not site or (site["longitude"], site["latitude"]) != (r["longitude"], r["latitude"]) or
                     site["watercourse"] != (r.get("watercourse") or "") or
                     site["drainage_group"] != (r.get("drainage_group") or "") or
                     (r.get("site_id") is not None and r["site_id"] != site["site_id"]))
            calculation_cells.append({"station_id": sid, "site_id": site["site_id"] if site else None,
                                      "x": r["x"], "y": r["y"], "stale": stale,
                                      "review": r["review"], "outer_candidate": bool(r["outer_candidate"])})
            if site:
                site["case_available"] = not stale and register.get(sid, {}).get("status") == "ready"
                site["model_stale"] = stale
        for r in _rows(gpkg, "candidate_catchments"):
            geom = gpkg_geometry(r["geom"])
            polys = geom["coordinates"] if geom and geom["type"] == "MultiPolygon" else [geom["coordinates"]] if geom else []
            entry = register.get(str(r["station_id"]), {})
            catchments.append({
                "site_id": str(r["station_id"]), "watercourse": entry.get("watercourse", r["watercourse"]),
                "model_stale": entry.get("model_stale", True),
                "area_km2": r["area_km2"], "review": r["review"],
                "touches_terrain_edge": bool(r["touches_terrain_edge"]),
                "case": entry.get("case"), "status": entry.get("status"),
                "review_text": entry.get("review_text", []), "released": entry.get("released"),
                "case_available": entry.get("status") == "ready",
                "rings": [_thin(p[0]) for p in polys if p],
            })
    return {"sites": sites, "catchments": catchments, "calculation_cells": calculation_cells,
            "assignment": assignment, "source": "station registry", "stage_current": current,
            "model_source": str(gpkg.relative_to(data)) if gpkg.is_file() else None}


def stage_current(data):
    try:
        recorded = json.loads((data / "derived/stage/registry-input.json").read_text())
        return recorded == stage_inputs(data)
    except (OSError, ValueError):
        return False


def devices(data):
    path = private_path(data, "stations.sqlite3")
    streams, inventory = {}, {}
    if path.is_file():
        with Registry(path) as registry:
            streams = {r["source_device_id"]: r for r in registry.list("streams") if r["collector"] == "mikrotik"}
            inventory = {r["device_id"]: r for r in registry.list("devices")}
    coverage = []
    for row in _csv(data / "observations/mikrotik/coverage.csv"):
        stream = streams.get(row["device_id"], {})
        device = inventory.get(stream.get("device_id"), {})
        coverage.append({**row, "stream_id": stream.get("stream_id"), "inventory_device_id": device.get("device_id"),
                         "name": device.get("name"), "record_status": device.get("record_status", "unregistered_source")})
    return {"coverage": coverage, "sources": _csv(data / "raw/mikrotik-burgwald/uplinks/sources.csv")}


def _series(rows, value_key, max_points):
    step = max(1, len(rows) // max_points)
    picked = rows[::step]
    return {"times": [r["time_utc"] for r in picked], "values": [float(r[value_key]) for r in picked],
            "qc": [r.get("qc", "ok") for r in picked], "total": len(rows), "stride": step}


def device_series(data, device, variable, max_points=3000):
    path = data / "observations/mikrotik" / f"{device}.csv"
    if not path.is_file() or "/" in device:
        raise FileNotFoundError(device)
    rows = [r for r in _csv(path) if r["variable"] == variable]
    unit = rows[0]["unit"] if rows else ""
    return {"device_id": device, "variable": variable, "unit": unit, **_series(rows, "value", max_points),
            "variables": sorted({r["variable"] for r in _csv(path)})}


def stage_series(data, site, max_points=3000):
    if not stage_current(data):
        raise ValueError("Stage outputs are outdated for the current registry or observations; derive them again.")
    path = data / "derived/stage" / f"{site}.csv"
    if not path.is_file() or "/" in site:
        raise FileNotFoundError(site)
    rows = _csv(path)
    return {"site_id": site, "unit": "m", **_series(rows, "stage_m", max_points),
            "methods": sorted({r["method"] for r in rows}), "devices": sorted({r["device_id"] for r in rows})}


class DisplayText(str):
    """Keep the English compatibility field and add a structured UI message."""

    def __new__(cls, key, **values):
        rendered = {k: "; ".join(map(str, v)) if isinstance(v, list) else v for k, v in values.items()}
        result = super().__new__(cls, key.format(**rendered))
        result.message = {"key": key, "values": {k: [getattr(x, "message", x) for x in v]
                          if isinstance(v, list) else getattr(v, "message", v) for k, v in values.items()}}
        return result


# ------------------------------------------------------------------ pipeline status
def _stamp(path):
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")


def _product(data, module, name, rel, count=None):
    path = data / rel
    item = {"module": module, "product": name, "path": rel, "exists": path.exists()}
    if path.exists():
        item["updated_utc"] = _stamp(path)
        if count:
            item["detail"] = count(path)
    return item


def open_meteo_status(folder):
    validated = []
    files = sorted(folder.glob("????-??.json.gz"))
    for path in files:
        month = path.name[:7]
        try:
            record = json.loads((folder / "coverage" / f"{month}.json").read_text(encoding="utf-8"))
            info = path.stat()
            if (record["schema_version"] == 1 and record["month"] == month and
                    isinstance(record["hours"], int) and isinstance(record["complete"], bool) and
                    isinstance(record["to"], str) and
                    record["bytes"] == info.st_size and record["modified"] == int(info.st_mtime)):
                validated.append(record)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    complete = [r for r in validated if r["complete"]]
    span = DisplayText("{start} to {end}", start=complete[0]["month"], end=complete[-1]["month"]) if complete else DisplayText("none")
    today = datetime.now(timezone.utc)
    expected = max(0, (today.year - 2022) * 12 + today.month - 11)
    details = [DisplayText("{complete}/{expected} complete months ({span})", complete=len(complete), expected=expected, span=span),
               DisplayText("{hours} validated hours", hours=sum(r["hours"] for r in validated))]
    if len(complete) < len(validated):
        partial = [DisplayText("{month} through {to}", month=r["month"], to=r["to"]) for r in validated if not r["complete"]]
        details.append(DisplayText("partial: {parts}", parts=partial))
    if len(files) > len(validated):
        details.append(DisplayText("{count} unverified month files", count=len(files) - len(validated)))
    rows = _csv(folder / "requests.csv")
    if rows:
        last = rows[-1]
        details.append(DisplayText("last request {time} (HTTP {status})", time=last.get("retrieved_utc", "-"), status=last.get("http_status", "-")))
    return DisplayText("{parts}", parts=details)


def pipeline(data):
    def files(pattern):
        return lambda p: DisplayText("{count} files", count=len(list(p.glob(pattern))))
    def lines(p):
        with open(p, encoding="utf-8") as f:
            return DisplayText("{count} rows", count=sum(1 for _ in f) - 1)
    def assignment(p):
        rows = _csv(p)
        return f"{sum(1 for r in rows if r['device_id'])} of {len(rows)} rows with device"
    def stage(p):
        rows = _csv(p)
        return DisplayText("{parts}", parts=[DisplayText("{status}={count}", status=DisplayText(status), count=sum(1 for r in rows if r["status"] == status)) for status in sorted({r["status"] for r in rows})])
    def icon_archive(p):
        rows = _csv(p)
        last = rows[-1] if rows else {}
        days = len(list((p.parent.parent / "data").glob("*/*/*")))
        return DisplayText("{days} days mirrored; last sync {time} (status {status}, {changed} files changed)", days=days, time=last.get("finished_utc", "-"), status=last.get("rsync_status", "-"), changed=last.get("files_changed", "-"))
    if configured():
        weather_path = Path(archive_root()).expanduser()
        weather = [{"module": "M1", "product": "Shared weather archive", "path": str(weather_path),
                    "exists": weather_path.is_dir(), "detail": "Validated coverage is checked when preparing an event"}]
    else:
        weather = [
            _product(data, "M1", "DWD 5-min station precipitation", "observations/dwd_stations_5min",
                     files("*/precipitation.csv.gz")),
            _product(data, "M1", "RADOLAN archives", "raw/dwd", files("**/*.tar*")),
            _product(data, "M1", "ICON-D2 own archive (mirror)", "raw/icon-d2-archive/sync/sync_log.csv", icon_archive),
        ]
    registry_path = private_path(data, "stations.sqlite3")
    registry_items = [{"module": "M2", "product": "Station registry", "path": "/stations", "href": "/stations",
                       "exists": registry_path.is_file(), "status": "missing", "detail": "Initialise the station registry"}]
    if registry_path.is_file():
        with Registry(registry_path) as registry:
            sites = registry.list("sites")
            hardware = registry.list("devices")
            bindings = assignments(data)
            ready = sum(not r["issues"] for r in bindings)
            registry_items[0].update(status="recorded", detail=DisplayText("{stations} stations; {sites} sites; {devices} devices; {unverified_sites} sites and {unverified_devices} devices to verify", stations=len(registry.list("stations")), sites=len(sites), devices=len(hardware), unverified_sites=sum(r["record_status"] != "confirmed" for r in sites), unverified_devices=sum(r["record_status"] != "confirmed" for r in hardware)))
            registry_items.append({"module": "M2", "product": "Registry sensor assignments", "path": "/stations#assignments", "href": "/stations#assignments",
                                   "exists": True, "status": "ready" if ready and ready == len(bindings) else "incomplete",
                                   "detail": DisplayText("{ready} of {total} assignments ready for stage derivation", ready=ready, total=len(bindings))})
    registry_items.append({"module": "M2", "product": "Stage registry consistency", "path": "derived/stage/report.csv", "exists": stage_current(data) if registry_path.is_file() else False,
                           "status": "current" if registry_path.is_file() and stage_current(data) else "outdated",
                           "detail": "Registry and observation inputs must match the stage derivation"})
    items = [
        *weather,
        _product(data, "M1", "Mikrotik uplinks (raw copy)", "raw/mikrotik-burgwald/uplinks/sources.csv", lines),
        _product(data, "M1", "ICON-D2 Open-Meteo archive", "raw/open-meteo/icon_d2", open_meteo_status),
        _product(data, "M1", "Terrain, soils, land use", "static", files("**/*.tif")),
        _product(data, "M2", "Mikrotik observations", "observations/mikrotik/coverage.csv", lines),
        *registry_items,
        _product(data, "M2", "Stage per site", "derived/stage/report.csv", stage),
        _product(data, "M2", "Discharge per site", "derived/discharge", files("*.csv")),
        _product(data, "M0", "Outlet delineation", "derived/catchments/delineation.gpkg"),
        _product(data, "M0", "Hydraulic cases", "derived/itzi", files("station_*/case.json")),
        _product(data, "M3", "Forcing per outlet", "forcing", files("*/*.csv")),
    ]
    runs = {}
    for status in (data / "jobs").glob("*/status.json"):
        try:
            job = json.loads(status.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        model = (job.get("settings") or {}).get("model", "itzi")
        key = f"{model}:{job.get('status')}"
        runs[key] = runs.get(key, 0) + 1
    items.append({"module": "M4", "product": "Model runs", "path": "jobs", "exists": bool(runs),
                  "detail": DisplayText("{parts}", parts=[DisplayText("{model}:{status}={count}", model=k.split(":")[0], status=DisplayText(k.split(":")[1]), count=v) for k, v in sorted(runs.items())]) if runs else DisplayText("none")})
    items.append({"module": "M5", "product": "Evaluation against observations", "path": "evaluation",
                  "exists": (data / "evaluation").exists(), "detail": "contract only"})
    operation = data / "operations/forecast-status.json"
    if operation.is_file():
        state = json.loads(operation.read_text())
        items.append({"module":"M1", "product":"Operational ICON-D2 forecast", "path":"/models?view=forecast", "href":"/models?view=forecast", "exists":True, "status":state.get("state","configured"), "detail":state.get("forecast_reference_time_utc", ""), "updated_utc":state.get("updated_utc", "")})
    for item in items:
        if isinstance(item.get("detail"), DisplayText):
            item["detail_message"] = item["detail"].message
        if item["product"] == "Stage per site" and not stage_current(data):
            item["status"] = "outdated"
    return items


# ------------------------------------------------------------------ rainfall event products
def events(data, case=cases.DEFAULT_CASE):
    out = []
    for path in sorted(cases.paths(data, case).events.glob("*/*/product.json")):
        try:
            p = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        rows = _csv(path.parent / "intervals.csv")
        out.append({k: p.get(k) for k in ("event", "product", "source", "method", "parameters", "start_utc", "end_utc",
                                          "intervals", "volume_m3", "mean_depth_mm", "loocv", "created_utc", "infiltration")}
                   | {"id": f"{p['event']}/{p['product']}",
                      "variogram": {k: v for k, v in (p.get("variogram") or {}).items() if k != "empirical"} or None,
                      "series": {"end_utc": [r["end_utc"] for r in rows],
                                 "mean_mm": [float(r["catchment_mean_mm"]) for r in rows],
                                 "stations": [int(r["stations"]) if r.get("stations") else None for r in rows]},
                      "stations": len((p.get("provenance") or {}).get("stations", [])) or None})
    return out


def event_detail(data, identifier, case=cases.DEFAULT_CASE):
    if not PRODUCT.fullmatch(identifier):
        raise ValueError("Unknown event product")
    where = cases.paths(data, case)
    folder = where.events / identifier
    p = json.loads((folder / "product.json").read_text(encoding="utf-8"))
    per_station = {}
    for r in _csv(folder / "loocv.csv"):
        s = per_station.setdefault(r["station_id"], {"station": r["station"], "observed": 0.0, "predicted": 0.0, "n": 0})
        s["observed"] += float(r["observed_mm"])
        s["predicted"] += float(r["predicted_mm"])
        s["n"] += 1
    p["loocv_stations"] = per_station
    p["frames"] = json.loads((folder / "frames/layer.json").read_text(encoding="utf-8"))
    p["grid"] = json.loads((where.viewer / "grid.json").read_text(encoding="utf-8"))
    p["case"] = case
    p["intervals_table"] = _csv(folder / "intervals.csv")
    return p


def event_frame(data, identifier, index, case=cases.DEFAULT_CASE):
    return (cases.paths(data, case).events / identifier / "frames" / f"{int(index):03d}.f32.gz").read_bytes()


# ------------------------------------------------------------------ maximum water depth per run
def run_max_depth(data, run):
    """Maximum water depth (m) on the published grid as gzip float32, cached in the run folder.

    LISFLOOD-FP: its .max ASCII grid. Itzi: maximum over the published water-depth frames.
    """
    import array
    import gzip as gz
    base = model_result(data, run)
    cache = base / "maximum_depth.f32.gz"
    if cache.is_file():
        return cache.read_bytes()
    grid = json.loads((cases.paths(data, job_case(data, run)).viewer / "grid.json").read_text(encoding="utf-8"))
    n = grid["width"] * grid["height"]
    if (base / "maximum_water_depth_m.asc").is_file():
        with open(base / "maximum_water_depth_m.asc", encoding="ascii") as f:
            header = {}
            for _ in range(6):
                key, value = f.readline().split()
                header[key.lower()] = float(value)
            values = array.array("f", (float(v) for line in f for v in line.split()))
        nodata = header.get("nodata_value", -9999.0)
        values = array.array("f", (v if v != nodata else -9999.0 for v in values))
    elif (base / "water_depth/layer.json").is_file():
        times = json.loads((base / "water_depth/layer.json").read_text())["times"]
        values = None
        for i in range(len(times)):
            frame = array.array("f")
            frame.frombytes(gz.open(base / "water_depth" / f"{i:03d}.f32.gz").read())
            values = frame if values is None else array.array("f", map(max, values, frame))
    else:
        raise FileNotFoundError("No depth output for this run")
    if len(values) != n:
        raise ValueError("Depth grid does not match the case grid")
    blob = gz.compress(values.tobytes(), 3)
    try:
        cache.write_bytes(blob)
    except OSError:
        pass
    return blob


# ------------------------------------------------------------------ outlet hydrograph per run
def outlet_series(data, run):
    base = model_result(data, run)
    summary = json.loads((base / "summary.json").read_text(encoding="utf-8"))
    model = summary.get("model", (summary.get("settings") or {}).get("model", "itzi"))
    times, flows = [], []
    if (base / "results/res.mass").is_file():
        with open(base / "results/res.mass", encoding="ascii") as f:
            header = f.readline().split()
            ti, qi = header.index("Time"), header.index("Qout")
            for line in f:
                parts = line.split()
                if len(parts) == len(header):
                    times.append(float(parts[ti]))
                    flows.append(float(parts[qi]))
        kind = "instantaneous outflow at each mass interval"
    elif (base / "water_balance.csv").is_file():
        rows = _csv(base / "water_balance.csv")
        start = datetime.fromisoformat(rows[0]["simulation_time"])
        previous = start
        for r in rows[1:]:
            t = datetime.fromisoformat(r["simulation_time"])
            dt = (t - previous).total_seconds()
            times.append((t - start).total_seconds())
            flows.append(-float(r["boundary_volume"]) / dt if dt else 0.0)
            previous = t
        kind = "mean outflow per output interval"
    else:
        raise FileNotFoundError("No outlet record for this run")
    return {"run": run, "model": model, "start_utc": summary.get("start_utc"), "seconds": times,
            "discharge_m3s": flows, "kind": kind, "settings": summary.get("settings"),
            "budget": {k: summary.get(k) for k in ("expected_rain_m3", "outflow_m3", "stored_m3",
                                                    "residual_m3", "tolerance_m3", "passed")},
            "rain_spatial": summary.get("rain_spatial", "rain field per cell")}


# ------------------------------------------------------------------ depth and discharge at one cell
def _values(folder, grid, cells):
    """Per frame the values at the given (row, col) cells, None for no data."""
    import gzip as gz
    import struct
    meta = json.loads((folder / "layer.json").read_text(encoding="utf-8"))
    width, height = grid["width"], grid["height"]
    out = []
    for i in range(len(meta["times"])):
        with gz.open(folder / f"{i:03d}.f32.gz", "rb") as handle:
            row_values = []
            for r, c in cells:
                if 0 <= r < height and 0 <= c < width:
                    handle.seek((r * width + c) * 4)
                    (v,) = struct.unpack("<f", handle.read(4))
                    row_values.append(None if v == -9999 or v != v else v)
                else:
                    row_values.append(None)
        out.append(row_values)
    return meta["times"], out


def run_point(data, run, row, column):
    """Water depth and cell throughflow (max of inflow and outflow, m3/s) through the run's output times."""
    base = model_result(data, run)
    grid = json.loads((cases.paths(data, job_case(data, run)).viewer / "grid.json").read_text(encoding="utf-8"))
    if not (0 <= row < grid["height"] and 0 <= column < grid["width"]):
        raise ValueError("Position is outside the grid")
    result = {"run": run, "row": row, "column": column,
              "easting": grid["west"] + (column + .5) * grid["step"],
              "northing": grid["north"] - (row + .5) * grid["step"]}
    if (base / "water_depth/layer.json").is_file():
        times, values = _values(base / "water_depth", grid, [(row, column)])
        result["depth"] = {"times": times, "values": [v[0] for v in values], "unit": "m"}
    if (base / "flow_east/layer.json").is_file() and (base / "flow_south/layer.json").is_file():
        times, east = _values(base / "flow_east", grid, [(row, column), (row, column - 1)])
        _, south = _values(base / "flow_south", grid, [(row, column), (row - 1, column)])
        q = []
        for (e, w), (s, n) in zip(east, south):
            e, w, s, n = (x or 0.0 for x in (e, w, s, n))
            inflow = max(w, 0) + max(-e, 0) + max(n, 0) + max(-s, 0)
            outflow = max(e, 0) + max(-w, 0) + max(s, 0) + max(-n, 0)
            q.append(max(inflow, outflow))
        result["discharge"] = {"times": times, "values": q, "unit": "m3/s",
                               "method": "cell throughflow max(inflow, outflow) from the edge flows"}
    if "depth" not in result:
        raise FileNotFoundError("This run has no depth layers")
    return result
