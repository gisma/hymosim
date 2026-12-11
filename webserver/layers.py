"""Serve prepared raster frames and read one cell through their time axis."""

import gzip
import json
from math import isfinite
import re
import struct

from spec import cases
from spec.cases import DEFAULT_CASE
from spec.pilot_recipe import PRODUCT

FIXED = ("radar", "stations", "elevation", "manning", "boundary", "mask")
DYNAMIC = ("water_depth", "run_rain", "flow_east", "flow_south")
DISPLAY = ("run_rain_hourly", "run_rain_15min", "rain_gross_hourly", "rain_gross_15min",
           "run_rain_30min", "run_rain_24h", "rain_gross_30min", "rain_gross_24h",
           "rain_effective_total", "rain_gross_total", "infiltration_total")
INFILTRATION = {"saturated_conductivity": "mm/h", "suction_deficit": "mm",
                "impervious_fraction": "fraction"}


def job_case(data, identifier):
    """Case of a queued run (runs from before several catchments existed belong to station 101)."""
    path = data / "jobs" / identifier / "status.json"
    return cases.check_case(json.loads(path.read_text(encoding="utf-8")).get("case", DEFAULT_CASE))


def run_case(data, run, requested=DEFAULT_CASE):
    """The case a run belongs to: from the job record, or the requested case for the reference run."""
    if re.fullmatch(r"[a-f0-9]{32}", run):
        return job_case(data, run)
    return cases.check_case(requested)


def model_result(data, identifier, case=DEFAULT_CASE):
    if identifier == "reference":
        return cases.paths(data, case).case / "viewer_example"
    if re.fullmatch(r"[a-f0-9]{32}", identifier):
        return data / "jobs" / identifier / "result"
    raise ValueError("Unknown run identifier")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def infiltration_layers(data, run, case, settings, grid):
    if not re.fullmatch(r"[a-f0-9]{32}", run) or settings.get("infiltration_method") != "green_ampt":
        return None, None
    root = model_result(data, run, case) / "infiltration"
    if not (root / "layers.json").is_file():
        product = settings.get("event_product")
        if not isinstance(product, str) or not PRODUCT.fullmatch(product):
            return None, None
        root = cases.paths(data, case).events / product / "infiltration"
    return root, infiltration_metadata(data, root, grid)


def infiltration_metadata(data, root, grid):
    """Read saved display parameters only; analysis owns their calculation."""
    if not (root / "layers.json").resolve().is_relative_to(data.resolve()):
        raise ValueError("Infiltration layers are outside the workspace.")
    try:
        metadata = read_json(root / "layers.json")
    except FileNotFoundError:
        return None
    if any(metadata["grid"].get(key) != grid[key] for key in ("width", "height", "west", "north", "step")):
        raise ValueError("Infiltration layers do not match the model grid.")
    units = {key: unit for key, unit in INFILTRATION.items()
             if metadata["units"].get(key) == unit and (root / (key + ".f32.gz")).is_file()}
    if not units:
        return None
    parameters = metadata["parameters"]
    keys = ("soil", "land_cover", "initial_moisture", "soil_texture_proxies", "soil_extrapolated_cells",
            "saturated_organic_water_cells", "assumptions", "parameter_source")
    return {"layers": list(units), "units": units,
            "parameters": {key: parameters[key] for key in keys if key in parameters}}


def infiltration_preview(data, case, product=None, *, exact=False):
    """Find saved product parameters on this case's current hydraulic grid."""
    where = cases.paths(data, case)
    grid = read_json(where.viewer / "grid.json")
    if product is not None and not PRODUCT.fullmatch(product):
        raise ValueError("Unknown event product")
    candidates = [where.events / product / "infiltration"] if product else []
    if not exact:
        saved = sorted(where.events.glob("*/*/infiltration/layers.json"),
                       key=lambda path: path.stat().st_mtime_ns, reverse=True)
        candidates.extend(path.parent for path in saved if path.parent not in candidates)
    for root in candidates:
        identifier = root.parent.relative_to(where.events).as_posix()
        if not PRODUCT.fullmatch(identifier):
            continue
        info = infiltration_metadata(data, root, grid)
        if info:
            return root, {**info, "grid": grid, "product": identifier}
    return None, None


def infiltration_frame(data, root, key, grid):
    path = root / (key + ".f32.gz")
    if not path.resolve().is_relative_to(data.resolve()):
        raise ValueError("Infiltration frame is outside the workspace.")
    size = grid["width"] * grid["height"] * 4
    with gzip.open(path, "rb") as stream:
        payload = stream.read(size + 1)
    if len(payload) != size:
        raise ValueError("Infiltration frame does not match the model grid.")
    return gzip.compress(payload, compresslevel=3, mtime=0)


def catalog(data, run, case=DEFAULT_CASE):
    base = cases.paths(data, case).viewer
    additions = model_result(data, run, case)
    layers = {}
    for key in FIXED + DYNAMIC + DISPLAY:
        root = base if key in FIXED else additions
        path = root / key / "layer.json"
        if path.is_file():
            layers[key] = read_json(path)
    grid = read_json(base / "grid.json")
    infiltration = None
    if re.fullmatch(r"[a-f0-9]{32}", run):
        status = read_json(data / "jobs" / run / "status.json")
        _, infiltration = infiltration_layers(data, run, case, status.get("settings") or {}, grid)
    return {"grid": grid, "layers": layers, "infiltration": infiltration}


def layer_root(data, run, key, case=DEFAULT_CASE):
    if key in FIXED:
        return cases.paths(data, case).viewer / key
    if key in DYNAMIC + DISPLAY:
        return model_result(data, run, case) / key
    raise ValueError("Unknown model layer")


def read_point(path, grid, row, column):
    width, height = grid["width"], grid["height"]
    if not (0 <= row < height and 0 <= column < width):
        raise ValueError("Position is outside the grid")
    offset = (row * width + column) * 4
    meta = read_json(path / "layer.json")
    values = []
    for index in range(len(meta["times"])):
        with gzip.open(path / f"{index:03d}.f32.gz", "rb") as handle:
            handle.seek(offset)
            (value,) = struct.unpack("<f", handle.read(4))
        values.append(value if isfinite(value) and value != -9999 else None)
    return {"times": meta["times"], "values": values, "unit": meta["unit"],
            "easting": grid["west"] + (column + .5) * grid["step"],
            "northing": grid["north"] - (row + .5) * grid["step"]}
