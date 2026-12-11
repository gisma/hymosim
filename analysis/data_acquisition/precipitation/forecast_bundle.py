"""Consume complete forecast exports exclusively through the weather adapter."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.data_acquisition.precipitation import shared_weather
from spec.job_protocol import store


def synchronize(data):
    """Ask the adapter for availability and export its selected complete run."""
    if not shared_weather.configured():
        raise ValueError("The existing weather adapter is not configured.")
    data = Path(data)
    status = data / "operations/forecast-input.json"
    status.parent.mkdir(parents=True, exist_ok=True)
    report = shared_weather.forecast_status()
    reference = report.get("latest_complete_run_utc")
    if report.get("state") != "ready" or not reference:
        store(status, {"schema_version":1,"state":"unavailable",
                       "adapter_state":report.get("state"),"updated_utc":datetime.now(timezone.utc).isoformat()})
        raise ValueError("The ICON adapter has no current complete forecast: " + str(report.get("state")))
    run = datetime.fromisoformat(reference)
    destination = data / "derived/forecast-inputs"
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / run.strftime("%Y%m%dT%H%MZ")
    if not target.exists():
        with TemporaryDirectory(prefix=".adapter-export-", dir=destination) as temporary:
            staging = Path(temporary) / "bundle"
            shared_weather.forecast_bundle(staging, reference)
            staging.rename(target)
    shared_weather.read_forecast_bundle(target, reference)
    store(status, {"schema_version":1,"state":"ready","forecast_reference_time_utc":reference,
                   "updated_utc":datetime.now(timezone.utc).isoformat()})
    return target


def series(folder, lon, lat):
    """Map adapter interval depths to case cells and three five-minute bins."""
    import numpy as np
    from netCDF4 import Dataset
    from .icon_fields import assign_cells
    folder = Path(folder)
    manifest = shared_weather.read_forecast_bundle(folder)
    with Dataset(shared_weather.payload(folder, manifest, "grid")) as grid:
        which = assign_cells(lon, lat, np.asarray(grid["vlon"][:]), np.asarray(grid["vlat"][:]))
    used = np.unique(which)
    local = np.searchsorted(used, which)
    with Dataset(shared_weather.payload(folder, manifest, "data")) as source:
        depths = np.asarray(source["precipitation_depth"][:, used], dtype=float)
    if depths.shape != (192,len(used)) or not np.isfinite(depths).all() or (depths < 0).any():
        raise ValueError("Adapter interval precipitation is invalid.")
    run = datetime.fromisoformat(manifest["forecast_reference_time_utc"])
    for index, depth in enumerate(depths):
        for part in range(1,4):
            yield run + timedelta(minutes=index*15+part*5), depth[local]/3.0
