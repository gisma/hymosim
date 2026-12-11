"""ICON-D2 precipitation on the hydraulic case grid (used by event_fields for the sources
icon_archive and icon_openmeteo).

Each 10 m cell takes the value of the native ICON-D2 triangle that contains its centre
(method "triangle"); no interpolation between 2 km cells. The catchment volume is then
the area-weighted triangle sum. Native intervals are distributed uniformly over their
five-minute sub-intervals (an assumption, recorded in the product):

    icon_archive    own archive (raw/icon-d2-archive), TOT_PREC every 15 min, leads +15..+180 min
                    of the 3-hourly runs; interval depth = difference of accumulated values of the
                    same run. Reading the archive needs the netCDF4 package.
    icon_openmeteo  Open-Meteo Historical Forecast archive (raw/open-meteo/icon_d2), hourly
                    precipitation as preceding-hour sum; NumPy and the standard library only.
"""

import csv
import gzip
import json
from datetime import datetime, timedelta, timezone

import numpy as np

from analysis.data_acquisition.precipitation import shared_weather

FIVE = timedelta(minutes=5)
QUARTER = timedelta(minutes=15)
HOUR = timedelta(hours=1)


def assign_cells(lon, lat, vlon, vlat):
    """Index of the triangle (rows of vlon/vlat, shape (n, 3)) containing each point."""
    out = np.full(lon.size, -1, dtype=np.int64)
    box = (vlon.max(1) >= lon.min()) & (vlon.min(1) <= lon.max()) & (vlat.max(1) >= lat.min()) & (vlat.min(1) <= lat.max())
    for t in np.flatnonzero(box):
        (x1, x2, x3), (y1, y2, y3) = vlon[t], vlat[t]
        det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
        a = ((y2 - y3) * (lon - x3) + (x3 - x2) * (lat - y3)) / det
        b = ((y3 - y1) * (lon - x3) + (x1 - x3) * (lat - y3)) / det
        inside = (a >= -1e-12) & (b >= -1e-12) & (a + b <= 1 + 1e-12) & (out < 0)
        out[inside] = t
    if (out < 0).any():
        raise ValueError(f"{int((out < 0).sum())} case cells lie outside the available ICON-D2 triangles")
    return out


def _five_minute_ends(start, end):
    t, out = start + FIVE, []
    while t <= end:
        out.append(t)
        t += FIVE
    return out


def _ceil(t, step):
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    n = -(-(t - epoch) // step)
    return epoch + n * step


# ---------------------------------------------------------------- Open-Meteo
def openmeteo_triangles(folder):
    with (folder / "points.csv").open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or "vlat1" not in rows[0]:
        action = "restore the historical point grid" if shared_weather.configured() else "run retrieve.R open-meteo again"
        raise ValueError(f"{folder / 'points.csv'} has no triangle vertices: {action}")
    vlat = np.array([[float(r[f"vlat{i}"]) for i in (1, 2, 3)] for r in rows])
    vlon = np.array([[float(r[f"vlon{i}"]) for i in (1, 2, 3)] for r in rows])
    return [int(r["cell_index"]) for r in rows], vlon, vlat


def openmeteo_series(data, lon, lat, start, end):
    folder = data / "raw/open-meteo/icon_d2"
    cells, vlon, vlat = openmeteo_triangles(folder)
    which = assign_cells(lon, lat, vlon, vlat)
    used = np.unique(which)
    ends = _five_minute_ends(start, end)
    hour_ends = [_ceil(t, HOUR) for t in ends]
    hourly, files = {}, set()
    for month in sorted({t.strftime("%Y-%m") for t in hour_ends}):
        path = folder / f"{month}.json.gz"
        if not path.is_file():
            action = "restore the historical Open-Meteo month" if shared_weather.configured() else f"run retrieve.R open-meteo for {month}"
            raise FileNotFoundError(f"{path} missing: {action}")
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            body = json.load(handle)
        body = body if isinstance(body, list) else [body]
        if len(body) != len(cells):
            raise ValueError(f"{path.name}: {len(body)} points, points.csv lists {len(cells)}")
        times = body[0]["hourly"]["time"]
        if any(p["hourly"]["time"] != times or len(p["hourly"]["precipitation"]) != len(times) for p in body):
            raise ValueError(f"{path.name}: inconsistent hourly precipitation axes")
        values = np.array([[np.nan if v is None else v for v in p["hourly"]["precipitation"]] for p in body]).T
        for i, stamp in enumerate(times):
            hourly[datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)] = values[i]
        files.add(path.name)
    series = []
    for t, hour_end in zip(ends, hour_ends):
        if hour_end not in hourly or not np.isfinite(hourly[hour_end][used]).all():
            raise ValueError(f"No Open-Meteo precipitation for the hour ending {hour_end:%Y-%m-%d %H:%M} UTC")
        depth = hourly[hour_end][which] / 12.0
        series.append((t, depth, {"native_end": hour_end.isoformat()}))
    provenance = {"provider": "Open-Meteo Historical Forecast API, model dwd_icon_d2 (DWD ICON-D2), CC BY 4.0",
                  "files": sorted(files), "triangles": [cells[i] for i in used],
                  "native_interval_min": 60,
                  "temporal_disaggregation": "hourly sum distributed uniformly over 12 five-minute intervals (assumption)"}
    return series, provenance


# ---------------------------------------------------------------- own archive
def archive_series(data, lon, lat, start, end, *, bundles=None):
    try:
        from netCDF4 import Dataset
    except ImportError as error:
        raise RuntimeError("Reading the ICON-D2 archive needs the netCDF4 package "
                           "(pip install netCDF4, or python3-netcdf4 on Debian/Ubuntu)") from error
    root = data / "raw/icon-d2-archive"
    grid_path = root / "grid.nc"
    if bundles is not None:
        folder, first = next(iter(bundles.values()))
        grid_path = shared_weather.payload(folder, first, "grid")
    with Dataset(grid_path) as g:
        if "vlat" not in g.variables:
            raise ValueError("grid.nc has no triangle vertices: run 'meteodock grid-vertices' and sync again")
        cell_index = np.asarray(g["cell_index"][:], dtype=np.int64)
        vlat, vlon = np.asarray(g["vlat"][:], float), np.asarray(g["vlon"][:], float)
    which = assign_cells(lon, lat, vlon, vlat)
    used = np.unique(which)
    wanted = cell_index[used]
    quarters = sorted({_ceil(t, QUARTER) for t in _five_minute_ends(start, end)})
    cache, files, depth15, clipped = {}, set(), {}, 0.0
    for q in quarters:
        run, lead_min = shared_weather.icon_slot(q)
        lead = lead_min // 15
        key = run
        if key not in cache:
            if bundles is not None:
                folder, manifest = bundles[run]
                if manifest["grid"] != first["grid"]:
                    raise ValueError("ICON-D2 grid selection changes within the window")
                path = shared_weather.payload(folder, manifest, "data")
            else:
                path = root / "data" / f"{run:%Y}" / f"{run:%m}" / f"{run:%Y-%m-%d}" / "TOT_PREC.nc"
                if not path.is_file():
                    raise FileNotFoundError(f"{path} missing: sync the archive (retrieve.R icon-archive)")
                files.add(str(path.relative_to(data)))
            with Dataset(path) as ds:
                cols = {c: i for i, c in enumerate(np.asarray(ds["cell_index"][:], dtype=np.int64))}
                idx = [cols[c] for c in wanted]
                steps = list(np.asarray(ds["step"][:], dtype=int))
                values = ds["TOT_PREC"][:] if bundles is not None else ds["TOT_PREC"][run.hour // 3]
                acc = np.asarray(np.ma.filled(values[:, idx], np.nan), dtype=float)
            cache[key] = (steps, acc)
        steps, acc = cache[key]
        if lead * 15 not in steps:
            raise ValueError(f"Lead +{lead * 15} min of run {run:%Y-%m-%d %H} UTC not archived")
        now = acc[steps.index(lead * 15)]
        before = np.zeros_like(now) if lead == 1 else acc[steps.index((lead - 1) * 15)]
        if np.isnan(now).any() or np.isnan(before).any():
            raise ValueError(f"TOT_PREC of run {run:%Y-%m-%d %H} UTC, lead +{lead * 15} min is missing")
        d = now - before
        clipped += float(np.clip(-d, 0, None).sum())
        depth15[q] = np.clip(d, 0, None)
    position = {t: i for i, t in enumerate(used)}
    local = np.array([position[t] for t in which])
    series = [(t, depth15[_ceil(t, QUARTER)][local] / 3.0, {"native_end": _ceil(t, QUARTER).isoformat()})
              for t in _five_minute_ends(start, end)]
    provenance = {"provider": "MeteoDock ICON-D2 archive, DWD open data, TOT_PREC",
                  "files": sorted(files), "triangles": [int(c) for c in wanted],
                  "native_interval_min": 15,
                  "temporal_disaggregation": "15-min depth distributed uniformly over 3 five-minute intervals (assumption)",
                  "negative_differences_clipped_mm": clipped}
    return series, provenance
