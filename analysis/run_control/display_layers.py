"""Prepare hourly rainfall and static whole-run partitions without changing the solver.

Gross ICON rainfall is reconstructed only from the retained, validated weather
adapter bundle tied to the product. No provider archive is read. Original
five-minute forcing and hydraulic results remain available for diagnosis.
"""

import argparse
import csv
from datetime import datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import numpy as np

from analysis.data_acquisition.precipitation.event_fields import CaseGrid, utm32_to_lonlat
from analysis.data_acquisition.precipitation import forecast_bundle, shared_weather
from analysis.modelling.forcing import green_ampt
from spec import cases
from spec.pilot_recipe import PRODUCT


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def utc(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Output timestamps must have a UTC reference.")
    return result.astimezone(timezone.utc)


def save_frame(root, index, grid, values):
    with gzip.open(root / f"{index:03d}.f32.gz", "wb", compresslevel=3) as stream:
        stream.write(grid.full(values).astype("<f4").tobytes())


def depths(root, index, grid):
    values = grid._frame(root / f"{index:03d}.f32.gz")[grid.mask].astype(float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Rainfall has missing or negative active cells.")
    return values


def hourly_groups(times, minutes=60):
    """Right-closed UTC clock hours; partial edge hours keep their actual bounds."""
    groups = []
    previous = None
    for i, text in enumerate(times):
        end = utc(text)
        if previous is not None and end - previous != timedelta(minutes=5):
            raise ValueError("Rainfall output must contain contiguous five-minute intervals.")
        inside = end - timedelta(microseconds=1)
        key = inside.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=(inside.hour * 60 + inside.minute) // minutes * minutes)
        if not groups or groups[-1][0] != key:
            groups.append((key, []))
        groups[-1][1].append(i)
        previous = end
    return [indices for _, indices in groups]


def ordinary_gross(root, rows, first, count, grid):
    """Read the product's prepared interval-depth frames, never its provider archive."""
    meta = read(root / "frames/layer.json")
    if meta["unit"] != "mm / 5 min":
        raise ValueError("Gross rainfall unit must be mm / 5 min.")
    for index in range(first, first + count):
        if utc(meta["times"][index]) != utc(rows[index]["end_utc"]):
            raise ValueError("Gross rainfall timing disagrees with product intervals.")
        yield utc(rows[index]["end_utc"]), depths(root / "frames", index, grid)


def gross_series(data, job, grid, times):
    settings = job["settings"]
    if settings.get("source") != "event":
        raise ValueError("Gross reconstruction requires a saved event product.")
    product_id = settings["event_product"]
    if not PRODUCT.fullmatch(product_id):
        raise ValueError("Invalid product identifier.")
    root = cases.paths(data, job["case"]).events / product_id
    product = read(root / "product.json")
    first, count = settings["event_start"], settings["event_steps"]
    if count != len(times):
        raise ValueError("Selected run window disagrees with saved rainfall output.")
    with (root / "intervals.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows[first:first + count]) != count:
        raise ValueError("Selected product window is incomplete.")
    if [utc(row["end_utc"]) for row in rows[first:first + count]] != [utc(t) for t in times]:
        raise ValueError("Run rainfall timing disagrees with the selected product.")
    if product.get("infiltration", {}).get("method") != "green_ampt":
        return ordinary_gross(root, rows, first, count, grid), root
    if product["source"] != "icon_forecast":
        raise ValueError("Gross rainfall for this effective product is not retained.")
    reference = product["forecast_reference_time_utc"]
    bundle = data / "derived/forecast-inputs" / utc(reference).strftime("%Y%m%dT%H%MZ")
    manifest = shared_weather.read_forecast_bundle(bundle, reference)
    if manifest != product["provenance"]["weather_bundle"]:
        raise ValueError("Retained adapter bundle differs from this run's product provenance.")
    lon, lat = utm32_to_lonlat(grid.x, grid.y)
    def selected():
        for i, pair in enumerate(forecast_bundle.series(bundle, lon, lat)):
            if first <= i < first + count:
                yield pair
            if i + 1 >= first + count:
                break
    return selected(), root


def publish(data, identifier):
    data = Path(data).resolve()
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise ValueError("Invalid job identifier.")
    folder = data / "jobs" / identifier
    job = read(folder / "status.json")
    output = folder / "result"
    net_meta = read(output / "run_rain/layer.json")
    if net_meta["unit"] != "mm / 5 min":
        raise ValueError("Model rainfall unit must be mm / 5 min.")
    times = net_meta["times"]
    groups = hourly_groups(times)
    aggregations = {minutes: hourly_groups(times, minutes) for minutes in (15, 30, 60, 1440)}
    suffixes = {15: "15min", 30: "30min", 60: "hourly", 1440: "24h"}
    grid = CaseGrid(data, job.get("case", cases.DEFAULT_CASE))
    green = job["settings"].get("infiltration_method") == "green_ampt"
    gross, product_root = gross_series(data, job, grid, times) if green else (None, None)
    # All stages are complete and validated before a visible layer is published.
    with TemporaryDirectory(prefix=".display-", dir=output) as temporary:
        stage = Path(temporary)
        keys = ["run_rain_" + suffix for suffix in suffixes.values()] + ["rain_effective_total"]
        if green:
            keys += ["rain_gross_" + suffix for suffix in suffixes.values()] + ["rain_gross_total", "infiltration_total"]
        for key in keys:
            (stage / key).mkdir()
        total_net = np.zeros(len(grid.x))
        total_gross = total_net.copy()
        total_loss = total_net.copy()
        parameter_root = output / "infiltration"
        if green and not (parameter_root / "layers.json").is_file():
            parameter_root = product_root / "infiltration"
        replay = None
        if green:
            parameter_meta = read(parameter_root / "layers.json")
            for name in ("width", "height", "west", "north", "step"):
                if parameter_meta["grid"][name] != getattr(grid, name):
                    raise ValueError("Saved infiltration parameters have a different grid.")
            params = []
            for name, unit in green_ampt.LAYER_UNITS.items():
                if parameter_meta["units"][name] != unit:
                    raise ValueError("Infiltration parameter unit mismatch.")
                params.append(grid._frame(parameter_root / (name + ".f32.gz"))[grid.mask].astype(float))
            if ((params[2] < 0) | (params[2] > 1)).any():
                raise ValueError("Impervious fraction is outside [0,1].")
            replay = np.zeros(len(grid.x))
            # Effective forecast products start their Green-Ampt state at cycle
            # start. Replay only a full cycle or a newly prepared selected window.
            can_replay = job["settings"]["event_start"] == 0 or (output / "infiltration/layers.json").is_file()
        max_rate, max_replay_error, below_capacity = 0., 0., True
        positions = {minutes: 0 for minutes in aggregations}
        net_sums = {minutes: total_net.copy() for minutes in aggregations}
        gross_sums = {minutes: total_net.copy() for minutes in aggregations}
        ranges = {key: [float("inf"), 0.] for key in keys if key not in ("rain_gross_total", "rain_effective_total", "infiltration_total")}
        for i in range(len(times)):
            net = depths(output / "run_rain", i, grid)
            total_net += net
            if green:
                end, raw = next(gross)
                if utc(end.isoformat()) != utc(times[i]) or not np.isfinite(raw).all() or (raw < 0).any():
                    raise ValueError("Gross input has invalid timing or values.")
                loss = raw - net
                if (loss < -1e-5).any():
                    raise ValueError("Effective rainfall exceeds gross rainfall.")
                total_loss += np.maximum(0, loss)
                total_gross += raw
                max_rate = max(max_rate, float(raw.max()) * 12)
                pervious = params[0] > 0
                below_capacity &= bool(np.all(raw[pervious] * 12 <= params[0][pervious] + 1e-6))
                if can_replay:
                    effective, replay = green_ampt.effective_rain(raw, replay, *params)
                    max_replay_error = max(max_replay_error, float(np.max(np.abs(effective-net))))
            for minutes, intervals in aggregations.items():
                net_sums[minutes] += net
                if green:
                    gross_sums[minutes] += raw
                position = positions[minutes]
                if i == intervals[position][-1]:
                    suffix = suffixes[minutes]
                    for prefix, values in (("run_rain_", net_sums[minutes]), ("rain_gross_", gross_sums[minutes])):
                        name = prefix + suffix
                        if name in ranges:
                            ranges[name][0] = min(ranges[name][0], float(values.min()))
                            ranges[name][1] = max(ranges[name][1], float(values.max()))
                    save_frame(stage / ("run_rain_" + suffix), position, grid, net_sums[minutes])
                    if green:
                        save_frame(stage / ("rain_gross_" + suffix), position, grid, gross_sums[minutes])
                    positions[minutes] += 1
                    net_sums[minutes].fill(0)
                    gross_sums[minutes].fill(0)
        start = (utc(times[0]) - timedelta(minutes=5)).isoformat()
        shared = {"grid": {key: getattr(grid, key) for key in ("width", "height", "west", "north", "step")},
                  "start_utc": start, "end_utc": times[-1], "run": identifier,
                  "product": job["settings"].get("event_product"), "quantity_type": "model_derived"}
        total_values = {"rain_effective_total": total_net}
        if green:
            total_values.update(rain_gross_total=total_gross, infiltration_total=total_loss)
            expected = read(output / "summary.json").get("rainfall_partition", {}).get("infiltrated_m3")
            volume = float(total_loss.sum() * grid.cell_area / 1000)
            if expected is not None and abs(volume-expected) > max(.01, abs(expected)*1e-6):
                raise ValueError("Reconstructed infiltration volume disagrees with run summary.")
            if can_replay and max_replay_error > 1e-5:
                raise ValueError("Saved effective rainfall does not reproduce from saved parameters.")
            audit = {**shared, "gross_rain_m3": float(total_gross.sum()*grid.cell_area/1000),
                     "effective_rain_m3": float(total_net.sum()*grid.cell_area/1000), "infiltrated_m3": volume,
                     "gross_depth_range_mm": [float(total_gross.min()), float(total_gross.max())],
                     "max_five_minute_equivalent_intensity_mm_h": max_rate,
                     "rain_below_positive_conductivity_everywhere": below_capacity,
                     "conductivity_range_mm_h": [float(params[0].min()), float(params[0].max())],
                     "zero_conductivity_cells": int((params[0] == 0).sum()), "active_cells": len(grid.x),
                     "replay_checked": can_replay, "max_replay_difference_mm": max_replay_error if can_replay else None,
                     "limitation": "Reproduction checks arithmetic and saved inputs, not physical calibration or initial soil moisture."}
            (stage / "rainfall_partition_audit.json").write_text(json.dumps(audit, indent=2, allow_nan=False))
        for key in keys:
            suffix = next((name for name in suffixes.values() if key.endswith("_" + name)), None)
            if suffix:
                minutes = next(value for value, name in suffixes.items() if name == suffix)
                layer_bounds = [[(utc(times[group[0]]) - timedelta(minutes=5)).isoformat(), times[group[-1]]]
                                for group in aggregations[minutes]]
                meta = {**shared, "unit": "mm / interval", "aggregation": "UTC clock-interval sum; partial edge intervals",
                        "interval_minutes": minutes,
                        "times": [pair[1] for pair in layer_bounds], "bounds": layer_bounds, "range": ranges[key]}
            else:
                values = total_values[key]
                save_frame(stage / key, 0, grid, values)
                meta = {**shared, "unit": "mm", "aggregation": "sum over selected run window",
                        "times": [times[-1]], "range": [float(values.min()), float(values.max())]}
            (stage / key / "layer.json").write_text(json.dumps(meta, indent=2, allow_nan=False))
        # Idempotent publication; completed layers are immutable for this job.
        for key in keys:
            target = output / key
            if not target.exists():
                (stage / key).rename(target)
            else:
                # Metadata may gain a display range without replacing frames.
                (stage / key / "layer.json").replace(target / "layer.json")
        if green:
            (stage / "rainfall_partition_audit.json").replace(output / "rainfall_partition_audit.json")
    return {"run": identifier, "hourly_intervals": len(groups), "layers": keys}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    print(json.dumps(publish(args.data, args.run)))
