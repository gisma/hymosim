"""Audit published rainfall and the forcing archived with each Itzi run."""

import argparse
import csv
from datetime import datetime, timedelta
import gzip
import json
from math import fsum, hypot, isfinite
from pathlib import Path

import numpy as np
from osgeo import osr

from analysis.data_acquisition.precipitation import shared_weather
from analysis.model_core.build_domain import DATA, NODATA, reference
from analysis.run_control.time_layers import YEAR, csv_rows, stamp
from analysis.modelling.dynamic.itzi.outlet import outlet_cell
from spec import cases
from spec.cases import DEFAULT_CASE
from spec.job_protocol import store

STEP = timedelta(minutes=5)
DEPTH_TOLERANCE = 1e-6
VOLUME_TOLERANCE = 0.01


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def frame(root, index, grid):
    with gzip.open(root / f"{index:03d}.f32.gz", "rb") as handle:
        return np.frombuffer(handle.read(), dtype="<f4").reshape(grid["height"], grid["width"])


def intervals(times):
    ends = [datetime.fromisoformat(time) for time in times]
    return [(end - STEP, end) for end in ends]


def contiguous(times):
    return bool(times) and all(previous == start for (_, previous), (start, _) in zip(times, times[1:]))


def station_observations(data, times):
    legacy = data / "observations/dwd_stations_5min" / YEAR
    start = datetime.fromisoformat(times[0]) - STEP
    end = datetime.fromisoformat(times[-1])
    with shared_weather.station_files(legacy, start, end) as folder:
        return _station_observations(folder, times)


def _station_observations(folder, times):
    projection = osr.CoordinateTransformation(reference(4326), reference(25832))
    metadata = csv_rows(folder / "stations.csv")
    sites = {
        row["station_id"]: {
            "name": row["station"],
            "coordinates": projection.TransformPoint(float(row["longitude"]), float(row["latitude"]))[:2],
        }
        for row in metadata
    }
    observations = {time.replace("+00:00", "Z"): {} for time in times}
    with gzip.open(folder / "precipitation.csv.gz", "rt", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            values = observations.get(row["interval_end"])
            if values is not None and row["station_id"] in sites and row["precipitation_mm"]:
                depth = float(row["precipitation_mm"])
                if isfinite(depth) and depth >= 0:
                    values[row["station_id"]] = (depth, row["source_file"], row["quality_flag"])
    return {"sites": sites, "observations": {stamp(key): value for key, value in observations.items()}}


def station_reference(data, grid, mask, station_data, case_id=DEFAULT_CASE):
    sites = station_data["sites"]
    observations = station_data["observations"]
    cells = np.argwhere(mask)
    samples = cells[np.unique(np.linspace(0, len(cells) - 1, 24, dtype=int))]
    case = read_json(cases.paths(data, case_id).case / "case.json")
    outlet = outlet_cell(case)
    samples = np.array([outlet, *(tuple(cell) for cell in samples if tuple(cell) != outlet)])
    coordinates = {key: tuple(site["coordinates"]) for key, site in sites.items()}
    distances = []
    for row, column in samples:
        x = grid["west"] + (column + .5) * grid["step"]
        y = grid["north"] - (row + .5) * grid["step"]
        distances.append(sorted((hypot(east - x, north - y), key) for key, (east, north) in coordinates.items()))
    for values in observations.values():
        expected = []
        example = []
        for index, ordered in enumerate(distances):
            nearest = [(d, key) for d, key in ordered if d < 50_000 and key in values][:4]
            if len(nearest) != 4:
                raise ValueError("Station interpolation reference has fewer than four neighbours")
            raw_weights = [max(d, 1.) ** -2 for d, _ in nearest]
            total = fsum(raw_weights)
            weights = [value / total for value in raw_weights]
            expected.append(fsum(weight * values[key][0] for weight, (_, key) in zip(weights, nearest)))
            if index == 0:
                for weight, (distance, key) in zip(weights, nearest):
                    depth, archive, flag = values[key]
                    example.append({"id": key, "name": sites[key]["name"], "distance_m": distance,
                                    "depth_mm": depth, "weight": weight, "archive": archive, "quality_flag": flag})
        yield samples, expected, example


def check_event(data, viewer, station_data, case_id=DEFAULT_CASE):
    grid = read_json(viewer / "grid.json")
    mask = frame(viewer / "mask", 0, grid) > 0
    radar_rows = csv_rows(cases.paths(data, case_id).case / "event/intervals.csv")
    station_rows = csv_rows(viewer / "station_inputs/intervals.csv")
    report = {}
    for key, rows, volume in (("radar", radar_rows, "model_m3"), ("stations", station_rows, "native_m3")):
        root = viewer / key
        times = read_json(root / "layer.json")["times"]
        windows = intervals(times)
        if times != [stamp(row["end_utc"]) for row in rows] or not contiguous(windows):
            raise ValueError(f"Unexpected time axis for {key}")
        if key == "radar" and any(start.isoformat() != stamp(row["start_utc"]) for (start, _), row in zip(windows, rows)):
            raise ValueError("Radar intervals do not start five minutes before their timestamps")
        references = (station_reference(data, grid, mask, station_data, case_id) if key == "stations"
                      else iter([None] * len(times)))
        invalid, max_volume_error, max_sample_error, samples_checked = 0, 0., 0., 0
        details = []
        for index, (row, reference_values) in enumerate(zip(rows, references)):
            raster = frame(root, index, grid)
            depths = raster[mask]
            valid = np.isfinite(depths) & (depths >= 0)
            invalid += int((~valid).sum())
            observed = float(depths[valid].sum(dtype=np.float64) * grid["step"] ** 2 / 1000)
            expected = float(row[volume])
            volume_error = observed - expected
            max_volume_error = max(max_volume_error, abs(volume_error))
            detail = {"end": times[index], "volume_m3": observed}
            if reference_values is not None:
                cells, expected_depths, neighbours = reference_values
                actual = raster[cells[:, 0], cells[:, 1]]
                sample_error = float(np.max(np.abs(actual - expected_depths))) if np.isfinite(actual).all() else None
                if sample_error is not None:
                    max_sample_error = max(max_sample_error, sample_error)
                samples_checked += len(cells)
                detail.update(stations_available=int(row["stations_available"]), max_sample_error_mm=sample_error,
                              outlet={"neighbours": neighbours, "expected_mm": expected_depths[0],
                                      "published_mm": float(actual[0]) if np.isfinite(actual[0]) else None})
            else:
                detail.update(remapping_difference_m3=expected - float(row["native_m3"]),
                              archive=row["archive"], member=row["member"])
            details.append(detail)
        report[key] = {
            "passed": invalid == 0 and max_volume_error <= VOLUME_TOLERANCE and max_sample_error <= DEPTH_TOLERANCE,
            "interval_count": len(times), "active_cells": int(mask.sum()), "invalid_cell_steps": invalid,
            "max_volume_error_m3": max_volume_error, "volume_tolerance_m3": VOLUME_TOLERANCE,
            "max_sample_error_mm": max_sample_error if samples_checked else None,
            "depth_tolerance_mm": DEPTH_TOLERANCE, "station_samples_checked": samples_checked,
            "intervals": details,
        }
    if [row["end"] for row in report["radar"]["intervals"]] != [row["end"] for row in report["stations"]["intervals"]]:
        raise ValueError("Radar and station rainfall use different intervals")
    return report


def check_run(viewer, output):
    grid = read_json(viewer / "grid.json")
    mask = frame(viewer / "mask", 0, grid) > 0
    summary = read_json(output / "summary.json")
    source = summary["settings"]["source"]
    root = output / "run_rain"
    times = read_json(root / "layer.json")["times"]
    windows = intervals(times)
    expected_start = stamp(summary["start_utc"])
    expected_end = stamp(summary["end_utc"])
    time_match = (contiguous(windows) and windows[0][0].isoformat() == expected_start
                  and windows[-1][1].isoformat() == expected_end)
    result = {"source": source, "interval_count": len(times), "time_match": time_match,
              "active_cells": int(mask.sum()), "compared_cell_steps": 0, "different_cell_steps": 0,
              "max_difference_mm": None, "bad_cell_steps": 0}
    tolerance = 0.0
    selected_first = summary["settings"].get("event_start", 0)
    if source == "event":
        # Event products store rates with 7 significant digits; compare within that precision.
        reference_root = viewer.parents[2] / "derived/events" / viewer.name / summary["settings"]["event_product"] / "frames"
        tolerance = 1e-5
        prepared = output / "effective_rain"
        if (prepared / "layer.json").is_file():
            reference_root = prepared
            selected_first = 0
    if source in ("radar", "stations", "event"):
        if source != "event":
            reference_root = viewer / source
        reference_times = read_json(reference_root / "layer.json")["times"]
        first = selected_first
        count = summary["settings"]["event_steps"]
        result["time_match"] = time_match and times == reference_times[first:first + count] and len(times) == count
        reference_indices = {time: index for index, time in enumerate(reference_times)}
        result["max_difference_mm"] = 0.
    for index, time in enumerate(times):
        actual = frame(root, index, grid)[mask]
        valid = np.isfinite(actual) & (actual >= 0) & (actual != NODATA)
        result["bad_cell_steps"] += int((~valid).sum())
        if source in ("radar", "stations", "event") and time in reference_indices:
            expected = frame(reference_root, reference_indices[time], grid)[mask]
            if summary["settings"].get("rain_pattern") == "catchment_mean":
                expected = np.full_like(expected, float(np.mean(expected[np.isfinite(expected)])))
            common = valid & np.isfinite(expected) & (expected >= 0)
            result["compared_cell_steps"] += actual.size
            result["different_cell_steps"] += int((~common | (np.abs(actual - expected) > tolerance * np.maximum(1, np.abs(expected)))).sum())
            if common.any():
                result["max_difference_mm"] = max(result["max_difference_mm"], float(np.abs(actual[common] - expected[common]).max()))
    rows = csv_rows(output / "water_balance.csv")
    result["infiltration_m3"] = -fsum(float(row["infiltration_volume"]) for row in rows)
    result["passed"] = result["time_match"] and not result["bad_cell_steps"] and not result["different_cell_steps"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--case", default=DEFAULT_CASE, help="hydraulic case, e.g. station_108")
    parser.add_argument("--output", type=Path, help="Audit a single prepared run")
    args = parser.parse_args()
    data = args.data.resolve()
    if args.output:
        status = args.output.parent / "status.json"
        case_id = read_json(status).get("case", args.case) if status.is_file() else args.case
        store(args.output / "rainfall_check.json", check_run(cases.paths(data, case_id).viewer, args.output))
    else:
        where = cases.paths(data, args.case)
        viewer = where.viewer
        times = read_json(viewer / "stations/layer.json")["times"]
        station_data = station_observations(data, times)
        store(viewer / "rainfall_checks.json", check_event(data, viewer, station_data, args.case))
        store(viewer / "station_sources.json", station_data)
        outputs = [where.case / "viewer_example"]
        for status in sorted((data / "jobs").glob("*/status.json")):
            if read_json(status).get("case", DEFAULT_CASE) == args.case:
                outputs.append(status.parent / "result")
        for output in outputs:
            if (output / "run_rain/layer.json").is_file():
                store(output / "rainfall_check.json", check_run(viewer, output))


if __name__ == "__main__":
    main()
