"""Build rainfall event products on the hydraulic case grid from DWD stations, RADOLAN YW or ICON-D2.

    python3 -m analysis.data_acquisition.precipitation.event_fields build \
        --start 2026-10-08T04:25 --end 2026-10-08T10:25 --source stations --method ordinary_kriging

A product is a directory derived/events/<case>/<event>/<product>/ (case e.g. station_101) with
    product.json      settings, provenance, volumes and cross-validation summary
    intervals.csv     one row per five-minute interval (UTC bounds, catchment mean, volume, file)
    rain_###.asc.gz   rate in mm/h on the case grid (ESRI ASCII, gzip, NODATA outside the catchment)
    frames/           the same fields as interval depth (mm / 5 min) for the web map
    loocv.csv         leave-one-station-out errors (station products only)

Station values enter only with DWD quality level QN >= 2 (QN 1 = formal check only;
DWD warns that such records can contain marked errors). Kriging estimates below zero
are set to zero; the water this adds is reported per interval (clipped_mm) and in total.
Leave-one-out for kriging refits the variogram without the left-out station.

Station methods
    nearest           value of the nearest valid station (Thiessen polygons)
    idw               inverse distance weighting: power, number of neighbours, search radius
    ordinary_kriging  exponential or spherical variogram fitted to the pooled, variance-normalised
                      empirical semivariogram of all rainy intervals of the event; sill per interval
    ked               kriging with external drift on station elevation, same variogram
Radar methods (RADOLAN YW, 1 km)
    The archive supplies UTC interval bounds. The legacy binary stamp marks interval
    start and the ODIM stamp marks interval end.
    nearest           10 m cell takes the radar pixel containing its centre
    bilinear          bilinear interpolation between radar pixel centres

ICON-D2 sources (see icon_fields.py)
    icon_archive, icon_openmeteo   method "triangle": each 10 m cell takes the native ICON-D2
                    triangle containing it; native 15-min / 60-min depths distributed uniformly
                    over five minutes (recorded in product.json)

Historical coordinate transformations are implemented here. Shared ODIM grids use pyproj
and the archive's projection.
"""

import argparse
import csv
import errno
import gzip
import hashlib
import json
import math
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from spec import cases
from spec.cases import DEFAULT_CASE

INTERVAL = timedelta(minutes=5)
NODATA = -9999.0
REPO = Path(__file__).resolve().parents[3]
from hymosim.application import data_root

DATA = data_root()

STATION_METHODS = {
    "nearest": {},
    "idw": {"power": (2.0, 0.5, 4.0), "neighbours": (4, 1, 20), "radius_km": (50.0, 5.0, 150.0)},
    "ordinary_kriging": {"model": ("exponential", "spherical"), "neighbours": (16, 3, 40), "radius_km": (50.0, 5.0, 150.0)},
    "ked": {"model": ("exponential", "spherical"), "neighbours": (16, 4, 40), "radius_km": (50.0, 5.0, 150.0)},
}
RADAR_METHODS = {"nearest": {}, "bilinear": {}}
ICON_METHODS = {"triangle": {}}
ICON_SOURCES = ("icon_archive", "icon_openmeteo")


# ---------------------------------------------------------------- coordinates
_A, _F = 6378137.0, 1 / 298.257222101            # GRS80 (ETRS89)
_N = _F / (2 - _F)
_AA = _A / (1 + _N) * (1 + _N**2 / 4 + _N**4 / 64)
_ALPHA = (_N / 2 - 2 * _N**2 / 3 + 5 * _N**3 / 16, 13 * _N**2 / 48 - 3 * _N**3 / 5, 61 * _N**3 / 240)
_BETA = (_N / 2 - 2 * _N**2 / 3 + 37 * _N**3 / 96, _N**2 / 48 + _N**3 / 15, 17 * _N**3 / 480)
_DELTA = (2 * _N - 2 * _N**2 / 3 - 2 * _N**3, 7 * _N**2 / 3 - 8 * _N**3 / 5, 56 * _N**3 / 15)
_K0, _LON0, _FE = 0.9996, math.radians(9.0), 500000.0


def lonlat_to_utm32(lon, lat):
    """ETRS89 geographic to ETRS89 / UTM zone 32N (EPSG:25832), Krüger series."""
    lon, lat = np.radians(np.asarray(lon, float)), np.radians(np.asarray(lat, float))
    e = 2 * math.sqrt(_N) / (1 + _N)
    t = np.sinh(np.arctanh(np.sin(lat)) - e * np.arctanh(e * np.sin(lat)))
    dl = lon - _LON0
    xi_, eta_ = np.arctan2(t, np.cos(dl)), np.arctanh(np.sin(dl) / np.sqrt(1 + t**2))
    x, y = eta_.copy(), xi_.copy()
    for j, a in enumerate(_ALPHA, 1):
        x += a * np.cos(2 * j * xi_) * np.sinh(2 * j * eta_)
        y += a * np.sin(2 * j * xi_) * np.cosh(2 * j * eta_)
    return _FE + _K0 * _AA * x, _K0 * _AA * y


def utm32_to_lonlat(x, y):
    xi = np.asarray(y, float) / (_K0 * _AA)
    eta = (np.asarray(x, float) - _FE) / (_K0 * _AA)
    xi_, eta_ = xi.copy(), eta.copy()
    for j, b in enumerate(_BETA, 1):
        xi_ -= b * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
        eta_ -= b * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
    chi = np.arcsin(np.sin(xi_) / np.cosh(eta_))
    lat = chi.copy()
    for j, d in enumerate(_DELTA, 1):
        lat += d * np.sin(2 * j * chi)
    lon = _LON0 + np.arctan2(np.sinh(eta_), np.cos(xi_))
    return np.degrees(lon), np.degrees(lat)


# RADOLAN: polar stereographic on a sphere R = 6370040 m, true at 60 N, central meridian 10 E
# (same definition as analysis/data_acquisition/precipitation/radolan_yw.radar_crs).
RADOLAN_R, RADOLAN_WEST, RADOLAN_NORTH, RADOLAN_STEP, RADOLAN_SIZE = 6370040.0, -523462.2, -3758645.0, 1000.0, 900


def lonlat_to_radolan(lon, lat):
    lon, lat = np.radians(np.asarray(lon, float)), np.radians(np.asarray(lat, float))
    rho = RADOLAN_R * (1 + math.sin(math.radians(60))) * np.cos(lat) / (1 + np.sin(lat))
    dl = lon - math.radians(10)
    return rho * np.sin(dl), -rho * np.cos(dl)


# ---------------------------------------------------------------- case grid
class CaseGrid:
    def __init__(self, data, case=DEFAULT_CASE):
        where = cases.paths(data, case)
        manifest = json.loads((where.case / "case.json").read_text(encoding="utf-8"))
        g = manifest["grid"]
        self.case, self.west, self.south, self.north, self.step = case, g["west"], g["south"], g["north"], g["step"]
        self.width = int(round((g["east"] - g["west"]) / g["step"]))
        self.height = int(round((g["north"] - g["south"]) / g["step"]))
        viewer = where.viewer
        self.mask = self._frame(viewer / "mask/000.f32.gz") == 1
        if self.mask.sum() != manifest["active_cells"]:
            raise ValueError("Published mask disagrees with the case manifest")
        rows, cols = np.nonzero(self.mask)
        self.rows, self.cols = rows, cols
        self.x = self.west + (cols + 0.5) * self.step
        self.y = self.north - (rows + 0.5) * self.step
        elevation = self._frame(viewer / "elevation/000.f32.gz")
        self.elevation = elevation[self.mask].astype(float)
        self.cell_area = self.step**2

    def _frame(self, path):
        with gzip.open(path, "rb") as f:
            return np.frombuffer(f.read(), "<f4").reshape(self.height, self.width)

    def full(self, values, fill=NODATA):
        out = np.full((self.height, self.width), fill, dtype=np.float32)
        out[self.mask] = values
        return out


# ---------------------------------------------------------------- station data
def station_window(data, start, end):
    """Return the directory of a station retrieval window covering [start, end]."""
    root = data / "observations/dwd_stations_5min"
    for folder in sorted(root.glob("*_*")):
        first, last = folder.name.split("_")
        lo = datetime.fromisoformat(first).replace(tzinfo=timezone.utc)
        hi = datetime.fromisoformat(last).replace(tzinfo=timezone.utc)
        if lo <= start and end <= hi:
            return folder
    raise FileNotFoundError(f"No DWD station retrieval covers {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC; "
                            "supply an existing observation window or configure MeteoDock")


MIN_QUALITY = 2
MIN_EVENT_STATIONS = 3


def read_stations(folder, start, end, min_quality=MIN_QUALITY, stats=None):
    """Station values per interval end. Values with QN below min_quality or without QN are dropped."""
    with open(folder / "stations.csv", newline="", encoding="utf-8") as f:
        meta = {r["station_id"]: r for r in csv.DictReader(f)}
    ends = {start + INTERVAL * (i + 1): {} for i in range(int((end - start) / INTERVAL))}
    keys = {t.strftime("%Y-%m-%dT%H:%M:%SZ"): t for t in ends}
    counts = {"accepted": 0, "rejected_quality": 0, "quality_levels": {}}
    with gzip.open(folder / "precipitation.csv.gz", "rt", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            t = keys.get(r["interval_end"])
            if t is not None and r["precipitation_mm"] not in ("", "NA"):
                v = float(r["precipitation_mm"])
                if math.isfinite(v) and v >= 0:
                    q = (r.get("quality_flag") or "").strip()
                    counts["quality_levels"][q or "missing"] = counts["quality_levels"].get(q or "missing", 0) + 1
                    if not q.isdigit() or int(q) < min_quality:
                        counts["rejected_quality"] += 1
                        continue
                    counts["accepted"] += 1
                    ends[t][r["station_id"]] = v
    if stats is not None:
        stats.update(counts, min_quality=min_quality)
    ids = sorted({s for values in ends.values() for s in values} & meta.keys())
    lon = np.array([float(meta[s]["longitude"]) for s in ids])
    lat = np.array([float(meta[s]["latitude"]) for s in ids])
    x, y = lonlat_to_utm32(lon, lat)
    z = np.array([float(meta[s]["elevation_m"]) for s in ids])
    names = [meta[s]["station"] for s in ids]
    return ids, names, x, y, z, ends


# ---------------------------------------------------------------- interpolators
def _variogram(model, h, nugget, sill, rng):
    h = np.asarray(h, float)
    if model == "spherical":
        r = np.minimum(h / rng, 1.0)
        g = nugget + (sill - nugget) * (1.5 * r - 0.5 * r**3)
    else:
        g = nugget + (sill - nugget) * (1 - np.exp(-3 * h / rng))  # practical range
    return np.where(h > 0, g, 0.0)


def fit_variogram(model, sx, sy, fields, max_lag=60000.0, bins=12):
    """Fit nugget fraction and range to the pooled variance-normalised semivariogram.

    Each rainy interval contributes 0.5 (zi - zj)^2 / var(z) for all station pairs.
    The normalised sill is 1; the sill of an interval is its sample variance.
    """
    d = np.hypot(sx[:, None] - sx[None, :], sy[:, None] - sy[None, :])
    iu = np.triu_indices(len(sx), 1)
    edges = np.linspace(0, max_lag, bins + 1)
    sums, counts = np.zeros(bins), np.zeros(bins)
    used = 0
    for z in fields:
        ok = np.isfinite(z)
        if ok.sum() < 4 or np.var(z[ok]) <= 0:
            continue
        used += 1
        zz = np.where(ok, z, np.nan)
        g = 0.5 * (zz[:, None] - zz[None, :])**2 / np.var(z[ok])
        gi, di = g[iu], d[iu]
        sel = np.isfinite(gi) & (di < max_lag)
        b = np.minimum((di[sel] / max_lag * bins).astype(int), bins - 1)
        np.add.at(sums, b, gi[sel])
        np.add.at(counts, b, 1)
    centres = (edges[:-1] + edges[1:]) / 2
    have = counts > 0
    if used == 0 or have.sum() < 3:
        return {"model": model, "nugget": 0.0, "sill": 1.0, "range_m": 20000.0, "intervals_used": used,
                "fitted": False, "note": "too few rainy intervals; default range 20 km, no nugget"}
    gam = sums[have] / counts[have]
    best = None
    for nug in np.linspace(0, 0.8, 17):
        for rng in np.linspace(2000, 80000, 79):
            pred = _variogram(model, centres[have], nug, 1.0, rng)
            err = np.sum(counts[have] * (pred - gam)**2)
            if best is None or err < best[0]:
                best = (err, nug, rng)
    return {"model": model, "nugget": float(best[1]), "sill": 1.0, "range_m": float(best[2]),
            "intervals_used": used, "fitted": True,
            "empirical": {"lag_m": centres[have].round(0).tolist(), "gamma": gam.round(4).tolist(),
                          "pairs": counts[have].astype(int).tolist()}}


def interpolation_weights(method, params, sx, sy, sz, tx, ty, tz, variogram=None):
    """Weights (targets x k) and station indices for all targets.

    Kriging weights do not depend on the sill of the interval (the covariance is
    sill * (1 - normalised variogram)), so they are computed once per set of
    available stations and reused for every interval with the same set.
    """
    n = len(sx)
    dist = np.hypot(tx[:, None] - sx[None, :], ty[:, None] - sy[None, :])
    if method == "nearest" or n == 1:
        return np.argmin(dist, axis=1)[:, None], np.ones((len(tx), 1))
    k = min(int(params.get("neighbours", 4)), n)
    radius = float(params.get("radius_km", 50.0)) * 1000
    order = np.argsort(dist, axis=1)[:, :k]
    near = np.take_along_axis(dist, order, axis=1)
    inside = near <= radius
    if method == "idw":
        w = np.where(inside, 1.0 / np.maximum(near, 1.0) ** float(params.get("power", 2.0)), 0.0)
        s = w.sum(axis=1, keepdims=True)
        return order, np.where(s > 0, w / np.where(s > 0, s, 1), np.nan)
    vg = variogram or {"model": "exponential", "nugget": 0.0, "range_m": 20000.0}
    model, nug, rng = vg["model"], vg["nugget"], vg["range_m"]
    drift = method == "ked"
    cov = lambda h: 1.0 - _variogram(model, h, nug, 1.0, rng)  # noqa: E731  normalised covariance
    keyed = np.where(inside, order, n)
    keyed.sort(axis=1)
    groups, inverse = np.unique(keyed, axis=0, return_inverse=True)
    inverse = inverse.ravel()
    weights = np.full((len(tx), k), np.nan)
    index = np.zeros((len(tx), k), int)
    for g, key in enumerate(groups):
        sel = key[key < n]
        rows = np.nonzero(inverse == g)[0]
        m = len(sel)
        if m == 0 or (drift and m < 3):
            continue
        extra = 2 if drift else 1
        K = np.zeros((m + extra, m + extra))
        K[:m, :m] = cov(np.hypot(sx[sel][:, None] - sx[sel][None, :], sy[sel][:, None] - sy[sel][None, :]))
        K[:m, m] = K[m, :m] = 1.0
        if drift:
            K[:m, m + 1] = K[m + 1, :m] = sz[sel]
        rhs = np.zeros((m + extra, len(rows)))
        rhs[:m] = cov(np.hypot(tx[rows][None, :] - sx[sel][:, None], ty[rows][None, :] - sy[sel][:, None]))
        rhs[m] = 1.0
        if drift:
            rhs[m + 1] = tz[rows]
        try:
            w = np.linalg.solve(K, rhs)
        except np.linalg.LinAlgError:
            w = np.linalg.lstsq(K, rhs, rcond=None)[0]
        index[rows, :m] = sel
        weights[rows, :m] = w[:m].T
        weights[rows, m:] = 0.0
    return index, weights


def apply_weights(index, weights, values, clip=True, stats=None):
    out = np.nansum(weights * values[index], axis=1)
    out[np.all(~np.isfinite(weights) | (weights == 0), axis=1)] = np.nan
    if not clip:
        return out
    negative = np.where(np.isfinite(out) & (out < 0), -out, 0.0)  # kriging can give negative depths
    if stats is not None:
        stats["clipped_sum_mm"] = stats.get("clipped_sum_mm", 0.0) + float(negative.sum())
        stats["clipped_cells"] = stats.get("clipped_cells", 0) + int((negative > 0).sum())
    return np.maximum(out, 0.0)


def interpolate(method, params, sx, sy, sz, values, tx, ty, tz, variogram=None, cache=None, stats=None):
    """Interpolate station values to target points. NaN station values are ignored."""
    ok = np.nonzero(np.isfinite(values))[0]
    if len(ok) == 0:
        return np.full(len(tx), np.nan)
    v = values[ok]
    if np.all(v == v[0]):
        return np.full(len(tx), float(v[0]))
    key = tuple(ok)
    if cache is not None and key in cache:
        index, weights = cache[key]
    else:
        index, weights = interpolation_weights(method, params, sx[ok], sy[ok], sz[ok], tx, ty, tz, variogram)
        if cache is not None:
            cache[key] = (index, weights)
    return apply_weights(index, weights, v, clip=method in ("ordinary_kriging", "ked"), stats=stats)


def loocv(method, params, sx, sy, sz, fields, variogram):
    """Leave-one-station-out prediction for every interval with rain at any station.

    For kriging the variogram is refitted without the left-out station, so that its
    values influence neither the weights nor the variogram of its own prediction.
    """
    refit = {}
    if method in ("ordinary_kriging", "ked") and variogram is not None:
        rainy = [z for _, z in fields if np.nanmax(z) > 0]
        for i in range(len(sx)):
            keep = np.arange(len(sx)) != i
            refit[i] = fit_variogram(variogram["model"], sx[keep], sy[keep], [z[keep] for z in rainy])
    rows = []
    for t, z in fields:
        ok = np.isfinite(z)
        if ok.sum() < 3 or np.nanmax(z) <= 0:
            continue
        for i in np.nonzero(ok)[0]:
            rest = z.copy()
            rest[i] = np.nan
            p = interpolate(method, params, sx, sy, sz, rest, sx[i:i + 1], sy[i:i + 1], sz[i:i + 1],
                            refit.get(i, variogram))[0]
            rows.append((t, i, float(z[i]), float(p)))
    return rows


# ---------------------------------------------------------------- radar
def _radar_sample(depth, col_f, row_f, method):
    if method == "nearest":
        col, row = np.floor(col_f).astype(int), np.floor(row_f).astype(int)
        dx = dy = 0
    else:
        c, r = col_f - 0.5, row_f - 0.5
        col, row = np.floor(c).astype(int), np.floor(r).astype(int)
        dx, dy = c - col, r - row
    border = method != "nearest"
    if (row.min() < 0 or col.min() < 0 or row.max() + border >= depth.shape[0]
            or col.max() + border >= depth.shape[1]):
        raise ValueError("RADOLAN grid does not cover the catchment")
    if not border:
        return depth[row, col]
    return (depth[row, col] * (1 - dx) * (1 - dy) + depth[row, col + 1] * dx * (1 - dy)
            + depth[row + 1, col] * (1 - dx) * dy + depth[row + 1, col + 1] * dx * dy)


def shared_radar_fields(bundle, grid, start, end, method):
    from analysis.data_acquisition.precipitation.shared_weather import radar_records

    lon, lat = utm32_to_lonlat(grid.x, grid.y)
    positions, results = {}, []
    for stamp, depth, _, transform, projection, sample in radar_records(*bundle, start, end):
        role = sample["file_role"]
        if role not in positions:
            if role == "radolan-900":
                rx, ry = lonlat_to_radolan(lon, lat)
            else:
                from pyproj import Transformer
                rx, ry = Transformer.from_crs(4326, projection, always_xy=True).transform(lon, lat)
            positions[role] = (rx - transform[0]) / transform[1], (ry - transform[3]) / transform[5]
        values = _radar_sample(depth, *positions[role], method)
        if not np.all(np.isfinite(values)):
            raise ValueError(f"YW has missing or flagged pixels in the catchment at {stamp.isoformat()}")
        results.append((stamp, values.astype(float), {"member": sample["provenance"]["member"]}))
    return results


def radar_fields(data, grid, start, end, method):
    from analysis.data_acquisition.precipitation.radolan_yw import MEMBER, decode, member_stamp  # numpy-only
    lon, lat = utm32_to_lonlat(grid.x, grid.y)
    rx, ry = lonlat_to_radolan(lon, lat)
    col_f = (rx - RADOLAN_WEST) / RADOLAN_STEP
    row_f = (RADOLAN_NORTH - ry) / RADOLAN_STEP
    archives, target, out = data / "raw/dwd/radolan/yw", start + INTERVAL, []
    while target <= end:
        day = member_stamp(target)  # YW stamps mark the interval start; archives are per stamp date
        candidates = [archives / f"YW-{day:%y%m%d}.tar.gz", archives / f"YW-{day:%Y%m%d}.tar.gz"]
        archive = next((p for p in candidates if p.is_file()), None)
        if archive is None:
            raise FileNotFoundError(f"No YW daily archive for {day:%Y-%m-%d}; "
                                    "supply the retained radar input or configure MeteoDock")
        with tarfile.open(archive, "r|gz") as tar:
            for member in tar:
                match = MEMBER.fullmatch(Path(member.name).name)
                if not match:
                    continue
                stamp = datetime.strptime(match[1], "%y%m%d%H%M").replace(tzinfo=timezone.utc)
                if stamp != member_stamp(target):
                    continue
                when, depth, flags = decode(tar.extractfile(member).read())
                vals = _radar_sample(depth, col_f, row_f, method)
                if np.any(~np.isfinite(vals)):
                    raise ValueError(f"YW has missing or flagged pixels in the catchment at {stamp:%Y-%m-%d %H:%M}")
                out.append((target, vals.astype(float), {"archive": archive.name, "member": member.name}))
                target += INTERVAL
                if target > end:
                    break
        if target <= end and member_stamp(target).date() == day.date():
            raise ValueError(f"Missing YW interval ending at {target:%Y-%m-%d %H:%M}")
    return out


# ---------------------------------------------------------------- writing
def write_asc_gz(path, grid, values):
    with gzip.open(path, "wt", encoding="ascii", compresslevel=6) as f:
        f.write(f"ncols {grid.width}\nnrows {grid.height}\nxllcorner {grid.west}\nyllcorner {grid.south}\n"
                f"cellsize {grid.step}\nNODATA_value {NODATA:g}\n")
        np.savetxt(f, values, fmt="%.7g")


def product_id(source, method, params):
    text = json.dumps(params, sort_keys=True)
    return f"{source}-{method}" + (f"-{hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:6]}" if params else "")


def event_id(start, end):
    return f"{start:%Y%m%dT%H%M}_{end:%Y%m%dT%H%M}"


def check_params(source, method, params):
    table = STATION_METHODS if source == "stations" else ICON_METHODS if source in ICON_SOURCES else RADAR_METHODS
    if method not in table:
        raise ValueError(f"Unknown {source} method {method}; choose {', '.join(table)}")
    clean = {}
    for key, spec in table[method].items():
        value = params.get(key, spec[0])
        if isinstance(spec[0], str):
            if value not in spec:
                raise ValueError(f"{key} must be one of {spec}")
        else:
            value = type(spec[0])(value)
            if not spec[1] <= value <= spec[2]:
                raise ValueError(f"{key} must be between {spec[1]} and {spec[2]}")
        clean[key] = value
    if set(params) - set(table[method]):
        raise ValueError(f"Unknown parameters {sorted(set(params) - set(table[method]))}")
    return clean


def build(data, start, end, source, method, params=None, case=DEFAULT_CASE, output=None):
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    if end <= start or (end - start) % INTERVAL or start.minute % 5:
        raise ValueError("Use a UTC window aligned to five minutes")
    if end - start > timedelta(days=3):
        raise ValueError("Events are limited to three days")
    from analysis.data_acquisition.precipitation import shared_weather

    if source == "icon_archive" and not shared_weather.configured():
        raise ValueError("Configure MeteoDock for ICON-D2 inputs; direct archive reads are disabled")
    if shared_weather.configured() and source in shared_weather.PRODUCTS:
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        station_checks = {"min_stations": MIN_EVENT_STATIONS, "min_quality": MIN_QUALITY} if source == "stations" else {}
        with shared_weather.inputs(source, start, end, cached_from=data, **station_checks) as bundles:
            return _build(data, start, end, source, method, params, case, output, bundles)
    return _build(data, start, end, source, method, params, case, output, None)


def _build(data, start, end, source, method, params, case, output, bundles):
    from analysis.data_acquisition.precipitation import shared_weather

    params = check_params(source, method, params or {})
    grid = CaseGrid(data, case)
    eid, pid = event_id(start, end), product_id(source, method, params)
    if bundles is not None:
        pid = f"{pid}-archive-{shared_weather.revision(bundles)}"
    folder = output or cases.paths(data, case).events / eid / pid
    if (folder / "product.json").is_file():
        return folder
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".rainfall-", dir=folder.parent) as staged:
        tmp = Path(staged) / "product"
        (tmp / "frames").mkdir(parents=True, exist_ok=True)
        provenance, extra = {}, {}
        if source == "stations":
            win = bundles["stations"][0] if bundles is not None else station_window(data, start, end)
            quality = {}
            ids, names, sx, sy, sz, ends = read_stations(win, start, end, stats=quality)
            fields = [(t, np.array([vals.get(s, np.nan) for s in ids])) for t, vals in ends.items()]
            variogram = None
            if method in ("ordinary_kriging", "ked"):
                variogram = fit_variogram(params["model"], sx, sy, [z for _, z in fields if np.nanmax(z) > 0])
                extra["variogram"] = variogram
            series, cache, clipped_total = [], {}, 0.0
            for t, z in fields:
                if np.isfinite(z).sum() < MIN_EVENT_STATIONS:
                    raise ValueError(f"Fewer than three stations with values for the interval ending {t:%Y-%m-%d %H:%M}")
                st = {}
                values = interpolate(method, params, sx, sy, sz, z, grid.x, grid.y, grid.elevation, variogram, cache, st)
                clipped = st.get("clipped_sum_mm", 0.0) / len(grid.x)
                clipped_total += clipped
                series.append((t, values, {"stations": int(np.isfinite(z).sum()), "clipped_mm": f"{clipped:.5f}"}))
            if method in ("ordinary_kriging", "ked"):
                extra["clipping"] = {"added_catchment_mean_mm": clipped_total,
                                     "added_volume_m3": clipped_total * grid.mask.sum() * grid.cell_area / 1000,
                                     "note": "negative kriging estimates set to zero; this water is added to the product"}
            errors = loocv(method, params, sx, sy, sz, fields, variogram)
            with open(tmp / "loocv.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["interval_end_utc", "station_id", "station", "observed_mm", "predicted_mm"])
                for t, i, o, p in errors:
                    w.writerow([t.isoformat(), ids[i], names[i], f"{o:.3f}", f"{p:.3f}"])
            if errors:
                obs, pred = np.array([e[2] for e in errors]), np.array([e[3] for e in errors])
                extra["loocv"] = {"n": len(errors), "rmse_mm": float(np.sqrt(np.mean((pred - obs)**2))),
                                  "mae_mm": float(np.mean(np.abs(pred - obs))), "bias_mm": float(np.mean(pred - obs)),
                                  "observed_total_mm": float(obs.sum()), "predicted_total_mm": float(pred.sum())}
            provenance = {"stations": [
                {"station_id": s, "station": n, "x": round(float(a), 1), "y": round(float(b), 1), "elevation_m": float(e)}
                for s, n, a, b, e in zip(ids, names, sx, sy, sz)],
                "provider": "DWD Climate Data Center, 5-minute precipitation (RS_05)", "quality_filter": quality}
        elif source == "radar":
            provenance = {"provider": "DWD RADOLAN YW (quasi gauge-adjusted 5-min, 1 km)"}
            if bundles is not None:
                series = shared_radar_fields(bundles["radar"], grid, start, end, method)
            else:
                series = radar_fields(data, grid, start, end, method)
                provenance["archives"] = sorted({m["archive"] for _, _, m in series})
        elif source in ICON_SOURCES:
            from analysis.data_acquisition.precipitation import icon_fields
            lon, lat = utm32_to_lonlat(grid.x, grid.y)
            build_series = icon_fields.archive_series if source == "icon_archive" else icon_fields.openmeteo_series
            options = {"bundles": bundles} if source == "icon_archive" else {}
            series, provenance = build_series(data, lon, lat, start, end, **options)
            extra["temporal_disaggregation"] = provenance["temporal_disaggregation"]
        else:
            raise ValueError("source must be stations, radar, icon_archive or icon_openmeteo")
        if bundles is not None:
            provenance["weather_bundles"] = shared_weather.provenance(bundles)
        rows, frame_max = [], 0.0
        for i, (t, depth, meta) in enumerate(series):
            if bundles is not None and not np.all(np.isfinite(depth)):
                raise ValueError(f"Rainfall is missing in the catchment at {t.isoformat()}")
            depth = np.where(np.isfinite(depth), depth, 0.0)
            name = f"rain_{i:03d}.asc.gz"
            write_asc_gz(tmp / name, grid, grid.full(depth * 12))
            with gzip.open(tmp / "frames" / f"{i:03d}.f32.gz", "wb", compresslevel=3) as f:
                f.write(grid.full(depth).astype("<f4").tobytes())
            frame_max = max(frame_max, float(depth.max()))
            volume = float(depth.sum() * grid.cell_area / 1000)
            rows.append({"index": i, "start_utc": (t - INTERVAL).isoformat(), "end_utc": t.isoformat(), "file": name,
                         "catchment_mean_mm": f"{depth.mean():.5f}", "volume_m3": f"{volume:.4f}",
                         **{k: v for k, v in meta.items() if k in ("stations", "member", "clipped_mm", "native_end")}})
        with open(tmp / "intervals.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        with open(tmp / "frames/layer.json", "w", encoding="utf-8") as f:
            json.dump({"title": f"{source} · {method}", "unit": "mm / 5 min", "detail": "", "range": [0, frame_max],
                       "times": [r["end_utc"] for r in rows]}, f)
        total = sum(float(r["volume_m3"]) for r in rows)
        product = {"schema_version": 2, "event": eid, "product": pid, "case": case, "source": source, "method": method,
                   "parameters": params, "start_utc": start.isoformat(), "end_utc": end.isoformat(),
                   "intervals": len(rows), "volume_m3": total, "mean_depth_mm": total / (grid.mask.sum() * grid.cell_area) * 1000,
                   "rate_files": "rain_###.asc.gz, mm/h, EPSG:25832 case grid", "provenance": provenance,
                   "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), **extra}
        with open(tmp / "product.json", "w", encoding="utf-8") as f:
            json.dump(product, f, indent=1)
        try:
            tmp.rename(folder)
        except OSError as error:
            if error.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not (folder / "product.json").is_file():
                raise
    return folder


def list_products(data, case=DEFAULT_CASE):
    out = []
    for path in sorted(cases.paths(data, case).events.glob("*/*/product.json")):
        try:
            p = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        p.pop("provenance", None)
        if "variogram" in p:
            p["variogram"].pop("empirical", None)
        out.append(p)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--data", type=Path, default=DATA)
    b.add_argument("--start", required=True, help="UTC, e.g. 2026-10-08T04:25")
    b.add_argument("--end", required=True)
    b.add_argument("--source", choices=["stations", "radar", *ICON_SOURCES], required=True)
    b.add_argument("--method", required=True)
    b.add_argument("--params", default="{}", help='JSON, e.g. {"power": 2, "neighbours": 4}')
    b.add_argument("--case", default=DEFAULT_CASE, help="hydraulic case, e.g. station_108")
    a = ap.parse_args()
    folder = build(a.data.resolve(), datetime.fromisoformat(a.start), datetime.fromisoformat(a.end),
                   a.source, a.method, json.loads(a.params), a.case)
    print(folder)
    print(json.dumps({k: v for k, v in json.loads((folder / "product.json").read_text()).items()
                      if k not in ("provenance",)}, indent=1)[:2000])


if __name__ == "__main__":
    main()
