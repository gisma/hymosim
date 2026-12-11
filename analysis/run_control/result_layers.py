"""Time-indexed result layers of a model run, written without GDAL.

Every layer is a folder <result>/<name>/ with frames 000.f32.gz, 001.f32.gz, ... (little-endian
float32 on the case grid, row 0 = north, NODATA -9999) and layer.json (title, unit, detail,
times, range), the format of the published case layers that the web pages read.

Layers written for runs:
    water_depth   water depth (m) at each output time
    flow_east     volumetric flow (m3/s) across the east edge of each cell, positive eastward
    flow_south    volumetric flow (m3/s) across the south edge of each cell, positive southward

Itzi 26.6 writes qx and qy as qe_new * dy and qs_new * dx (report.py), i.e. east and south edge
flows in m3/s, positive east and south. LISFLOOD-FP 8.0.3 with `qoutput` writes .Qx grids with
ncols + 1 face columns and .Qy grids with nrows + 1 face rows in m3/s, positive east and south
(checked 30 Nov 2026 on a closed test basin: the inflow across the outlet cell's faces matched
the Qout column of the .mass file). The cell throughflow max(inflow, outflow) is the discharge
of a channel one cell wide.
"""

import gzip
import json
from pathlib import Path

import numpy as np

NODATA = -9999.0


def read_ascii(path):
    with open(path, encoding="ascii") as handle:
        header = {}
        for _ in range(6):
            key, value = handle.readline().split()
            header[key.lower()] = float(value)
        values = np.loadtxt(handle, ndmin=2)
    return np.where(values == header.get("nodata_value", NODATA), np.nan, values)


def write_layer(folder, frames, title, unit, detail):
    """frames: iterable of (ISO time, 2D array with NaN for no data)."""
    folder.mkdir(parents=True, exist_ok=True)
    times, low, high = [], np.inf, -np.inf
    for i, (time, values) in enumerate(frames):
        valid = np.isfinite(values)
        if valid.any():
            low, high = min(low, float(values[valid].min())), max(high, float(values[valid].max()))
        with gzip.open(folder / f"{i:03d}.f32.gz", "wb", compresslevel=3) as handle:
            handle.write(np.where(valid, values, NODATA).astype("<f4").tobytes())
        times.append(time)
    if not times:
        raise ValueError(f"No frames for {title}")
    (folder / "layer.json").write_text(json.dumps({
        "title": title, "unit": unit, "detail": detail, "times": times,
        "range": [low, high] if np.isfinite(low) else [0, 1]}, indent=1), encoding="utf-8")


def lisflood_layers(results, output, start, saveint_s, shape):
    """Publish LISFLOOD-FP res-NNNN.wd/.Qx/.Qy grids; returns the layer names written."""
    from datetime import timedelta
    rows, cols = shape
    written = []
    def frames(suffix, convert):
        for path in sorted(Path(results).glob(f"res-[0-9][0-9][0-9][0-9].{suffix}")):
            index = int(path.stem.split("-")[1])
            time = (start + timedelta(seconds=index * saveint_s)).isoformat() + "+00:00"
            yield time, convert(read_ascii(path))
    if any(Path(results).glob("res-*.wd")):
        write_layer(output / "water_depth", frames("wd", lambda a: a[:rows, :cols]), "Simulated water depth", "m",
                    "LISFLOOD-FP water depth at the output time (written in whole millimetres).")
        written.append("water_depth")
    if any(Path(results).glob("res-*.Qx")):
        write_layer(output / "flow_east", frames("Qx", lambda a: a[:rows, 1:cols + 1]), "Flow across the east cell edge",
                    "m3/s", "LISFLOOD-FP Qx at the output time, positive eastward.")
        write_layer(output / "flow_south", frames("Qy", lambda a: a[1:rows + 1, :cols]), "Flow across the south cell edge",
                    "m3/s", "LISFLOOD-FP Qy at the output time, positive southward.")
        written += ["flow_east", "flow_south"]
    return written


def throughflow(east, south):
    """Cell discharge max(inflow, outflow) in m3/s from east- and south-edge flows (NaN = 0)."""
    e, s = np.nan_to_num(east), np.nan_to_num(south)
    west = np.zeros_like(e)
    west[:, 1:] = e[:, :-1]
    north = np.zeros_like(s)
    north[1:, :] = s[:-1, :]
    inflow = np.maximum(west, 0) + np.maximum(-e, 0) + np.maximum(north, 0) + np.maximum(-s, 0)
    outflow = np.maximum(e, 0) + np.maximum(-west, 0) + np.maximum(s, 0) + np.maximum(-north, 0)
    return np.maximum(inflow, outflow)
