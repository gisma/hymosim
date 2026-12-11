"""Export the time-indexed result layers of a run as one CF-1.8 NetCDF file.

    python3 -m analysis.run_control.export_netcdf --data <data> --output <data>/jobs/<id>/result

Writes <result>/results.nc with the variables water_depth (m), flow_east and flow_south (m3/s,
edge flows positive east and south), discharge (m3/s, cell throughflow) and rainfall (mm per
5 min, the forcing of the run) where the layers exist, on the case grid in EPSG:25832 with
5-minute output times. zlib-compressed; zero-flow cells cost little space.
"""

import argparse
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path

import netCDF4
import numpy as np

from analysis.run_control.result_layers import NODATA, throughflow
from spec import cases

LAYERS = {
    "water_depth": ("water_depth", "m", None, "water depth above ground"),
    "flow_east": ("flow_east", "m3 s-1", None, "volumetric flow across the east cell edge, positive eastward"),
    "flow_south": ("flow_south", "m3 s-1", None, "volumetric flow across the south cell edge, positive southward"),
    "run_rain": ("rainfall", "mm", "lwe_thickness_of_precipitation_amount", "rainfall depth per 5 min used by the run"),
}


def frames(folder, shape):
    meta = json.loads((folder / "layer.json").read_text(encoding="utf-8"))
    for i, time in enumerate(meta["times"]):
        with gzip.open(folder / f"{i:03d}.f32.gz", "rb") as handle:
            values = np.frombuffer(handle.read(), "<f4").reshape(shape)
        yield datetime.fromisoformat(time).astimezone(timezone.utc), np.where(values == NODATA, np.nan, values)


def export(data, output):
    status = output.parent / "status.json"
    job = json.loads(status.read_text(encoding="utf-8")) if status.is_file() else {}
    case_id = job.get("case", cases.DEFAULT_CASE)
    grid = json.loads((cases.paths(data, case_id).case / "case.json").read_text(encoding="utf-8"))["grid"]
    rows = int(round((grid["north"] - grid["south"]) / grid["step"]))
    cols = int(round((grid["east"] - grid["west"]) / grid["step"]))
    present = [key for key in LAYERS if (output / key / "layer.json").is_file()]
    if not present:
        raise FileNotFoundError("The run has no result layers to export")
    target = output / "results.nc"
    temporary = target.with_suffix(".nc.partial")
    with netCDF4.Dataset(temporary, "w") as nc:
        nc.Conventions = "CF-1.8"
        nc.title = f"Burgwaldhydro run {job.get('id', output.parent.name)} ({case_id})"
        nc.source = json.dumps({"model": (job.get("settings") or {}).get("model"), "settings": job.get("settings")})
        nc.history = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} analysis/run_control/export_netcdf.py"
        nc.createDimension("x", cols)
        nc.createDimension("y", rows)
        for axis, start, step, size in (("x", grid["west"], grid["step"], cols), ("y", grid["north"], -grid["step"], rows)):
            v = nc.createVariable(axis, "f8", (axis,))
            v.standard_name, v.units = f"projection_{axis}_coordinate", "m"
            v[:] = start + step * (np.arange(size) + .5)
        crs = nc.createVariable("crs", "i4")
        crs.grid_mapping_name = "transverse_mercator"
        crs.epsg_code = f"EPSG:{grid.get('epsg', 25832)}"
        crs.longitude_of_central_meridian, crs.scale_factor_at_central_meridian = 9.0, 0.9996
        crs.false_easting, crs.false_northing, crs.latitude_of_projection_origin = 500000.0, 0.0, 0.0
        flows = {}
        for key in present:
            name, unit, standard, long_name = LAYERS[key]
            dim = f"time_{name}"
            nc.createDimension(dim, None)
            t = nc.createVariable(dim, "i8", (dim,))
            t.standard_name, t.units = "time", "seconds since 1970-01-01 00:00:00 UTC"
            v = nc.createVariable(name, "f4", (dim, "y", "x"), zlib=True, complevel=4, fill_value=np.float32(NODATA))
            v.units, v.long_name, v.grid_mapping = unit, long_name, "crs"
            if standard:
                v.standard_name = standard
            for i, (time, values) in enumerate(frames(output / key, (rows, cols))):
                t[i] = int(time.timestamp())
                v[i] = np.where(np.isfinite(values), values, NODATA)
                if key in ("flow_east", "flow_south"):
                    flows.setdefault(i, {})[key] = (time, values)
        if flows and all(len(f) == 2 for f in flows.values()):
            nc.createDimension("time_discharge", None)
            t = nc.createVariable("time_discharge", "i8", ("time_discharge",))
            t.standard_name, t.units = "time", "seconds since 1970-01-01 00:00:00 UTC"
            q = nc.createVariable("discharge", "f4", ("time_discharge", "y", "x"), zlib=True, complevel=4)
            q.units, q.grid_mapping = "m3 s-1", "crs"
            q.long_name = "cell throughflow max(inflow, outflow); the discharge of a channel one cell wide"
            for i in sorted(flows):
                t[i] = int(flows[i]["flow_east"][0].timestamp())
                q[i] = throughflow(flows[i]["flow_east"][1], flows[i]["flow_south"][1])
    temporary.replace(target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=cases.DATA)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(export(args.data.resolve(), args.output.resolve()))


if __name__ == "__main__":
    main()
