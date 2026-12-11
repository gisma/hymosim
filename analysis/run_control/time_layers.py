"""Publish time-indexed raster layers on the grid of a hydraulic case."""

import argparse
import csv
from datetime import datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import tempfile

import numpy as np
from osgeo import gdal, osr
from scipy.spatial import cKDTree

from analysis.data_acquisition.precipitation import shared_weather
from analysis.model_core.build_domain import DATA, Grid, NODATA, reference, write_json, write_raster
from spec import cases
from spec.cases import DEFAULT_CASE

YEAR = "2025-11-28_2026-11-28"


def stamp(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()


def csv_rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def publish_layer(path, entries, title, unit, detail, value_range=None):
    timestamps = []
    minimum, maximum = np.inf, -np.inf
    path.mkdir(parents=True)
    for i, (time, source, scale) in enumerate(entries):
        raster = gdal.Open(str(source))
        values = raster.ReadAsArray()
        nodata = raster.GetRasterBand(1).GetNoDataValue()
        valid = np.isfinite(values) & (values != nodata)
        if valid.any():
            minimum = min(minimum, float(values[valid].min()) * scale)
            maximum = max(maximum, float(values[valid].max()) * scale)
        frame = np.where(valid, values * scale, NODATA).astype("<f4")
        with gzip.open(path / f"{i:03d}.f32.gz", "wb", compresslevel=3) as handle:
            handle.write(frame.tobytes())
        timestamps.append(time)
    if not timestamps:
        raise ValueError(f"No frames for {title}")
    if value_range is None:
        value_range = [minimum, maximum] if np.isfinite(minimum) else [0, 1]
    write_json(path / "layer.json", {
        "title": title, "unit": unit, "detail": detail, "times": timestamps,
        "range": value_range,
    })


def station_forcing(data, output, grid, mask, intervals):
    legacy = data / "observations/dwd_stations_5min" / YEAR
    start = datetime.fromisoformat(intervals[0]["start_utc"])
    end = datetime.fromisoformat(intervals[-1]["end_utc"])
    with shared_weather.station_files(legacy, start, end) as observations:
        return _station_forcing(observations, output, grid, mask, intervals)


def _station_forcing(observations, output, grid, mask, intervals):
    start_times = {stamp(row["end_utc"]): {} for row in intervals}
    # The stored CSV abbreviates UTC with Z.
    keys = {key.replace("+00:00", "Z"): key for key in start_times}
    with gzip.open(observations / "precipitation.csv.gz", "rt", newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            time = keys.get(row["interval_end"])
            if time is not None and row["precipitation_mm"]:
                amount = float(row["precipitation_mm"])
                if np.isfinite(amount) and amount >= 0:
                    start_times[time][row["station_id"]] = amount

    project = osr.CoordinateTransformation(reference(4326), reference(grid.epsg))
    sites = {row["station_id"]: project.TransformPoint(float(row["longitude"]), float(row["latitude"]))[:2]
             for row in csv_rows(observations / "stations.csv")}
    valid_rows, valid_columns = np.where(mask)
    centers = np.column_stack((grid.west + (valid_columns + .5) * grid.step,
                               grid.north - (valid_rows + .5) * grid.step))
    weights_by_sites = {}
    metadata = []
    output.mkdir()
    for i, (time, values) in enumerate(start_times.items()):
        ids = tuple(sorted(values.keys() & sites.keys()))
        if len(ids) < 4:
            raise ValueError(f"Fewer than four stations with observations at {time}")
        if ids not in weights_by_sites:
            tree = cKDTree([sites[key] for key in ids])
            distances, indices = tree.query(centers, k=4, distance_upper_bound=50000)
            if not np.all(np.isfinite(distances)):
                raise ValueError(f"Open station interpolation coverage at {time}")
            weights = 1 / np.maximum(distances, 1.) ** 2
            weights_by_sites[ids] = (indices, weights / weights.sum(axis=1)[:, None])
        indices, weights = weights_by_sites[ids]
        depths = np.sum(np.asarray([values[key] for key in ids])[indices] * weights, axis=1)
        rates = np.full(grid.shape, NODATA, dtype=np.float32)
        rates[mask] = depths * 12
        filename = f"rain_{i:03d}.tif"
        write_raster(output / filename, grid, rates)
        metadata.append({"archive_interval": i, "end_utc": time,
                         "native_m3": float(depths.sum() * grid.step**2 / 1000),
                         "stations_available": len(ids), "file": filename})
    with (output / "intervals.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=metadata[0])
        writer.writeheader()
        writer.writerows(metadata)
    return metadata


def publish_inputs(data, case_id=DEFAULT_CASE):
    where = cases.paths(data, case_id)
    case = where.case
    manifest = json.loads((case / "case.json").read_text())
    grid = Grid(**manifest["grid"])
    intervals = csv_rows(case / "event/intervals.csv")
    mask = gdal.Open(str(case / "mask.tif")).ReadAsArray() > 0
    destination = where.viewer
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        stage = Path(folder) / "viewer"
        stage.mkdir()
        estimated = stage / "station_inputs"
        stations = station_forcing(data, estimated, grid, mask, intervals)
        radar = [(stamp(row["end_utc"]), case / "event" / (row["map"] + ".tif"), 1 / 12) for row in intervals]
        station_entries = [(row["end_utc"], estimated / row["file"], 1 / 12) for row in stations]
        for name, sources, title, detail in (
            ("radar", radar, "Radar rainfall", "DWD RADOLAN YW, 1 km source pixels on the model grid."),
            ("stations", station_entries, "Station rainfall", "Inverse-distance-squared interpolation of the four nearest valid DWD stations within 50 km.")
        ):
            publish_layer(stage / name, sources, title, "mm / 5 min", detail)
        for name, title, unit, detail in (
            ("elevation", "Terrain elevation", "m", "Mean elevation from the original 1 m terrain."),
            ("manning", "Manning roughness", "s m⁻¹ᐟ³", "CORINE-based working values for surface friction."),
            ("boundary", "Boundary type", "code",
             "1 is closed. The outlet cell is 2 (open, on a grid side) or 4 (held at zero depth, inside the grid)."),
            ("mask", "Active model cells", "code", "Cells included in the hydraulic simulation."),
        ):
            publish_layer(stage / name, [(None, case / f"{name}.tif", 1)], title, unit, detail)
        write_json(stage / "grid.json", {"width": grid.shape[1], "height": grid.shape[0],
                                        "west": grid.west, "north": grid.north, "step": grid.step})
        stage.rename(destination)
    return destination


def publish_output(output):
    with (output / "depth_times.txt").open(encoding="utf-8") as handle:
        times = [line.strip() for line in handle if line.strip()]
    entries = [(stamp(time + "+00:00"), output / "depth" / f"{i:03d}.tif", 1)
               for i, time in enumerate(times)]
    publish_layer(output / "water_depth", entries, "Simulated water depth", "m",
                  "Computed Itzi water surface elevation minus terrain elevation at the output time.")
    for var, name, title, detail in (
        ("qx", "flow_east", "Flow across the east cell edge", "Itzi qx at the output time, positive eastward."),
        ("qy", "flow_south", "Flow across the south cell edge", "Itzi qy at the output time, positive southward."),
    ):
        if (output / f"{var}_times.txt").is_file() and not (output / name / "layer.json").is_file():
            with (output / f"{var}_times.txt").open(encoding="utf-8") as handle:
                flow_times = [line.strip() for line in handle if line.strip()]
            publish_layer(output / name, [(stamp(t + "+00:00"), output / var / f"{i:03d}.tif", 1)
                                          for i, t in enumerate(flow_times)], title, "m3/s", detail)
    imports = dict(line.split("|") for line in (output / "imports.txt").read_text().splitlines())
    entries = []
    for line in (output / "register.txt").read_text().splitlines():
        name, first, final = line.split("|")
        first, final = datetime.fromisoformat(first), datetime.fromisoformat(final)
        raster = (imports[name] if imports.get(name, "").startswith("/vsi") else Path(imports[name])) \
            if name in imports else output / f"{name}.tif"
        if isinstance(raster, Path) and name in imports and not raster.is_absolute():
            raster = output / raster
        for interval in range(5, int((final - first).total_seconds() // 60) + 1, 5):
            end = (first + timedelta(minutes=interval)).replace(tzinfo=timezone.utc)
            entries.append((end.isoformat(), raster, 1 / 12))
    publish_layer(output / "run_rain", entries, "Rainfall used by this run", "mm / 5 min",
                  "Exact model forcing in the submitted recipe, expressed as interval depth.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--case", default=DEFAULT_CASE, help="hydraulic case, e.g. station_108")
    options = parser.parse_args()
    if options.output:
        publish_output(options.output)
        output = options.output.resolve()
        if output.parent.parent.name == "jobs" and (output.parent / "status.json").is_file():
            from analysis.run_control.display_layers import publish
            try:
                publish(output.parents[2], output.parent.name)
            except (OSError, ValueError) as error:
                print(f"Display layers unavailable: {error}", flush=True)
    else:
        print(publish_inputs(options.data.resolve(), options.case))
