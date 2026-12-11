"""Resolve a validated pilot recipe into local GRASS input and timing files."""

import csv
import json
from datetime import datetime, timedelta
from pathlib import Path


def table(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def spatial_rain(case, work, imports, records):
    """Apply the shared Green-Ampt calculation to the selected rainfall window."""
    import gzip
    import numpy as np
    from osgeo import gdal
    from analysis.data_acquisition.precipitation.event_fields import CaseGrid
    from analysis.model_core.build_domain import Grid, write_raster
    from analysis.modelling.forcing import green_ampt

    data = case.parents[2]
    grid = CaseGrid(data, case.name)
    geometry = Grid(grid.west, grid.south, grid.west + grid.width * grid.step, grid.north, grid.step)
    parameters = green_ampt.parameters(data, case.name, grid)
    green_ampt.write_layers(work / "infiltration", grid, parameters[:3], parameters[3])
    forcing = work / "effective_rain"
    forcing.mkdir()
    cumulative = np.zeros(len(grid.x))
    expected, gross = 0.0, 0.0
    prepared = []
    for index, (name, path) in enumerate(imports):
        source = gdal.Open("/vsigzip/" + str(path) if path.suffix == ".gz" else str(path))
        if (source is None or (source.RasterYSize, source.RasterXSize) != grid.mask.shape
                or not np.allclose(source.GetGeoTransform(), geometry.transform, rtol=0, atol=1e-6)):
            raise ValueError(f"Rainfall raster does not match the hydraulic case grid: {path.name}")
        rates = source.ReadAsArray()[grid.mask].astype(float)
        if (rates == source.GetRasterBand(1).GetNoDataValue()).any():
            raise ValueError(f"Rainfall raster has missing active cells: {path.name}")
        depth = rates / 12
        effective, cumulative = green_ampt.effective_rain(depth, cumulative, *parameters[:3])
        target = Path("effective_rain") / f"{name}.tif"
        write_raster(work / target, geometry, grid.full(effective * 12))
        with gzip.open(forcing / f"{index:03d}.f32.gz", "wb", compresslevel=3) as stream:
            stream.write(grid.full(effective).astype("<f4").tobytes())
        prepared.append((name, target))
        gross += float(depth.sum()) * grid.cell_area / 1000
        expected += float(effective.sum()) * grid.cell_area / 1000
    (forcing / "layer.json").write_text(json.dumps({
        "times": [end.isoformat() + "+00:00" for _, _, end in records], "unit": "mm / 5 min",
    }))
    (work / "rainfall_partition.json").write_text(json.dumps({
        "gross_rain_m3": gross, "effective_rain_m3": expected, "infiltrated_m3": gross - expected,
    }))
    return prepared, expected


def define_input(case, viewer, work, configuration, manifest):
    source = configuration["source"]
    records = []
    imports = []
    constants = []   # (map, rate mm/h): catchment-mean forcing, created and exported by run_grass.sh
    if source == "synthetic":
        start = datetime(2000, 1, 1)
        pulse_end = start + timedelta(minutes=configuration["rain_minutes"])
        end = pulse_end + timedelta(minutes=configuration["dry_minutes"])
        records.append(("rain_pulse", start, pulse_end))
        if end > pulse_end:
            records.append(("rain_zero", pulse_end, end))
        grid = manifest["grid"]
        expected = (configuration["intensity"] * configuration["rain_minutes"] / 60 *
                    manifest["active_cells"] * grid["step"] ** 2 / 1000)
    else:
        if source == "event":
            root = case.parents[2] / "derived/events" / case.name / configuration["event_product"]
        else:
            root = case / "event" if source == "radar" else viewer / "station_inputs"
        product = root / "product.json"
        derived = json.loads(product.read_text()).get("infiltration", {}).get("method") if product.is_file() else None
        if derived == "green_ampt":
            if configuration.get("infiltration_method") != "green_ampt" or configuration["infiltration"] != 0:
                raise ValueError("Green-Ampt effective rainfall must not receive a second infiltration loss.")
        apply_spatial = derived != "green_ampt" and configuration.get("infiltration_method") == "green_ampt"
        if apply_spatial and configuration["rain_pattern"] != "field":
            raise ValueError("Spatial Green-Ampt requires a rainfall field per cell.")
        rows = table(root / "intervals.csv")
        first = configuration["event_start"]
        selected = rows[first:first + configuration["event_steps"]]
        if len(selected) != configuration["event_steps"]:
            raise ValueError("The chosen rainfall window is unavailable")
        expected = 0.
        uniform = configuration.get("rain_pattern") == "catchment_mean"
        area = manifest["active_cells"] * manifest["grid"]["step"] ** 2
        for i, row in enumerate(selected):
            stop = datetime.fromisoformat(row["end_utc"]).replace(tzinfo=None)
            name = f"rain_{i:03d}"
            records.append((name, stop - timedelta(minutes=5), stop))
            volume = float(row[{"radar": "model_m3", "stations": "native_m3", "event": "volume_m3"}[source]])
            expected += volume
            if uniform:   # same rate as the LISFLOOD-FP adapter: volume / area per 5 min, in mm/h
                constants.append((name, volume / area * 1000 * 12))
            else:
                filename = row["map"] + ".tif" if source == "radar" else row["file"]
                imports.append((name, root / filename))
        start, end = records[0][1], records[-1][2]
    if any(not path.is_file() for _, path in imports):
        raise FileNotFoundError("A prepared rainfall raster is missing")
    if source != "synthetic" and apply_spatial:
        imports, expected = spatial_rain(case, work, imports, records)
    # Event products store gzip-compressed ESRI ASCII rates; GDAL reads them through /vsigzip/.
    (work / "imports.txt").write_text("".join(
        f"{map_id}|{'/vsigzip/' + str(path) if path.suffix == '.gz' else path}\n" for map_id, path in imports))
    (work / "constants.txt").write_text("".join(f"{name}|{rate:.9g}\n" for name, rate in constants))
    (work / "register.txt").write_text("".join(
        f"{name}|{start_at:%Y-%m-%d %H:%M:%S}|{stop_at:%Y-%m-%d %H:%M:%S}\n"
        for name, start_at, stop_at in records))
    infiltration = "infiltration = infiltration_rate\n" if configuration["infiltration"] else ""
    boundary_value = "bcval = boundary_value\n" if (case / "boundary_value.tif").is_file() else ""
    (work / "itzi.ini").write_text(
        f"""[time]
start_time = {start:%Y-%m-%d %H:%M}
end_time = {end:%Y-%m-%d %H:%M}
record_step = 00:05:00

[input]
dem = elevation
friction = manning
water_depth = initial_depth
bctype = boundary
{boundary_value}rain = precipitation
{infiltration}
[output]
prefix = pilot
values = water_depth,water_surface_elevation,qx,qy,mean_boundary_flow

[statistics]
stats_file = water_balance.csv

[options]
cfl = 0.4
dtmax = {configuration["dtmax"]}
"""
    )
    return expected, start, end
