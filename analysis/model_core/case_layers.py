"""Case rasters as plain arrays next to the GeoTIFFs, readable without GDAL.

A hydraulic case directory (derived/itzi/<case>/) holds GeoTIFFs for GRASS/Itzi. prepare.py also
writes the same rasters to <case>/layers/<name>.f32.gz (little-endian float32, row 0 = north,
NODATA = -9999) with <case>/layers/grid.json, so LISFLOOD-FP, the event-rainfall builder and the
resolution study can use any case at any cell size without GDAL or the web publication.
"""

import gzip
import json
from pathlib import Path

import numpy as np

NODATA = -9999.0
NAMES = ("elevation", "mask", "manning", "boundary")


def write_layers(case: Path, grid, arrays):
    """grid: dict with west, south, east, north, step, epsg; arrays: name -> 2D array (rows north->south)."""
    folder = case / "layers"
    folder.mkdir(parents=True, exist_ok=True)
    height = int(round((grid["north"] - grid["south"]) / grid["step"]))
    width = int(round((grid["east"] - grid["west"]) / grid["step"]))
    for name, values in arrays.items():
        values = np.asarray(values, dtype="<f4")
        if values.shape != (height, width):
            raise ValueError(f"{name}: shape {values.shape} does not match the grid {(height, width)}")
        with gzip.open(folder / f"{name}.f32.gz", "wb", compresslevel=3) as f:
            f.write(values.tobytes())
    (folder / "grid.json").write_text(json.dumps({**grid, "width": width, "height": height,
                                                  "nodata": NODATA, "layers": sorted(arrays)}, indent=1))


def has_layers(case: Path):
    return (case / "layers" / "grid.json").is_file()


def read_layer(case: Path, name):
    """Array with NaN for NODATA."""
    grid = json.loads((case / "layers" / "grid.json").read_text())
    with gzip.open(case / "layers" / f"{name}.f32.gz", "rb") as f:
        values = np.frombuffer(f.read(), "<f4").reshape(grid["height"], grid["width"]).astype(float)
    return np.where(values == NODATA, np.nan, values)
